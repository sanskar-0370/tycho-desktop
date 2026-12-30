from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from importlib import import_module
from pathlib import Path

logger = logging.getLogger(__name__)
HUD_TITLE = "TYCHO · Draconis"
SKYDIVE_TITLE = "Skydive · Tycho"
HUD_URL = "http://127.0.0.1:8766"
# Chromium's View > Full screen command (chrome/app/chrome_command_ids.h).
_IDC_FULLSCREEN = 34030
_launch_lock = threading.Lock()
_last_launch = 0.0


def find_chromium_browser() -> Path | None:
    """Locate Chrome or Edge on Windows for dedicated --app full-screen mode."""
    program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    local_app_data = os.environ.get("LOCALAPPDATA", "")

    candidates = [
        Path(program_files) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(program_files_x86) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(program_files_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(program_files) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for path in candidates:
        if path.is_file():
            return path

    for exe in ("chrome", "msedge"):
        found = shutil.which(exe)
        if found:
            return Path(found)
    return None


def build_hud_launch_cmd(
    browser_exe: Path,
    url: str,
    profile_dir: Path,
    *,
    fullscreen: bool = True,
) -> list[str]:
    cmd = [
        str(browser_exe),
        f"--user-data-dir={profile_dir}",
        f"--app={url}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if fullscreen:
        cmd.append("--start-fullscreen")
    elif url == HUD_URL + "/skydive":
        cmd.append("--window-size=560,370")
    return cmd


def launch_hud_window(
    url: str = "http://127.0.0.1:8766",
    profile_dir: Path | None = None,
    *,
    fullscreen: bool = True,
) -> bool:
    """Open the TYCHO HUD in a dedicated Chromium app window, falling back to default browser."""
    browser = find_chromium_browser()
    target_profile = profile_dir or (Path.cwd() / "hud_profile")
    target_profile.mkdir(parents=True, exist_ok=True)

    if browser is not None:
        cmd = build_hud_launch_cmd(browser, url, target_profile, fullscreen=fullscreen)
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            logger.info("Launched TYCHO HUD via %s", browser.name)
            return True
        except Exception as exc:
            logger.warning("Chromium HUD launch failed (%s); falling back to default browser.", exc)

    return bool(webbrowser.open(url))


def _window(title_substring: str) -> int | None:
    import ctypes

    if sys.platform != "win32" or not title_substring.strip():
        return None

    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None

    user32 = windll.user32
    found_hwnd: list[int] = []
    needle = title_substring.lower()

    enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = int(user32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.lower()
        if title.startswith(needle) if title_substring == HUD_TITLE else needle in title:
            found_hwnd.append(hwnd)
            return False
        return True

    user32.EnumWindows(enum_proc_type(_callback), 0)
    return found_hwnd[0] if found_hwnd else None


def _set_hud_fullscreen(hwnd: int, enabled: bool) -> None:
    """Use Chromium's native fullscreen only for the Tycho window on its own display."""
    if sys.platform != "win32":
        return
    try:
        gui = import_module("win32gui")
        api = import_module("win32api")
        con = import_module("win32con")
        for _ in range(2):
            if (
                gui.GetClassName(hwnd) != "Chrome_WidgetWin_1"
                or not gui.GetWindowText(hwnd).startswith(HUD_TITLE)
                or gui.IsIconic(hwnd)
            ):
                return
            monitor = api.MonitorFromWindow(hwnd, con.MONITOR_DEFAULTTONEAREST)
            bounds = api.GetMonitorInfo(monitor)["Monitor"]
            if (gui.GetWindowRect(hwnd) == bounds) == enabled:
                return
            # Target the app's menu so a held Ctrl key or a focus change during
            # hotkey activation cannot intercept a simulated F11.
            gui.PostMessage(hwnd, con.WM_COMMAND, _IDC_FULLSCREEN, 0)
            # Chrome can ignore a toggle during a restore transition.
            for _poll in range(12):
                time.sleep(0.035)
                if (gui.GetWindowRect(hwnd) == bounds) == enabled:
                    return
        logger.warning("Timed out changing the HUD fullscreen mode")
    except Exception as exc:
        logger.warning("Could not change HUD fullscreen mode: %s", exc)


def exit_hud_fullscreen() -> None:
    hwnd = _window(HUD_TITLE)
    if hwnd:
        _set_hud_fullscreen(hwnd, False)


def bring_hud_to_foreground(title_substring: str = HUD_TITLE, *, fullscreen: bool = False) -> bool:
    """Restore a minimized window without unmaximizing a visible one."""
    import ctypes

    hwnd = _window(title_substring)
    if not hwnd or sys.platform != "win32":
        return False

    user32 = ctypes.windll.user32
    restoring = user32.IsIconic(hwnd)
    if restoring:
        user32.ShowWindow(hwnd, 9)
    if not user32.SetForegroundWindow(hwnd):
        if title_substring == HUD_TITLE:
            # Windows may deny keyboard focus to a background process. Raise the
            # HUD without sending keystrokes or leaving it pinned over other apps.
            flags = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)
            user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)
        user32.FlashWindow(hwnd, True)
    if fullscreen and title_substring == HUD_TITLE:
        if restoring:
            time.sleep(0.1)
        _set_hud_fullscreen(hwnd, True)
    return True


def show_hud(*, wake: bool = False, fullscreen: bool = True) -> bool:
    global _last_launch
    with _launch_lock:
        if bring_hud_to_foreground(fullscreen=fullscreen):
            return True
        if time.monotonic() - _last_launch < 4:
            return True
        url = HUD_URL + ("/?wake=1" if wake else "")
        opened = launch_hud_window(url, fullscreen=fullscreen)
        if opened:
            _last_launch = time.monotonic()
        return opened


def minimize_hud(*, include_skydive: bool = True) -> int | None:
    """Return only the Skydive window we temporarily moved out of the way."""
    import ctypes

    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    hidden = None
    for title in ((SKYDIVE_TITLE, HUD_TITLE) if include_skydive else (HUD_TITLE,)):
        hwnd = _window(title)
        if hwnd and not user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 6)
            if title == SKYDIVE_TITLE:
                hidden = hwnd
            time.sleep(0.25)
    return hidden


def restore_skydive(hwnd: int | None) -> None:
    """Restore the same window without taking keyboard focus from the user's app."""
    if sys.platform != "win32" or not isinstance(hwnd, int):
        return
    gui = import_module("win32gui")
    try:
        if gui.IsIconic(hwnd) and SKYDIVE_TITLE in gui.GetWindowText(hwnd):
            gui.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
    except gui.error:
        pass  # The session was closed while the task ran.
