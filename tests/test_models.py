from __future__ import annotations

import pytest

from tycho.shared.models import AgentEvent, AgentReply, BrainTarget, EventType, NodeSource


def test_agent_event_defaults_and_immutability() -> None:
    event = AgentEvent(
        source=NodeSource.TELEGRAM,
        event_type=EventType.USER_MESSAGE,
        user_id="123456789",
        text="Check Lenovo server status",
    )

    assert event.brain is BrainTarget.AUTO
    assert len(event.event_id) == 32
    assert event.created_at.tzinfo is not None

    with pytest.raises(AttributeError):
        event.text = "mutated"  # type: ignore[misc]


def test_agent_event_rejects_empty_fields() -> None:
    with pytest.raises(ValueError, match="user_id"):
        AgentEvent(
            source=NodeSource.DESKTOP_VOICE,
            event_type=EventType.VOICE_COMMAND,
            user_id="   ",
            text="Play Spotify",
        )

    with pytest.raises(ValueError, match="text"):
        AgentEvent(
            source=NodeSource.DESKTOP_VOICE,
            event_type=EventType.VOICE_COMMAND,
            user_id="owner",
            text="",
        )


def test_agent_reply_validation() -> None:
    reply = AgentReply(
        event_id="abc123",
        text="All Docker containers are healthy.",
        brain_used=BrainTarget.OLLAMA,
        latency_ms=142,
        requires_speech=True,
    )

    assert reply.requires_speech is True
    assert reply.latency_ms == 142

    with pytest.raises(ValueError, match="latency_ms"):
        AgentReply(
            event_id="abc123",
            text="Error",
            brain_used=BrainTarget.OLLAMA,
            latency_ms=-5,
        )
