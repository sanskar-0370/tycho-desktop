from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from tycho.desktop.bridge import CoreBridgeClient, build_desktop_app
from tycho.desktop.control.desktop_agent import DesktopAgent
from tycho.desktop.control.reflexes import KillSwitch, handle_reflex
from tycho.shared.config import TychoSettings


def test_reflexes_and_kill_switch() -> None:
    ks = KillSwitch()
    vol = handle_reflex("volume up", ks, execute=False)
    assert vol.handled is True
    assert "volume" in vol.response.lower()

    spotify = handle_reflex("play Daft Punk on spotify", ks, execute=False)
    assert spotify.handled is True
    assert "daft punk" in spotify.response.lower()

    normal = handle_reflex("summarize my notes", ks, execute=False)
    assert normal.handled is False

    abort = handle_reflex("abort", ks, execute=False)
    assert abort.handled is True
    assert abort.aborted is True
    assert ks.is_triggered() is True


def test_desktop_hud_server_and_core_bridge_forwarding() -> None:
    def _mock_core(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/events"
        return httpx.Response(
            200,
            json={
                "event_id": "evt1",
                "text": "Your Lenovo IP is 192.0.2.10.",
                "brain_used": "ollama",
                "latency_ms": 88,
            },
        )

    settings = TychoSettings(
        _env_file=None,  # type: ignore[call-arg]
        telegram_allowed_user_ids="101",
        tycho_core_url="http://127.0.0.1:8765",
    )
    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(_mock_core))
    bridge = CoreBridgeClient(settings, client=mock_http)
    app = build_desktop_app(
        settings,
        bridge,
        KillSwitch(),
        execute_reflexes=False,
        enable_voice_by_default=False,
    )

    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "TYCHO" in page.text

        state = client.get("/api/state").json()
        assert state["camera_enabled"] is False
        assert state["voice_enabled"] is False

        with client.websocket_connect("/ws") as ws:
            init_msg = ws.receive_json()
            assert init_msg["camera_enabled"] is False

            # 1. Local reflex (<0.2s, does not hit Core)
            ws.send_json({"type": "command", "text": "mute"})
            reflex_reply = ws.receive_json()
            assert reflex_reply["source"] == "reflex"

            # 2. Normal query forwarded to Tycho Core (:8765)
            ws.send_json({"type": "command", "text": "What is my Lenovo IP?"})
            core_reply = ws.receive_json()
            assert core_reply["source"] == "core"
            assert "192.0.2.10" in core_reply["text"]

            # 3. Camera & voice toggles flip state flags
            ws.send_json({"type": "toggle_camera"})
            assert ws.receive_json()["camera_enabled"] is True

            ws.send_json({"type": "toggle_voice"})
            assert ws.receive_json()["voice_enabled"] is True


def test_open_github_routes_to_local_desktop_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_goals: list[str] = []

    def _start_agent(
        self: DesktopAgent,
        goal: str,
        *,
        execute: bool = True,
        on_step: Callable[[str], None] | None = None,
        on_done: Callable[[str], None] | None = None,
    ) -> bool:
        agent_goals.append(goal)
        return True

    monkeypatch.setattr("tycho.desktop.bridge.DesktopAgent.start", _start_agent)

    def _unexpected_core(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Local desktop command reached Core: {request.url}")

    settings = TychoSettings(_env_file=None)  # type: ignore[call-arg]
    core_client = httpx.AsyncClient(transport=httpx.MockTransport(_unexpected_core))
    app = build_desktop_app(
        settings,
        CoreBridgeClient(settings, client=core_client),
        KillSwitch(),
        execute_reflexes=False,
        enable_voice_by_default=False,
    )

    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "Open GitHub"})
        reply = ws.receive_json()

    assert agent_goals == ["Open GitHub"]
    assert reply["source"] == "agent"
    assert reply["brain_used"] == "desktop-agent"
    assert reply["text"] == "On it."
