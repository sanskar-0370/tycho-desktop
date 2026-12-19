from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from tycho.server.guardrails import (
    ApprovalManager,
    ApprovalStatus,
    build_approval_keyboard,
)
from tycho.server.mcp_server import build_mcp_server, get_system_metrics
from tycho.server.memory import MemoryStore


async def test_approval_manager_approve_and_reject() -> None:
    manager = ApprovalManager(allowed_user_ids=frozenset({101}))
    req = manager.create_request("restart_docker", "Restart syncthing container", user_id=101)

    keyboard = build_approval_keyboard(req.request_id)
    assert len(keyboard.inline_keyboard[0]) == 2

    waiter = asyncio.create_task(manager.wait_for_decision(req.request_id, timeout_seconds=5.0))
    await asyncio.sleep(0)
    status = manager.resolve(req.request_id, user_id=101, approved=True)

    assert status is ApprovalStatus.APPROVED
    assert await waiter is ApprovalStatus.APPROVED


async def test_approval_manager_blocks_unauthorized_user() -> None:
    manager = ApprovalManager(allowed_user_ids=frozenset({101}))
    req = manager.create_request("delete_file", "Delete temp log", user_id=101)

    with pytest.raises(PermissionError):
        manager.resolve(req.request_id, user_id=999, approved=True)


async def test_approval_manager_timeout() -> None:
    manager = ApprovalManager(allowed_user_ids=frozenset({101}))
    req = manager.create_request("reboot", "Reboot server", user_id=101)
    result = await manager.wait_for_decision(req.request_id, timeout_seconds=0.02)
    assert result is ApprovalStatus.TIMED_OUT


def test_mcp_server_and_metrics(tmp_path: Path) -> None:
    metrics = get_system_metrics()
    assert metrics["disk_total_gb"] > 0

    store = MemoryStore(tmp_path / "mcp_test.db")
    store.add_message("101", "telegram", "user", "Techfest is Dec 16 to Dec 18")
    mcp = build_mcp_server(store)
    assert mcp.name == "tycho-core"
