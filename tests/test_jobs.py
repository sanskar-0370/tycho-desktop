from __future__ import annotations

import asyncio
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.control.desktop_agent import DesktopAgent
from tycho.desktop.control.live_browser import LiveBrowser
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.tools import TOOLS, authorize, invoke
from tycho.desktop.control.workflows import Step
from tycho.desktop.jobs import Coordinator, Job, diagnostic_delay
from tycho.desktop.telemetry import terminate_user_process
from tycho.shared.config import TychoSettings


def app(path: Path) -> FastAPI:
    return build_desktop_app(
        TychoSettings(_env_file=None),  # type: ignore[call-arg]
        Mock(),
        KillSwitch(),
        job_path=path,
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )


async def test_capacity_fifo_and_ownership() -> None:
    queue = Coordinator(None, Mock(), AsyncMock(), lambda: False)
    first = Job("vision")
    assert queue.submit(first)
    queue.start(first)
    jobs = [Job("agent") for _ in range(4)]
    for job in jobs:
        assert not queue.submit(job)
    with pytest.raises(ValueError, match="full"):
        queue.submit(Job("agent"))
    assert queue.cancel(jobs[1].id)
    assert not queue.cancel(jobs[1].id)
    assert queue.finish(first, "completed") is jobs[0]
    with pytest.raises(ValueError, match="Stale"):
        queue.finish(first, "completed")
    assert list(queue.waiting) == jobs[2:]
    await queue.close()


async def test_restart_clock_skip_and_no_private_text(tmp_path: Path) -> None:
    path = tmp_path / "jobs.db"
    read = Mock(return_value="Private result")
    queue = Coordinator(path, read, AsyncMock(), lambda: False)
    queue.open()
    job = Job("agent", "Private goal")
    queue.submit(job)
    queue.start(job)
    job.progress = "Private progress"
    late = queue.schedule(30)
    ready = queue.schedule(60)
    future = queue.schedule(120)
    await queue.close()
    # Simulate a crash before the completion update and a wall-clock jump on resume.
    db = sqlite3.connect(path)
    with db:
        db.execute("UPDATE jobs SET ended=NULL,status='running' WHERE id=?", (job.id,))
        db.execute("UPDATE jobs SET due=? WHERE id=?", (time.time() - 100, late.id))
        db.execute("UPDATE jobs SET due=? WHERE id=?", (time.time() - 2, ready.id))
    db.close()
    recovered = Coordinator(path, read, AsyncMock(), lambda: False)
    recovered.open()
    async with asyncio.timeout(2):
        while len(recovered.checks) > 1:
            await asyncio.sleep(0.01)
    rows = {row["id"]: row for row in recovered.snapshots()}
    assert rows[job.id]["status"] == "review_required" and not recovered.owner
    assert rows[late.id]["status"] == "skipped"
    assert rows[ready.id]["progress"] == "Private result"
    assert rows[future.id]["status"] == "scheduled"
    assert recovered.cancel(future.id)
    await recovered.close()
    read.assert_called_once()
    assert b"Private" not in path.read_bytes()


async def test_bounded_background_and_retry() -> None:
    lock = threading.Lock()
    started = threading.Event()
    release = threading.Event()
    running = peak = 0

    def read() -> str:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
            if running == 2:
                started.set()
        release.wait(2)
        with lock:
            running -= 1
        return "ok"

    queue = Coordinator(None, read, AsyncMock(), lambda: False)
    batch = [queue.schedule(0) for _ in range(4)]
    try:
        assert await asyncio.to_thread(started.wait, 1)
        assert queue.cancel(batch[-1].id)
        assert batch[-1].status == "stopped"
    finally:
        release.set()
    async with asyncio.timeout(2):
        while queue.checks:
            await asyncio.sleep(0.01)
    assert peak == 2
    await queue.close()
    flaky = Mock(side_effect=[TimeoutError, "ok"])
    retry = Coordinator(None, flaky, AsyncMock(), lambda: False)
    job = retry.schedule(0)
    async with asyncio.timeout(2):
        while retry.checks:
            await asyncio.sleep(0.01)
    assert flaky.call_count == 2 and job.progress == "ok"
    assert job.snapshot()["worker"]["parent_id"] == job.id
    await retry.close()


def test_schedule_policy() -> None:
    assert diagnostic_delay("Schedule system status in 5 minutes.") == 300
    assert diagnostic_delay("system status in background") == 0
    for command in ("schedule system status in 25 hours", "schedule click Delete in 1 hour"):
        with pytest.raises(ValueError):
            diagnostic_delay(command)
    with pytest.raises(ValueError, match="privacy"):
        Coordinator(None, Mock(), AsyncMock(), lambda: True).schedule(1)


def test_changed_browser_control_during_review(monkeypatch: pytest.MonkeyPatch) -> None:
    browser = LiveBrowser()
    page = Mock(url="https://example.org/send")
    page.is_closed.return_value = False
    browser._page = page
    control = Mock()
    control.evaluate.return_value = False
    monkeypatch.setattr("tycho.desktop.control.live_browser._locate", Mock(return_value=control))
    approve = Mock(return_value=True)
    try:
        with pytest.raises(ValueError, match="changed"):
            browser._act(Step("web_invoke", "Send"), lambda: False, approve)
        approve.assert_called_once_with("example.org")
        control.element_handle.return_value.click.assert_not_called()
        control.element_handle.return_value.dispose.assert_called_once()
    finally:
        browser.close()


async def test_bad_storage_disables_schedules_without_blocking_start(tmp_path: Path) -> None:
    path = tmp_path / "broken.db"
    path.write_bytes(b"corrupt database contents")
    coordinator = Coordinator(path, Mock(), AsyncMock(), lambda: False)
    coordinator.open()
    with pytest.raises(ValueError, match="storage"):
        coordinator.schedule(1)
    job = Job("agent")
    assert coordinator.submit(job)
    coordinator.start(job)
    coordinator.finish(job, "completed")
    await coordinator.close()


def test_cancel_acknowledgement_p95(tmp_path: Path) -> None:
    # In-process socket round trip including a real SQLite transaction, no physical input.
    elapsed = []
    with TestClient(app(tmp_path / "jobs.db")) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        for _ in range(40):
            ws.send_json({"type": "command", "text": "schedule system status in 10 minutes"})
            key = ws.receive_json()["job_id"]
            start = time.perf_counter()
            ws.send_json({"type": "cancel_job", "id": key})
            assert ws.receive_json()["status"] == "stopped"
            elapsed.append(1000 * (time.perf_counter() - start))
        assert len(client.get("/api/jobs").json()) == 32
    p95 = sorted(elapsed)[37]
    print(f"Cancellation p95 {p95:.2f} ms")
    assert p95 < 250


def test_expired_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Mock(side_effect=[0, 91])
    monkeypatch.setattr("tycho.desktop.control.tools.time", Mock(monotonic=clock))
    assert not authorize(
        "run_powershell", {"command": "Get-Location"}, Mock(return_value=True), lambda: False
    )


def test_review_changed_arguments_and_file(tmp_path: Path) -> None:
    target = tmp_path / "example.txt"
    args = {"path": str(target), "content": "hi"}

    def change(tool: str, proposed: dict[str, Any]) -> bool:
        proposed["content"] = "different"
        return True

    def replace(tool: str, proposed: dict[str, Any]) -> bool:
        target.write_text("someone changed this", encoding="utf8")
        return True

    assert not authorize("write_file", args.copy(), change, lambda: False)
    assert not authorize("write_file", args, replace, lambda: False)
    with pytest.raises(ValueError):
        TOOLS["launch_app"].validate({"app": "notepad", "args": "run"})
    with pytest.raises(ValueError):
        TOOLS["read_file"].validate({"path": "ok", "command": "unexpected"})
    with pytest.raises(ValueError):
        TOOLS["open_tabs"].validate({"urls": []})
    run = Mock(side_effect=TimeoutError)
    with pytest.raises(ValueError, match="timed out"):
        invoke(TOOLS["write_file"], run, lambda: False)
    run.assert_called_once()
    with pytest.raises(ValueError, match="failed"):
        invoke(TOOLS["run_powershell"], lambda: {"ok": True, "returncode": 1}, lambda: False)


def test_shared_queue_reconnect_cancel_and_failed_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[str] = []
    callbacks: list[dict[str, Any]] = []

    def start(self: DesktopAgent, goal: str, **kwargs: Any) -> bool:
        attempts.append(goal)
        if goal == "task failed":
            return False
        self.outcome = "completed"
        callbacks.append(kwargs)
        return True

    monkeypatch.setattr(DesktopAgent, "start", start)
    with TestClient(app(tmp_path / "data.db")) as client, client.websocket_connect("/ws") as hud:
        hud.receive_json()
        command = {"type": "command", "text": "task first", "request_id": "once"}
        hud.send_json(command)
        first = hud.receive_json()["job_id"]
        callbacks[0]["on_step"]("Reading")
        assert hud.receive_json()["text"] == "Reading"
        with client.websocket_connect("/ws?live=1&surface=skydive") as sky:
            state = sky.receive_json()
            assert state["task"]["id"] == first and state["task"]["progress"] == "Reading"
            sky.send_json(command)
            assert sky.receive_json()["text"] == "Already submitted."
            for goal in ("skip", "failed", "last"):
                hud.send_json({"type": "command", "text": f"task {goal}"})
                ack = hud.receive_json()
                assert ack["status"] == "queued"
                if goal == "skip":
                    hud.send_json({"type": "cancel_job", "id": ack["job_id"]})
                    assert hud.receive_json()["status"] == "stopped"
        callbacks[0]["on_done"]("OK")
        assert hud.receive_json()["status"] == "completed"
        assert hud.receive_json()["status"] == "error"
        deadline = time.monotonic() + 2
        while len(callbacks) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert attempts == ["task first", "task failed", "task last"]
        hud.send_json({"type": "cancel_job", "id": client.get("/api/jobs").json()[0]["id"]})
        assert hud.receive_json()["status"] == "stopped"
        callbacks[-1]["on_done"]("late success")
        assert hud.receive_json()["status"] == "stopped"
        assert client.get("/api/state").json()["task"] is None


def test_process_review_socket_stays_responsive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    terminate = Mock()
    monkeypatch.setattr("tycho.desktop.bridge.terminate_user_process", terminate)
    monkeypatch.setattr("tycho.desktop.bridge.get_top_processes", Mock(return_value=[]))
    with TestClient(app(tmp_path / "db")) as client, client.websocket_connect("/ws?live=1") as ws:
        ws.receive_json()
        ws.send_json({"type": "terminate_process", "pid": os.getpid()})
        task = ws.receive_json()["task"]
        review = ws.receive_json()["pending"]
        assert review["job_id"] == task["id"]
        ws.send_json({"type": "decision", "id": review["id"], "allow": False})
        assert ws.receive_json()["pending"] is None
        assert not ws.receive_json()["ok"]
        terminate.assert_not_called()
    proc = Mock()
    proc.name.return_value = "demo"
    proc.create_time.return_value = 2
    monkeypatch.setattr("tycho.desktop.telemetry.psutil.Process", Mock(return_value=proc))
    assert not terminate_user_process(456, ("demo", 1))["ok"]
    proc.terminate.assert_not_called()
