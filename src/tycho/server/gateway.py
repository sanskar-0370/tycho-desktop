from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from tycho.server.guardrails import ApprovalManager, build_approval_keyboard
from tycho.server.mcp_server import get_system_metrics, list_docker_containers
from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, AgentReply, EventType, NodeSource

logger = logging.getLogger(__name__)

EventHandler = Callable[[AgentEvent], Awaitable[AgentReply]]


class EventGateway:
    def __init__(
        self,
        handler: EventHandler,
        allowed_user_ids: frozenset[int],
    ) -> None:
        self._handler = handler
        self._allowed_user_ids = allowed_user_ids
        self._queue: asyncio.Queue[tuple[AgentEvent, asyncio.Future[AgentReply]]] = asyncio.Queue()
        self._worker_task: asyncio.Task[None] | None = None

    def is_user_allowed(self, user_id: int) -> bool:
        return user_id in self._allowed_user_ids

    async def start(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._run_worker(), name="tycho-event-worker")

    async def stop(self) -> None:
        if self._worker_task is not None and not self._worker_task.done():
            self._worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._worker_task
        self._worker_task = None

    async def submit(self, event: AgentEvent) -> AgentReply:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[AgentReply] = loop.create_future()
        await self._queue.put((event, future))
        return await future

    async def _run_worker(self) -> None:
        while True:
            event, future = await self._queue.get()
            try:
                reply = await self._handler(event)
                if not future.done():
                    future.set_result(reply)
            except Exception as exc:
                if not future.done():
                    future.set_exception(exc)
            finally:
                self._queue.task_done()


def build_telegram_app(
    settings: TychoSettings,
    gateway: EventGateway,
    approvals: ApprovalManager | None = None,
) -> Application[Any, Any, Any, Any, Any, Any]:
    if not settings.telegram_bot_token.strip():
        raise ValueError("TELEGRAM_BOT_TOKEN is required to start the Telegram gateway")

    async def on_whoami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Let a new owner discover their own ID without granting access."""
        del context
        user = update.effective_user
        message = update.effective_message
        if user and message and message.chat.type == "private":
            await message.reply_text(f"Your Telegram user ID is {user.id}.")

    async def on_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        del context
        user = update.effective_user
        message = update.effective_message
        if user is None or message is None or not message.text:
            return

        if not gateway.is_user_allowed(user.id):
            logger.warning("Blocked unauthorized Telegram user_id=%s", user.id)
            return

        event = AgentEvent(
            source=NodeSource.TELEGRAM,
            event_type=EventType.USER_MESSAGE,
            user_id=str(user.id),
            text=message.text,
        )
        reply = await gateway.submit(event)
        await message.reply_text(reply.text)

    async def on_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        del context
        user = update.effective_user
        message = update.effective_message
        if user is None or message is None or not gateway.is_user_allowed(user.id):
            return

        metrics = get_system_metrics()
        containers = list_docker_containers()
        docker_lines = "\n".join(f"- {c}" for c in containers[:8])
        text = (
            f"Tycho Core Status\n"
            f"Host: {metrics['os']} {metrics['release']} ({metrics['machine']})\n"
            f"Disk Free: {metrics['disk_free_gb']} GB / {metrics['disk_total_gb']} GB\n"
            f"Docker:\n{docker_lines}"
        )
        await message.reply_text(text)

    async def on_approve_test(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        del context
        user = update.effective_user
        message = update.effective_message
        if user is None or message is None or approvals is None:
            return
        if not gateway.is_user_allowed(user.id):
            return

        req = approvals.create_request(
            action_name="demo_action",
            summary="Confirm HITL approval wiring",
            user_id=user.id,
        )
        await message.reply_text(
            f"Approval required [{req.request_id}]: {req.summary}",
            reply_markup=build_approval_keyboard(req.request_id),
        )

    async def on_hitl_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        del context
        query = update.callback_query
        user = update.effective_user
        if query is None or user is None or not query.data or approvals is None:
            return

        await query.answer()
        parts = query.data.split(":")
        if len(parts) != 3 or parts[0] != "hitl":
            return

        _, decision, request_id = parts
        approved = decision == "approve"
        try:
            status = approvals.resolve(request_id, user_id=user.id, approved=approved)
            await query.edit_message_text(f"Request {request_id}: {status.value.upper()}")
        except (KeyError, PermissionError) as exc:
            await query.edit_message_text(f"Could not resolve {request_id}: {exc}")

    app: Application[Any, Any, Any, Any, Any, Any] = (
        Application.builder().token(settings.telegram_bot_token).build()
    )
    private = filters.ChatType.PRIVATE
    app.add_handler(CommandHandler("whoami", on_whoami, filters=private))
    app.add_handler(CommandHandler("status", on_status, filters=private))
    app.add_handler(CommandHandler("approve_test", on_approve_test, filters=private))
    app.add_handler(CallbackQueryHandler(on_hitl_callback, pattern=r"^hitl:"))
    app.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, on_text_message))
    return app
