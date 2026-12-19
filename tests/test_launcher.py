from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest

from tycho.desktop import launcher
from tycho.desktop.launcher import build_hud_launch_cmd


def test_build_hud_launch_cmd_fullscreen_and_windowed(tmp_path: Path) -> None:
    exe = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    url = "http://127.0.0.1:8766"

    full_cmd = build_hud_launch_cmd(exe, url, tmp_path, fullscreen=True)
    assert full_cmd[0] == str(exe)
    assert f"--user-data-dir={tmp_path}" in full_cmd
    assert f"--app={url}" in full_cmd
    assert "--start-fullscreen" in full_cmd

    win_cmd = build_hud_launch_cmd(exe, url, tmp_path, fullscreen=False)
    assert "--start-fullscreen" not in win_cmd


def test_fullscreen_targets_only_windowed_hud(monkeypatch: pytest.MonkeyPatch) -> None:
    gui, api, constants = Mock(), Mock(), Mock()
    gui.GetClassName.return_value = "Chrome_WidgetWin_1"
    gui.GetWindowText.return_value = launcher.HUD_TITLE
    gui.IsIconic.return_value = False
    bounds = (-1500, 0, 0, 900)
    gui.GetWindowRect.side_effect = [(-1200, 0, -100, 800), bounds, bounds]
    api.GetMonitorInfo.return_value = {"Monitor": bounds}
    modules = {"win32gui": gui, "win32api": api, "win32con": constants}
    monkeypatch.setattr(launcher, "import_module", modules.__getitem__)
    monkeypatch.setattr(launcher, "sys", Mock(platform="win32"))
    launcher._set_hud_fullscreen(12, True)
    launcher._set_hud_fullscreen(12, True)
    gui.GetWindowText.return_value = "An unrelated browser"
    launcher._set_hud_fullscreen(13, True)
    gui.PostMessage.assert_called_once_with(12, constants.WM_COMMAND, 34030, 0)
