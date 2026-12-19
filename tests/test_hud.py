from __future__ import annotations

import threading
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tycho.desktop.audio.stt import VoiceListener
from tycho.desktop.bridge import CoreBridgeClient, build_desktop_app
from tycho.desktop.control.desktop_agent import DesktopAgent
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.hud.services import model_status
from tycho.shared.config import TychoSettings


def desktop(*, execute: bool = False, listener: VoiceListener | None = None) -> FastAPI:
    settings = TychoSettings(_env_file=None)  # type: ignore[call-arg]
    return build_desktop_app(
        settings,
        Mock(spec=CoreBridgeClient),
        KillSwitch(),
        listener=listener,
        execute_reflexes=execute,
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )


def test_workspaces_sync_and_validate() -> None:
    with (
        TestClient(desktop()) as client,
        client.websocket_connect("/ws?live=1") as first,
        client.websocket_connect("/ws?live=1") as other,
    ):
        first.receive_json()
        other.receive_json()
        first.send_json({"type": "set_mode", "mode": "stream"})
        for ws in (first, other):
            assert ws.receive_json()["mode"] == "stream"
        other.send_json({"type": "set_mode", "mode": "wrong"})
        assert other.receive_json()["type"] == "error"
        assert client.get("/api/state").json()["mode"] == "stream"


def test_browser_origin_and_privacy() -> None:
    listener = VoiceListener()
    with TestClient(desktop(listener=listener)) as client:
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect("/ws", headers={"origin": "https://example.org"}),
        ):
            pytest.fail("Unexpected cross-origin connection")
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "privacy", "enabled": True})
            assert ws.receive_json()["privacy"] and listener.muted.is_set()
            for kind in ("listen_once", "toggle_camera", "screen_vision"):
                ws.send_json({"type": kind})
                assert ws.receive_json()["type"] == "error"
            ws.send_json({"type": "command", "text": "Analyze my screen"})
            assert ws.receive_json()["status"] == "error"
            ws.send_json({"type": "privacy", "enabled": False})
            assert not ws.receive_json()["privacy"] and not listener.muted.is_set()


def test_compound_desktop_request_requires_permission(monkeypatch: pytest.MonkeyPatch) -> None:
    minimize = Mock()
    start = Mock()
    launch = Mock()
    monkeypatch.setattr("tycho.desktop.bridge.minimize_hud", minimize)
    monkeypatch.setattr("tycho.desktop.bridge.VisionControlLoop.start", start)
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.launch_app", launch)
    with TestClient(desktop(execute=True)) as client, client.websocket_connect("/ws?live=1") as ws:
        ws.receive_json()
        goal = "Open Notepad and type Hello"
        ws.send_json({"type": "command", "text": f"Could you please {goal}"})
        request = ws.receive_json()["pending"]
        assert request["tool"] == "control_mouse_and_keyboard"
        assert request["args"]["goal"] == goal
        ws.send_json({"type": "decision", "id": request["id"], "allow": False})
        assert ws.receive_json()["pending"] is None
        assert ws.receive_json()["status"] == "stopped"
    minimize.assert_not_called()
    start.assert_not_called()
    launch.assert_not_called()


def test_abort_clears_queued_actions(monkeypatch: pytest.MonkeyPatch) -> None:
    started = threading.Event()
    release = threading.Event()
    calls: list[str] = []

    def fake_model(self: DesktopAgent, messages: list[dict[str, str]]) -> str:
        calls.append(messages[-1]["content"])
        started.set()
        release.wait(4)
        return '{"tool":"done","args":{"summary":"done"}}'

    monkeypatch.setattr(DesktopAgent, "_query_ollama", fake_model)
    with TestClient(desktop()) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "task first"})
        assert ws.receive_json()["status"] == "executing"
        assert started.wait(2)
        ws.send_json({"type": "command", "text": "task second"})
        assert ws.receive_json()["status"] == "queued"
        assert client.get("/api/state").json()["queue"] == ["task second"]
        ws.send_json({"type": "abort"})
        assert ws.receive_json()["status"] == "stopped"
        assert client.get("/api/state").json()["queue"] == []
        release.set()
        assert "aborted" in ws.receive_json()["text"].lower()
        assert ws.receive_json()["status"] == "stopped"
    assert len(calls) == 1


@pytest.mark.parametrize("allow", [False, True])
def test_single_use_review(monkeypatch: pytest.MonkeyPatch, allow: bool) -> None:
    def model(self: DesktopAgent, messages: list[dict[str, str]]) -> str:
        if len(messages) > 2:
            return '{"tool":"done","args":{"summary":"finished"}}'
        return '{"tool":"write_file","args":{"path":"example.txt","content":"hi"}}'

    write = Mock(return_value={"ok": True})
    monkeypatch.setattr(DesktopAgent, "_query_ollama", model)
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.write_text_file", write)
    with TestClient(desktop(execute=True)) as client, client.websocket_connect("/ws?live=1") as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "task write example"})
        assert ws.receive_json()["task"]["agent"] == "agent"
        assert ws.receive_json()["status"] == "executing"
        pending = ws.receive_json()["pending"]
        assert pending["tool"] == "write_file"
        ws.send_json({"type": "decision", "id": "stale", "allow": not allow})
        ws.send_json({"type": "decision", "id": pending["id"], "allow": allow})
        ws.send_json({"type": "decision", "id": pending["id"], "allow": not allow})
        assert ws.receive_json()["pending"] is None
        if allow:
            assert ws.receive_json()["status"] == "executing"
            assert ws.receive_json()["status"] == "completed"
            write.assert_called_once_with("example.txt", "hi")
        else:
            assert ws.receive_json()["status"] == "stopped"
            write.assert_not_called()
        assert ws.receive_json()["task"] is None


def test_queue_advances_after_worker_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    goals: list[str] = []

    def model(self: DesktopAgent, messages: list[dict[str, str]]) -> str:
        goals.append(messages[-1]["content"])
        release.wait(3)
        return '{"tool":"done","args":{"summary":"finished"}}'

    monkeypatch.setattr(DesktopAgent, "_query_ollama", model)
    with TestClient(desktop()) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        for goal, status in [("task first", "executing"), ("task second", "queued")]:
            ws.send_json({"type": "command", "text": goal})
            assert ws.receive_json()["status"] == status
        release.set()
        for _ in range(2):
            assert ws.receive_json()["status"] == "completed"
    assert goals == ["Goal: task first", "Goal: task second"]


async def test_model_inventory_does_not_run_inference() -> None:
    settings = TychoSettings(_env_file=None)  # type: ignore[call-arg]

    def inventory(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": settings.ollama_default_model}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(inventory)) as client:
        assert (await model_status(settings, client))["available"]
