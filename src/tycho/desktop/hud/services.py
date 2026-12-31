from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import Any
from uuid import uuid4

import httpx

from tycho.shared.config import TychoSettings

logger = logging.getLogger(__name__)
Payload = dict[str, Any]
Emit = Callable[[Payload], Awaitable[None]]


async def model_status(settings: TychoSettings, client: httpx.AsyncClient) -> Payload:
    """Check the configured inventory without loading a model into VRAM."""
    name = settings.ollama_default_model
    try:
        response = await client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags", timeout=2)
        response.raise_for_status()
        names = [m["name"] for m in response.json()["models"]]
        return {"name": name, "available": name in names, "online": True}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {"name": name, "available": None, "online": False}


async def sample(
    name: str,
    read: Callable[[], Awaitable[Payload]],
    emit: Emit,
    period: float,
    clients: asyncio.Event,
    disconnected: asyncio.Event,
) -> None:
    """An independent sampling loop per source, suspended when the last HUD closes."""
    while True:
        await clients.wait()
        try:
            result = await read()
        except Exception:
            logger.exception("Could not read %s status", name)
            result = {}
        if clients.is_set():
            await emit({"type": "telemetry", name: result})
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(disconnected.wait(), period)


class Review:
    """Single-use desktop decisions. Only the worker thread waits for the user."""

    def __init__(self, emit: Emit) -> None:
        self.emit = emit
        self.pending: Payload | None = None
        self._decision: asyncio.Future[bool] | None = None

    def resolve(self, token: str, allow: bool) -> bool:
        if not self.pending or self.pending["id"] != token:
            return False
        if not self._decision or self._decision.done():
            return False
        self._decision.set_result(allow)
        return True

    def cancel(self) -> None:
        if self.pending:
            self.resolve(self.pending["id"], False)

    async def request(self, tool: str, args: Payload, *, job_id: str | None = None) -> bool:
        if self.pending:
            return False
        original = deepcopy(args)
        self.pending = {"tool": tool, "args": deepcopy(args), "id": uuid4().hex, "job_id": job_id}
        self._decision = asyncio.get_running_loop().create_future()
        try:
            await self.emit({"type": "review", "pending": self.pending})
            approved = await asyncio.wait_for(self._decision, 90)
            return (
                approved
                and original == args == self.pending["args"]
                and self.pending["job_id"] == job_id
                and self.pending["tool"] == tool
            )
        except TimeoutError:
            return False
        finally:
            self.pending = None
            self._decision = None
            await self.emit({"type": "review", "pending": None})
