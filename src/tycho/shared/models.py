from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4


class NodeSource(StrEnum):
    TELEGRAM = "telegram"
    DESKTOP_VOICE = "desktop_voice"
    DESKTOP_HUD = "desktop_hud"
    SCHEDULER = "scheduler"


class BrainTarget(StrEnum):
    AUTO = "auto"
    OLLAMA = "ollama"
    GEMINI = "gemini"
    OPENAI = "openai"
    ANTIGRAVITY = "antigravity"


class EventType(StrEnum):
    USER_MESSAGE = "user_message"
    VOICE_COMMAND = "voice_command"
    TOOL_APPROVAL = "tool_approval"
    SYSTEM_ALERT = "system_alert"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return uuid4().hex


@dataclass(frozen=True, slots=True)
class AgentEvent:
    source: NodeSource
    event_type: EventType
    user_id: str
    text: str
    brain: BrainTarget = BrainTarget.AUTO
    event_id: str = field(default_factory=_new_id)
    created_at: datetime = field(default_factory=_utc_now)
    metadata: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.user_id.strip():
            raise ValueError("user_id cannot be empty")
        if not self.text.strip():
            raise ValueError("text cannot be empty")


@dataclass(frozen=True, slots=True)
class AgentReply:
    event_id: str
    text: str
    brain_used: BrainTarget
    latency_ms: int = 0
    requires_speech: bool = False
    created_at: datetime = field(default_factory=_utc_now)
    metadata: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.latency_ms < 0:
            raise ValueError("latency_ms cannot be negative")
