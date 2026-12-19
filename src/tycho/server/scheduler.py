from __future__ import annotations

from collections.abc import Callable
from typing import Any


def build_morning_digest(
    metrics: dict[str, Any],
    docker: list[str],
    pending_approvals: int = 0,
) -> str:
    cpu = metrics.get("cpu_percent", "--")
    ram_used = metrics.get("ram_used_gb", "--")
    ram_total = metrics.get("ram_total_gb", "--")
    ram_pct = metrics.get("ram_percent", "--")
    disk_free = metrics.get("disk_free_gb", "--")
    disk_total = metrics.get("disk_total_gb", "--")
    container_summary = f"{len(docker)} active" if docker else "none reported"

    lines = [
        "TYCHO Morning Digest (Lenovo Core)",
        f"- CPU: {cpu}% | RAM: {ram_used}/{ram_total} GB ({ram_pct}%)",
        f"- Disk Free: {disk_free}/{disk_total} GB",
        f"- Docker: {container_summary}",
        f"- Pending Approvals: {pending_approvals}",
    ]
    return "\n".join(lines)


def create_digest_scheduler(
    callback: Callable[[], Any],
    *,
    hour: int = 8,
    minute: int = 0,
    timezone: str = "Asia/Kolkata",
) -> Any | None:
    """Create a configured AsyncIOScheduler if apscheduler is installed."""
    try:
        from apscheduler.schedulers.asyncio import (  # type: ignore[import-untyped]
            AsyncIOScheduler,
        )
        from apscheduler.triggers.cron import CronTrigger  # type: ignore[import-untyped]
    except ImportError:
        return None

    scheduler = AsyncIOScheduler(timezone=timezone)
    scheduler.add_job(callback, CronTrigger(hour=hour, minute=minute, timezone=timezone))
    return scheduler
