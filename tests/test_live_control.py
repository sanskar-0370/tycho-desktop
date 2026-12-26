from __future__ import annotations

import os
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.control import apps, workflows
from tycho.desktop.control.desktop_agent import DesktopAgent
from tycho.desktop.control.live_browser import LiveBrowser, destination
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.workflows import Step, plan, routine_step
from tycho.shared.config import TychoSettings

FORM = (
    "Open Chrome then go to https://example.org/form then fill the City field with Pune "
    "then click the Preview button then verify text Selected Pune"
)


def test_windows_catalog_fallbacks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "Microsoft/Windows/Start Menu/Programs/Tools"
    folder.mkdir(parents=True)
    link = folder / "Studio Editor.lnk"
    link.touch()
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.delenv("PROGRAMDATA", raising=False)
    (shortcut,) = apps._shortcuts()
    assert apps.lookup("studio", "studio", [shortcut]).target == str(link)
    registry = apps.App("editor.exe", str(tmp_path / "editor.exe"), "App Paths")
    packaged = apps.App("Studio Editor", "Studio_family!App", "AppsFolder")
    entries = [shortcut, registry, packaged]
    assert apps.lookup("studio-editor", "editor", entries) == packaged
    Path(registry.target).touch()
    assert apps.lookup("Studio Editor", "editor", entries) == registry
    with pytest.raises(ValueError, match="Several apps"):
        apps.lookup("studio", "studio", [shortcut, apps.App("Studio Max", "s!m", "AppsFolder")])
    monkeypatch.setattr(os, "get_exec_path", lambda: [".", str(tmp_path)])
    assert apps.resolve("Editor", "editor").source == "PATH"
    with pytest.raises(ValueError):
        apps.resolve("../editor", "../editor")


def test_packaged_launch_needs_visible_window(monkeypatch: pytest.MonkeyPatch) -> None:
    app = apps.App("Clock", "Clock_family!App", "AppsFolder")
    start = Mock()
    monkeypatch.setattr(apps, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(apps, "resolve", Mock(return_value=app))
    monkeypatch.setattr(
        apps, "import_module", Mock(return_value=Mock(GetForegroundWindow=lambda: 7))
    )
    monkeypatch.setattr(apps, "os", SimpleNamespace(startfile=start))
    monkeypatch.setattr(apps, "_visible", Mock(side_effect=[set(), set(), {7}, set()]))
    with pytest.raises(ValueError, match="cancelled"):
        apps.launch("Clock", "Clock", [], lambda: True)
    start.assert_not_called()
    assert apps.launch("Clock", "Clock", [], lambda: False)["window"] == 7
    start.assert_called_once_with(r"shell:AppsFolder\Clock_family!App")
    monkeypatch.setattr(apps, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 10])))
    with pytest.raises(ValueError, match="no window"):
        apps.launch("Clock", "Clock", [], lambda: False)
    assert start.call_count == 2


def test_full_plan_and_context() -> None:
    assert plan(FORM) == [
        Step("website", "https://example.org/form", "chrome"),
        Step("web_fill", "City", "Pune"),
        Step("web_invoke", "Preview", "button"),
        Step("web_verify", "Selected Pune"),
    ]
    assert plan("In browser, click the Help link") == [Step("web_invoke", "Help", "link")]
    assert plan("Open Edge then visit GitHub then scroll down") == [
        Step("website", "https://github.com", "edge"),
        Step("web_scroll", "down"),
    ]
    assert plan("open Clock then click the Timer button") == [
        Step("installed", "Clock"),
        Step("invoke", "Timer", "button"),
    ]
    assert plan("open Edge then search for Syntax")[0] == Step("search", "Edge", "Syntax")
    assert not plan(FORM + " then do something unknown")
    assert not plan(" then ".join(["open Clock"] * 9))
    assert not plan("Open Notepad and write a file")
    assert plan("Open Notepad and write Hello then goodbye")[-1].value == "Hello then goodbye"
    assert not routine_step(plan("in browser click the Send button")[0])
    assert not routine_step(plan("Open Uninstall Manager")[0])


@pytest.mark.parametrize("url", ["file:///foo", "javascript:test", "https://user@example.org"])
def test_no_unsafe_page(url: str) -> None:
    with pytest.raises(ValueError):
        destination(Step("website", url))


def test_browser_cancel_and_closed_session() -> None:
    browser = LiveBrowser()
    try:
        with pytest.raises(ValueError, match="cancelled"):
            browser.execute(Step("website", "https://example.org"), lambda: True)
        with pytest.raises(ValueError, match="Open a page"):
            browser.execute(Step("web_verify", "Example"), lambda: False)
    finally:
        browser.close()


def test_lost_native_target_blocks_click(monkeypatch: pytest.MonkeyPatch) -> None:
    ui = Mock()
    ui.UIAutomationInitializerInThread.return_value = threading.Lock()
    ui.GetForegroundControl.return_value.NativeWindowHandle = 43
    monkeypatch.setattr(workflows, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(workflows, "import_module", lambda _: ui)
    with pytest.raises(ValueError, match="lost focus"):
        workflows.perform(
            Step("invoke", "Play", "button"), lambda: False, workflows.NativeTarget(42)
        )
    ui.GetForegroundControl.return_value.ButtonControl.assert_not_called()


@pytest.mark.parametrize("case", ["success", "preview", "failure", "stop", "shell"])
def test_agent_stops_before_unverified_actions(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    done = threading.Event()
    review = Mock(return_value=False)
    model = Mock(return_value='{"tool":"run_powershell","args":{"command":"Get-Date"}}')
    agent = DesktopAgent(
        TychoSettings(tycho_hands_free=True), KillSwitch(), llm_fn=model, approve=review
    )
    execute = Mock(return_value="Verified.")
    monkeypatch.setattr(agent.browser, "execute", execute)
    if case == "failure":
        execute.side_effect = ["Loaded.", ValueError("Missing field.")]
    if case == "stop":
        execute.side_effect = lambda *_: agent.abort()
    goal = "Task navigate a browser to some page" if case == "shell" else FORM
    assert agent.start(goal, execute=case != "preview", on_done=lambda _: done.set())
    assert done.wait(3)
    review.assert_not_called()
    assert (
        execute.call_count
        == {"success": 4, "preview": 0, "failure": 2, "stop": 1, "shell": 0}[case]
    )
    assert agent.outcome == {"failure": "error", "stop": "stopped", "shell": "error"}.get(
        case, "completed"
    )
    if case != "shell":
        model.assert_not_called()
    if case == "success":
        assert any("4/4" in line for line in agent.history)


def test_live_hud_routes_local_and_honors_privacy(monkeypatch: pytest.MonkeyPatch) -> None:
    core, shell, execute = Mock(), Mock(), Mock(return_value="Verified.")
    monkeypatch.setattr(LiveBrowser, "execute", execute)
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.run_powershell", shell)
    app = build_desktop_app(
        TychoSettings(tycho_hands_free=True),
        core,
        KillSwitch(),
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws?live=1") as ws:
        assert ws.receive_json()["hands_free"]
        command = {"type": "command", "text": "Hey Tycho, " + FORM}
        ws.send_json(command)
        while True:
            msg = ws.receive_json()
            assert msg.get("type") != "review" and msg.get("status") not in {"error", "stopped"}
            if msg.get("status") == "completed":
                assert msg["brain_used"] == "desktop-agent"
                break
        while ws.receive_json().get("task", "busy") is not None:
            pass
        ws.send_json({"type": "privacy", "enabled": True})
        while not ws.receive_json().get("privacy"):
            pass
        ws.send_json(command)
        assert ws.receive_json()["status"] == "error"
    assert [c.args[0] for c in execute.call_args_list] == plan(FORM)
    shell.assert_not_called()
    core.send_command.assert_not_called()
