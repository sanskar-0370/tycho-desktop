from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.capsule import placement
from tycho.desktop.control.desktop_agent import DesktopAgent
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.vision_loop import VisionControlLoop, is_voice_abort
from tycho.desktop.control.workflows import Step, files, location, plan
from tycho.desktop.shortcuts import chord, validate
from tycho.shared.config import TychoSettings


def test_shortcut_collision_and_monitor_geometry() -> None:
    assert chord("Ctrl + Shift + Space") == (0x4006, 32)
    with pytest.raises(ValueError):
        validate("ctrl+shift+k", "SHIFT+CTRL+K")
    for key in ("esc", "alt+", "ctrl+ctrl+z", "shift+s"):
        with pytest.raises(ValueError):
            chord(key)
    for bounds in ((0, 0, 1920, 1080), (-1366, -240, 0, 520), (1920, 100, 2450, 981)):
        for scale in (1, 1.25, 2):
            x, y, w = placement(bounds, scale, True)
            assert abs(x + w / 2 - (bounds[0] + bounds[2]) / 2) <= 1
            assert y > bounds[1] and x > bounds[0]


def test_real_file_sequence_and_collisions(tmp_path: Path) -> None:
    home = tmp_path

    def perform(command: str) -> str:
        return files(plan(command)[0], lambda: False, home)

    perform("create folder Downloads")
    perform("create file notes.txt in Downloads")
    path = home / "Downloads" / "notes.txt"
    path.write_text("content")
    perform("copy Downloads/notes.txt to spare.txt")
    perform("rename spare.txt to copy.txt")
    perform("move copy.txt to Downloads")
    with pytest.raises(FileExistsError):
        perform("copy Downloads/notes.txt to Downloads/copy.txt")
    assert "notes.txt" in perform("find notes in downloads")
    assert "Moved 2" in perform("Organize my Downloads folder according to file type.")
    assert (path.parent / "txt" / "copy.txt").read_text() == "content"
    path.write_text("new")
    assert "Skipped 1" in perform("organize downloads")
    assert path.read_text() == "new"
    assert "Stopped" in files(Step("organize", "Downloads"), lambda: True, home)
    for name in ("../file", ".env", "Downloads/.env.prod"):
        with pytest.raises(ValueError):
            location(name, home)


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Arrange Chrome and VS Code side by side.", "arrange"),
        ("Open Chrome and search for the latest Python documentation", "search"),
        ("Open VS Code and launch my Tycho project", "project"),
        ("Find the PDF I downloaded yesterday.", "yesterday"),
        ("fill the City field with Mumbai", "fill"),
        ("click the Save button", "invoke"),
        ("next tab", "tab"),
        ("open installed app Paint Pro", "installed"),
        ("open notepad and write down a note", "launch"),
    ],
)
def test_structured_routes(text: str, kind: str) -> None:
    assert plan(text)[0].kind == kind


def test_vision_review_declined_before_input(monkeypatch: pytest.MonkeyPatch) -> None:
    move = Mock()
    monkeypatch.setattr("tycho.desktop.control.vision_loop.execute_vision_action", move)
    done = threading.Event()
    loop = VisionControlLoop(
        TychoSettings(tycho_hands_free=False),
        KillSwitch(),
        approve=lambda *_: False,
        capture_fn=lambda: ("image", (1024, 768)),
        infer_fn=lambda *_: '{"action":"click","x":0,"y":2}',
    )
    loop.start("click", on_done=lambda _: done.set())
    assert done.wait(2)
    assert loop.outcome == "stopped"
    move.assert_not_called()
    assert is_voice_abort("Stop the current task.")


def test_no_repeat_or_secret_leak_in_model_actions() -> None:
    model = Mock(return_value=json.dumps({"tool": "focus_window", "args": {"title": "example"}}))
    done = threading.Event()
    agent = DesktopAgent(TychoSettings(), KillSwitch(), llm_fn=model)
    assert agent.start("task", execute=False, on_done=lambda _: done.set())
    assert done.wait(2) and model.call_count == 2
    assert "repeated" in agent.history[-1]
    assert agent.outcome == "error"


def test_screen_permission_and_secret_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    read = Mock()
    monkeypatch.setattr("tycho.desktop.bridge.read_screen", read)
    core = Mock()
    app = build_desktop_app(
        TychoSettings(tycho_hands_free=False),
        core,
        KillSwitch(),
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws?live=1") as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "Read what is currently on my screen."})
        req = ws.receive_json()["pending"]
        assert req["tool"] == "read_screen_once"
        ws.send_json({"type": "decision", "allow": False, "id": req["id"]})
        assert ws.receive_json()["pending"] is None
        assert ws.receive_json()["status"] == "stopped"
        ws.send_json({"type": "command", "text": "type my password"})
        assert ws.receive_json()["status"] == "error"
    read.assert_not_called()
    core.send_command.assert_not_called()


def test_verified_two_step_plan_and_refusal(tmp_path: Path) -> None:
    approval = Mock(side_effect=[True, True])
    agent = DesktopAgent(TychoSettings(), KillSwitch(), approve=approval)
    done = threading.Event()
    target = tmp_path / "practice.txt"
    text = f"create file {target} then rename {target} to result.txt"
    assert agent.start(text, on_done=lambda _: done.set())
    assert done.wait(2)
    assert agent.outcome == "completed" and approval.call_count == 2
    assert (tmp_path / "result.txt").is_file() and not target.exists()
    done.clear()
    agent = DesktopAgent(TychoSettings(), KillSwitch(), approve=lambda *_: False)
    assert agent.start(text, on_done=lambda _: done.set())
    assert done.wait(2)
    assert agent.outcome == "stopped" and not target.exists()


@pytest.mark.parametrize("cold_start", [False, True])
def test_capsule_voice_and_text_on_one_bridge(
    monkeypatch: pytest.MonkeyPatch, cold_start: bool
) -> None:
    from tycho.desktop.audio.stt import VoiceListener
    from tycho.desktop.audio.wake import WakeWordDaemon
    from tycho.desktop.capsule import Capsule
    from tycho.desktop.shortcuts import Shortcuts

    instances: list[Capsule] = []
    keys: list[Shortcuts] = []

    def opened(self: Capsule) -> bool:
        self.visible = True
        instances.append(self)
        return True

    def start(self: WakeWordDaemon) -> None:
        assert self.shortcuts
        keys.append(self.shortcuts)

    monkeypatch.setattr(Capsule, "show", opened)
    monkeypatch.setattr(WakeWordDaemon, "start", start)
    monkeypatch.setattr("tycho.desktop.bridge.play_wake_chime", lambda: None)
    hud = Mock()
    monkeypatch.setattr("tycho.desktop.bridge.show_hud", hud)
    listener = VoiceListener()
    connected = threading.Event()

    def record() -> bytes:
        assert connected.wait(3)
        return b"test"

    monkeypatch.setattr(listener, "record_command_until_silence", record)
    monkeypatch.setattr(listener, "transcribe", lambda _: "Open GitHub")
    core = Mock()
    app = build_desktop_app(
        TychoSettings(),
        core,
        KillSwitch(),
        enable_voice_by_default=False,
        listener=listener,
        enable_wake_daemon=True,
        open_capsule=cold_start,
        execute_reflexes=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        connected.set()
        if not cold_start:
            keys[0].actions[0]()
        for site in ["github.com", "youtube.com"]:
            if "youtube" in site:
                instances[0].dispatch("text", "Open YouTube")
            while (msg := ws.receive_json()).get("status") != "completed":
                assert msg.get("status") != "error"
            assert site in msg["text"]
        keys[0].actions[1]()
        # A persistent idle capsule can start another voice turn without reopening.
        keys[0].actions[0]()
        assert ws.receive_json()["type"] == "listening"
        while (msg := ws.receive_json()).get("status") != "completed":
            assert msg.get("status") != "error"
        assert "github.com" in msg["text"]
        instances[0].dispatch("cancel", "")
        assert ws.receive_json()["status"] == "stopped"
        assert instances[0].visible
    assert hud.called and len(instances) == 1
    core.send_command.assert_not_called()
