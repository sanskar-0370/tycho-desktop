from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from tycho.server.api import _read_host_cpu_ram
from tycho.server.mcp_server import get_system_metrics, list_docker_containers
from tycho.server.scheduler import build_morning_digest, create_digest_scheduler

logger = logging.getLogger(__name__)


def build_live_digest_text(pending_approvals: int = 0) -> str:
    """Collect live Lenovo Core metrics + Docker status and format the daily digest."""
    metrics = dict(get_system_metrics())
    metrics.update(_read_host_cpu_ram())
    docker = list_docker_containers()[:8]
    return build_morning_digest(metrics, docker, pending_approvals=pending_approvals)


def start_morning_digest_scheduler(
    send_fn: Callable[[str], Awaitable[None]],
    *,
    pending_count_fn: Callable[[], int] | None = None,
    hour: int = 8,
    minute: int = 0,
    timezone: str = "Asia/Kolkata",
) -> Any | None:
    """Start the 08:00 IST APScheduler digest job if apscheduler is installed."""

    async def _job() -> None:
        try:
            pending = pending_count_fn() if pending_count_fn is not None else 0
            text = build_live_digest_text(pending_approvals=pending)
            await send_fn(text)
        except Exception as exc:
            logger.warning("Morning digest job failed: %s", exc)

    scheduler = create_digest_scheduler(_job, hour=hour, minute=minute, timezone=timezone)
    if scheduler is not None:
        scheduler.start()
        logger.info(
            "Started TYCHO Morning Digest scheduler (%02d:%02d %s).", hour, minute, timezone
        )
    return scheduler


def parse_hitl_callback_data(data: str) -> tuple[str, bool] | None:
    """Parse Telegram inline callback_data formatted as 'approve:<token>' or 'reject:<token>'."""
    parts = data.strip().split(":", 1)
    if len(parts) != 2:
        return None
    verb, token = parts[0].lower().strip(), parts[1].strip()
    if not token or verb not in {"approve", "reject"}:
        return None
    return token, verb == "approve"
