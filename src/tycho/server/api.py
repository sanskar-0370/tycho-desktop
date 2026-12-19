from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tycho.server.gateway import EventGateway
from tycho.server.mcp_server import get_system_metrics, list_docker_containers
from tycho.server.memory import MemoryStore
from tycho.shared.models import AgentEvent, BrainTarget, EventType, NodeSource


class EventIn(BaseModel):
    user_id: str
    text: str
    source: NodeSource = NodeSource.DESKTOP_VOICE
    brain: BrainTarget = BrainTarget.AUTO


class ReplyOut(BaseModel):
    event_id: str
    text: str
    brain_used: BrainTarget
    latency_ms: int


def _normalize_memory_row(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return {
            "role": str(item.get("role", "memory")),
            "content": str(item.get("content") or item.get("text") or ""),
            "created_at": str(item.get("created_at") or item.get("timestamp") or ""),
        }
    if is_dataclass(item) and not isinstance(item, type):
        data = asdict(item)
        return {
            "role": str(data.get("role", "memory")),
            "content": str(data.get("content") or data.get("text") or ""),
            "created_at": str(data.get("created_at") or data.get("timestamp") or ""),
        }
    return {
        "role": str(getattr(item, "role", "memory")),
        "content": str(getattr(item, "content", getattr(item, "text", str(item)))),
        "created_at": str(getattr(item, "created_at", getattr(item, "timestamp", ""))),
    }


def _query_memory_store(memory: Any, query: str, limit: int) -> list[dict[str, Any]]:
    cleaned = query.strip()
    raw_items: Any = []
    if cleaned:
        search_fn = getattr(memory, "search", None) or getattr(memory, "search_messages", None)
        if callable(search_fn):
            raw_items = search_fn(cleaned, limit=limit)
    else:
        recent_fn = getattr(memory, "recent", None) or getattr(memory, "get_recent", None)
        if callable(recent_fn):
            raw_items = recent_fn(limit=limit)
        else:
            search_fn = getattr(memory, "search", None)
            if callable(search_fn):
                raw_items = search_fn("", limit=limit)

    if not isinstance(raw_items, list):
        raw_items = list(raw_items) if raw_items else []
    return [_normalize_memory_row(item) for item in raw_items[:limit]]


def _read_host_cpu_ram() -> dict[str, float]:
    try:
        import psutil  # type: ignore[import-untyped]

        vm = psutil.virtual_memory()
        return {
            "cpu_percent": round(float(psutil.cpu_percent(interval=None)), 1),
            "ram_percent": round(float(vm.percent), 1),
            "ram_used_gb": round(float(vm.used) / (1024**3), 1),
            "ram_total_gb": round(float(vm.total) / (1024**3), 1),
        }
    except ImportError:
        pass

    ram_total_gb = 0.0
    ram_used_gb = 0.0
    ram_percent = 0.0
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        vals: dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                vals[parts[0].rstrip(":")] = int(parts[1])
        total_kb = vals.get("MemTotal", 0)
        avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
        if total_kb > 0:
            used_kb = max(0, total_kb - avail_kb)
            ram_total_gb = round(total_kb / (1024**2), 1)
            ram_used_gb = round(used_kb / (1024**2), 1)
            ram_percent = round((used_kb / total_kb) * 100.0, 1)

    cpu_percent = 0.0
    if hasattr(os, "getloadavg"):
        cores = max(1, os.cpu_count() or 1)
        cpu_percent = round(min(100.0, (os.getloadavg()[0] / cores) * 100.0), 1)

    return {
        "cpu_percent": cpu_percent,
        "ram_percent": ram_percent,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
    }


def build_bridge_api(
    gateway: EventGateway, memory: Any | None = None, *, bind_host: str = "127.0.0.1"
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await gateway.start()
        try:
            yield
        finally:
            await gateway.stop()

    app = FastAPI(title="Tycho Core Bridge", lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver", bind_host]
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "tycho-core"}

    @app.get("/telemetry")
    def telemetry() -> dict[str, Any]:
        metrics = dict(get_system_metrics())
        metrics.update(_read_host_cpu_ram())
        return {
            "status": "ok",
            "service": "tycho-core",
            "metrics": metrics,
            "memory": memory.available() if isinstance(memory, MemoryStore) else None,
            "docker": list_docker_containers()[:8],
        }

    @app.get("/memory/search")
    def memory_search(
        q: str = "", limit: int = 12, user_id: int | None = None
    ) -> dict[str, Any]:
        if memory is None:
            return {"status": "unavailable", "query": q, "results": []}
        safe_limit = max(1, min(limit, 50))
        try:
            if isinstance(memory, MemoryStore):
                if user_id is None or not gateway.is_user_allowed(user_id):
                    raise HTTPException(status_code=403, detail="Unauthorized user_id")
                records = (
                    memory.search(str(user_id), q, safe_limit)
                    if q.strip()
                    else memory.recent_messages(str(user_id), safe_limit)
                )
                rows = [_normalize_memory_row(item) for item in records]
            else:
                rows = _query_memory_store(memory, q, safe_limit)
            return {"status": "ok", "query": q, "results": rows}
        except HTTPException:
            raise
        except Exception:
            return {"status": "error", "query": q, "results": [], "error": "Search failed."}

    @app.post("/events", response_model=ReplyOut)
    async def post_event(payload: EventIn) -> ReplyOut:
        try:
            numeric_id = int(payload.user_id)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="Invalid user_id") from exc
        if not gateway.is_user_allowed(numeric_id):
            raise HTTPException(status_code=403, detail="Unauthorized user_id")

        event_type = (
            EventType.VOICE_COMMAND
            if payload.source is NodeSource.DESKTOP_VOICE
            else EventType.USER_MESSAGE
        )
        event = AgentEvent(
            source=payload.source,
            event_type=event_type,
            user_id=payload.user_id,
            text=payload.text,
            brain=payload.brain,
        )
        reply = await gateway.submit(event)
        return ReplyOut(
            event_id=reply.event_id,
            text=reply.text,
            brain_used=reply.brain_used,
            latency_ms=reply.latency_ms,
        )

    @app.websocket("/ws")
    async def desktop_ws(websocket: WebSocket) -> None:
        # This endpoint serves native bridge clients. Browsers use the desktop HUD.
        if "origin" in websocket.headers:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        try:
            while True:
                raw: Any = await websocket.receive_json()
                payload = EventIn.model_validate(raw)
                try:
                    numeric_id = int(payload.user_id)
                except ValueError:
                    await websocket.send_json({"error": "Invalid user_id"})
                    continue
                if not gateway.is_user_allowed(numeric_id):
                    await websocket.send_json({"error": "Unauthorized user_id"})
                    continue

                event = AgentEvent(
                    source=payload.source,
                    event_type=EventType.VOICE_COMMAND,
                    user_id=payload.user_id,
                    text=payload.text,
                    brain=payload.brain,
                )
                reply = await gateway.submit(event)
                await websocket.send_json(
                    {
                        "event_id": reply.event_id,
                        "text": reply.text,
                        "brain_used": reply.brain_used.value,
                        "latency_ms": reply.latency_ms,
                    }
                )
        except WebSocketDisconnect:
            return

    return app
