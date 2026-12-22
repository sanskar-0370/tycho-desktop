from __future__ import annotations

import threading
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tycho.desktop import standby
from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.vision_loop import VisionControlLoop, parse_vision_action, routine_input
from tycho.desktop.control.workflows import Step, plan, routine_step
from tycho.shared.config import TychoSettings


@pytest.mark.parametrize(
    "event,expected", [(0, None), (1, ["--capsule"]), (2, []), (3, ["--background"])]
)
def test_standby_releases_shortcuts_before_launch(
    event: int, expected: list[str] | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = Mock(WAIT_OBJECT_0=0)
    events.WaitForMultipleObjects.return_value = event
    keys = Mock()
    monkeypatch.setattr(standby, "import_module", lambda _: events)
    monkeypatch.setattr(standby, "Shortcuts", lambda *_: keys)
    assert standby._wait_for_launch(object()) == expected
    keys.start.assert_called_once()
    keys.stop.assert_called_once()


@pytest.mark.parametrize(
    ("command", "automatic"),
    [
        ("click the Play button", True),
        ("Click pause", True),
        ("click the Send button", False),
        ("click Delete account button", False),
        ("fill City field with Pune", True),
        ("create file notes.txt", True),
        ("create file program.bat", False),
        ("create file stuff/notes.txt", False),
        ("organize downloads", False),
        ("copy notes.txt to copy.txt", False),
        ("Open Chrome and search for Python", True),
    ],
)
def test_direct_commands(command: str, automatic: bool) -> None:
    assert routine_step(plan(command)[0]) is automatic


def test_click_runs_without_either_prompt_and_respects_privacy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    perform = Mock(return_value="Clicked.")
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.perform", perform)
    monkeypatch.setattr("tycho.desktop.bridge.minimize_hud", Mock())
    core = Mock()
    app = build_desktop_app(
        TychoSettings(tycho_hands_free=True),
        core,
        KillSwitch(),
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws?live=1") as ws:
        assert ws.receive_json()["hands_free"]
        command = {"type": "command", "text": "Click the Play button"}
        ws.send_json(command)
        while True:
            event = ws.receive_json()
            assert event["type"] != "review" and event.get("status") != "error"
            if event.get("status") == "completed":
                break
        assert perform.call_args.args[0] == Step("invoke", "Play", "button")
        while ws.receive_json().get("task", "busy") is not None:
            pass
        ws.send_json({"type": "command", "text": "click the Delete button"})
        while not (request := ws.receive_json()).get("pending"):
            assert request.get("status") not in {"completed", "error", "stopped"}
        assert request["pending"]["tool"] == "invoke"
        ws.send_json({"type": "decision", "id": request["pending"]["id"], "allow": False})
        while ws.receive_json().get("task", "busy") is not None:
            pass
        ws.send_json({"type": "privacy", "enabled": True})
        while not ws.receive_json().get("privacy"):
            pass
        ws.send_json(command)
        assert ws.receive_json()["status"] == "error"
        ws.send_json({"type": "command", "text": "type my password"})
        assert ws.receive_json()["status"] == "error"
        perform.assert_called_once()
        core.send_command.assert_not_called()


@pytest.mark.parametrize("label,automatic", [("Play", True), ("Delete", False), ("", False)])
def test_vision_checks_actual_target(
    monkeypatch: pytest.MonkeyPatch, label: str, automatic: bool
) -> None:
    monkeypatch.setattr("tycho.desktop.control.vision_loop._pointer_label", lambda *_: label)
    click = parse_vision_action('{"action":"click","x":25,"y":60,"reason":"Play"}')
    assert routine_input("Click Play", click, (1280, 720), 1) is automatic
    with pytest.raises(ValueError):
        parse_vision_action('{"action":"click"}')


def test_vision_auto_scroll_still_stops_on_escape(monkeypatch: pytest.MonkeyPatch) -> None:
    switch = KillSwitch()
    finish = threading.Event()
    execute = Mock(side_effect=lambda *_a, **_kw: switch.trigger())
    monkeypatch.setattr("tycho.desktop.control.vision_loop.execute_vision_action", execute)
    approve = Mock(return_value=False)
    loop = VisionControlLoop(
        TychoSettings(tycho_hands_free=True),
        switch,
        approve=approve,
        step_delay_s=0,
        capture_fn=lambda: ("image", (1024, 768)),
        infer_fn=lambda *_: '{"action":"scroll","amount":-3}',
    )
    assert loop.start("scroll down", on_done=lambda _: finish.set())
    assert finish.wait(3)
    assert loop.outcome == "stopped"
    execute.assert_called_once()
    approve.assert_not_called()
