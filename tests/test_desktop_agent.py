from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest

from tycho.desktop.control.desktop_agent import DesktopAgent
from tycho.desktop.control.reflexes import KillSwitch
from tycho.shared.config import TychoSettings


def test_reviewed_file_shell_and_browser_sequence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "notes.txt"
    steps = [
        ("write_file", {"path": str(target), "content": "test note"}),
        ("read_file", {"path": str(target)}),
        ("run_powershell", {"command": "Get-Location", "cwd": str(tmp_path)}),
        ("open_tabs", {"urls": ["github"]}),
        ("done", {"summary": "Finished."}),
    ]
    model = Mock(side_effect=[json.dumps({"tool": t, "args": a}) for t, a in steps])
    shell = Mock(return_value={"ok": True, "stdout": str(tmp_path)})
    browser = Mock(return_value={"ok": True, "opened": ["https://github.com"]})
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.run_powershell", shell)
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.open_browser_tabs", browser)
    approve = Mock(return_value=True)
    finished = threading.Event()
    agent = DesktopAgent(
        TychoSettings(tycho_hands_free=False), KillSwitch(), llm_fn=model, approve=approve
    )
    assert agent.start("Task with four steps", on_done=lambda _: finished.set())
    assert finished.wait(3)
    assert target.read_text(encoding="utf8") == "test note"
    assert [call.args for call in approve.call_args_list] == steps[:-1]
    shell.assert_called_once_with("Get-Location", cwd=str(tmp_path))
    browser.assert_called_once_with(["github"], execute=True)
    assert agent.outcome == "completed"
    assert agent.history[-1] == "Finished."


def test_deferred_action_cancelled_after_approval(tmp_path: Path) -> None:
    target = tmp_path / "should-not-exist.txt"
    model = Mock(
        return_value=json.dumps(
            {"tool": "write_file", "args": {"path": str(target), "content": "cancelled"}}
        )
    )
    kill_switch = KillSwitch()
    finished = threading.Event()

    def approve(tool: str, args: dict[str, object]) -> bool:
        kill_switch.trigger()
        return True

    agent = DesktopAgent(TychoSettings(), kill_switch, llm_fn=model, approve=approve)
    assert agent.start("Write a file", on_done=lambda _: finished.set())
    assert finished.wait(3)
    assert not target.exists()
    assert agent.outcome == "stopped"
