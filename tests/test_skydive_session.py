from __future__ import annotations

from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tycho.desktop.audio.wake import WakeWordDaemon
from tycho.desktop.bridge import build_desktop_app, is_session_end
from tycho.desktop.capsule import Capsule
from tycho.desktop.control.reflexes import KillSwitch
from tycho.shared.config import TychoSettings


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("End this session.", True),
        ("Hey Tycho, close Skydive!", True),
        ("Please finish the session", True),
        ("dismiss the capsule", True),
        ("stop", False),
        ("that's all", False),
        ("Open Notepad and write end this session", False),
        ("Close this session and delete the file", False),
        ("How do I close Skydive?", False),
    ],
)
def test_session_end_intent(phrase: str, expected: bool) -> None:
    assert is_session_end(phrase) is expected


@pytest.mark.parametrize("dismiss", ["wake", "spoken", "typed", "button"])
def test_skydive_session_lifetime(monkeypatch: pytest.MonkeyPatch, dismiss: str) -> None:
    listener, core = Mock(), Mock()
    listener.is_model_loaded = False
    listener.record_command_until_silence.side_effect = [b"Open GitHub", b"", b"End this session."]
    listener.transcribe.side_effect = bytes.decode
    daemons: list[WakeWordDaemon] = []
    windows: list[Capsule] = []
    events: list[str] = []

    def opened(self: Capsule) -> bool:
        self.visible = True
        windows.append(self)
        return True

    def posted(self: Capsule, data: dict[str, object]) -> None:
        events.append(str(data["type"]))
        if data["type"] == "hide":
            self.visible = False

    monkeypatch.setattr(Capsule, "show", opened)
    monkeypatch.setattr(Capsule, "post", posted)
    monkeypatch.setattr(WakeWordDaemon, "start", lambda self: daemons.append(self))
    monkeypatch.setattr("tycho.desktop.bridge.play_wake_chime", lambda: None)
    hud = Mock()
    monkeypatch.setattr("tycho.desktop.bridge.show_hud", hud)
    app = build_desktop_app(
        TychoSettings(),
        core,
        KillSwitch(),
        listener=listener,
        enable_wake_daemon=True,
        enable_voice_by_default=False,
        follow_up_seconds=5,
        execute_reflexes=False,
        popup_on_wake=True,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws?live=1&surface=skydive") as ws:
        ws.receive_json()
        daemon = daemons[0]
        assert daemon.shortcuts
        daemon.shortcuts.actions[0]()
        while (msg := ws.receive_json()).get("type") != "ready":
            assert msg.get("status") != "error"
        while (msg := ws.receive_json()).get("type") != "listening" or msg["active"]:
            assert msg.get("type") != "session_ended"
        assert windows[0].visible and "hide" not in events
        ws.send_json({"type": "command", "text": "Open YouTube"})
        while (msg := ws.receive_json()).get("status") != "completed":
            assert msg.get("status") != "error"
        assert "youtube.com" in msg["text"]
        ws.send_json({"type": "abort"})
        while (msg := ws.receive_json()).get("status") != "stopped":
            assert msg.get("type") != "session_ended"
        assert windows[0].visible and "hide" not in events
        if dismiss == "wake":
            for private in (True, False):
                ws.send_json({"type": "privacy", "enabled": private})
                while ws.receive_json().get("privacy") is not private:
                    pass
            assert "clear" in events and "hide" not in events
            assert daemon._abort_active and daemon._abort_active("end this session")
            daemon._on_wake("end this session")
        elif dismiss == "spoken":
            ws.send_json({"type": "listen_once"})
        elif dismiss == "typed":
            ws.send_json({"type": "command", "text": "Close Skydive"})
        else:
            windows[0].dispatch("close", "")
        while (msg := ws.receive_json()).get("type") != "session_ended":
            assert msg.get("status") != "error"
        assert events.count("hide") == 1 and not windows[0].visible
        assert client.get("/api/state").status_code == 200
    assert daemon._abort_active and not daemon._abort_active("end this session")
    hud.assert_not_called()
    core.send_command.assert_not_called()
