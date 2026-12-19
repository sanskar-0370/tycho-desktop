from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest
from telegram.ext import CommandHandler

from tycho.server.gateway import EventGateway, build_telegram_app
from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, AgentReply, BrainTarget, EventType, NodeSource


async def _echo_handler(event: AgentEvent) -> AgentReply:
    return AgentReply(
        event_id=event.event_id,
        text=f"echo: {event.text}",
        brain_used=BrainTarget.OLLAMA,
    )


def test_settings_parses_allowed_user_ids() -> None:
    settings = TychoSettings(
        _env_file=None,  # type: ignore[call-arg]
        telegram_allowed_user_ids="111, 222 ,333",
    )
    assert settings.allowed_user_ids == frozenset({111, 222, 333})


async def test_whoami_only_discloses_own_id_in_private_without_granting_access() -> None:
    settings = TychoSettings(
        _env_file=None,  # type: ignore[call-arg]
        telegram_bot_token="1234:test-only",
        telegram_allowed_user_ids="",
    )
    gateway = EventGateway(_echo_handler, settings.allowed_user_ids)
    app = build_telegram_app(settings, gateway)
    handler = next(
        h for h in app.handlers[0] if isinstance(h, CommandHandler) and "whoami" in h.commands
    )
    update = Mock()
    update.effective_user.id = 123
    update.effective_message.reply_text = AsyncMock()
    update.effective_message.chat.type = "group"
    await handler.callback(update, Mock())
    update.effective_message.reply_text.assert_not_awaited()
    update.effective_message.chat.type = "private"
    await handler.callback(update, Mock())
    update.effective_message.reply_text.assert_awaited_once_with("Your Telegram user ID is 123.")
    assert not gateway.is_user_allowed(123)
    assert "test-only" not in repr(settings)


async def test_gateway_processes_queued_events() -> None:
    gateway = EventGateway(handler=_echo_handler, allowed_user_ids=frozenset({12345}))
    await gateway.start()
    try:
        assert gateway.is_user_allowed(12345) is True
        assert gateway.is_user_allowed(99999) is False

        event = AgentEvent(
            source=NodeSource.TELEGRAM,
            event_type=EventType.USER_MESSAGE,
            user_id="12345",
            text="ping",
        )
        reply = await gateway.submit(event)
        assert reply.event_id == event.event_id
        assert reply.text == "echo: ping"
    finally:
        await gateway.stop()


async def test_gateway_propagates_handler_errors() -> None:
    async def _failing_handler(event: AgentEvent) -> AgentReply:
        del event
        raise RuntimeError("model offline")

    gateway = EventGateway(handler=_failing_handler, allowed_user_ids=frozenset({12345}))
    await gateway.start()
    try:
        event = AgentEvent(
            source=NodeSource.DESKTOP_VOICE,
            event_type=EventType.VOICE_COMMAND,
            user_id="12345",
            text="status",
        )
        with pytest.raises(RuntimeError, match="model offline"):
            await gateway.submit(event)
    finally:
        await gateway.stop()
