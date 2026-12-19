from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import time as dt_time
from datetime import timedelta, timezone
from typing import Any

import uvicorn
from telegram.error import InvalidToken
from telegram.ext import Application, ContextTypes

from tycho.server.api import build_bridge_api
from tycho.server.gateway import EventGateway, build_telegram_app
from tycho.server.guardrails import ApprovalManager
from tycho.server.lifecycle import build_live_digest_text
from tycho.server.mcp_server import get_system_metrics
from tycho.server.memory import MemoryStore
from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, AgentReply
from tycho.shared.router import ModelRouter

IST = timezone(timedelta(hours=5, minutes=30))


def main() -> None:
    settings = TychoSettings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    memory = MemoryStore(settings.sqlite_db_path)
    router = ModelRouter(settings)
    approvals = ApprovalManager(settings.allowed_user_ids)

    async def handle_event(event: AgentEvent) -> AgentReply:
        recent = memory.recent_messages(event.user_id, limit=10)
        history = [{"role": m.role, "content": m.content} for m in recent]
        summary = memory.get_summary(event.user_id)

        memory.add_message(event.user_id, event.source.value, "user", event.text)
        reply = await router.generate(event, history=history, summary=summary)
        memory.add_message(event.user_id, event.source.value, "assistant", reply.text)
        memory.compact_if_needed(event.user_id)
        return reply

    gateway = EventGateway(
        handler=handle_event,
        allowed_user_ids=settings.allowed_user_ids,
    )
    api_app = build_bridge_api(gateway, memory=memory, bind_host=settings.tycho_core_bind)
    uvicorn_server = uvicorn.Server(
        uvicorn.Config(api_app, host=settings.tycho_core_bind, port=8765, log_level="warning")
    )
    bridge_task: asyncio.Task[None] | None = None

    app = build_telegram_app(settings=settings, gateway=gateway, approvals=approvals)

    async def _send_morning_digest(context: ContextTypes.DEFAULT_TYPE) -> None:
        get_system_metrics()
        digest = build_live_digest_text()
        for uid in settings.allowed_user_ids:
            await context.bot.send_message(chat_id=uid, text=digest)

    async def _on_startup(tg_app: Application[Any, Any, Any, Any, Any, Any]) -> None:
        nonlocal bridge_task
        await gateway.start()
        bridge_task = asyncio.create_task(uvicorn_server.serve(), name="tycho-bridge-api")
        if tg_app.job_queue is not None:
            tg_app.job_queue.run_daily(
                _send_morning_digest,
                time=dt_time(hour=8, minute=0, tzinfo=IST),
                name="morning-digest",
            )

    async def _on_shutdown(_tg_app: Application[Any, Any, Any, Any, Any, Any]) -> None:
        uvicorn_server.should_exit = True
        if bridge_task is not None and not bridge_task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await bridge_task
        await gateway.stop()

    app.post_init = _on_startup
    app.post_shutdown = _on_shutdown

    logging.getLogger(__name__).info(
        "Starting Tycho Core (allowed_users=%d, bridge=:8765, ollama=%s)...",
        len(settings.allowed_user_ids),
        settings.ollama_base_url,
    )
    try:
        app.run_polling()
    except InvalidToken:
        raise SystemExit("Telegram rejected the bot token. Check the private .env file.") from None


if __name__ == "__main__":
    main()
