"""Own Windows thread hotkeys, including conflict detection and shutdown."""

from __future__ import annotations

import contextlib
import json
import logging
import sys
import threading
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)
PREFS = Path("data/shortcuts.json")
DEFAULTS = ("ctrl+space", "ctrl+shift+space")


def chord(text: str) -> tuple[int, int]:
    *mods, key = text.lower().replace(" ", "").split("+")
    flags = {"ctrl": 2, "shift": 4, "alt": 1}
    if not mods or len(set(mods)) != len(mods) or not set(mods) <= flags.keys():
        raise ValueError("Use Ctrl or Alt with Space, a letter or a digit.")
    if not {"ctrl", "alt"}.intersection(mods):
        raise ValueError("Include Ctrl or Alt.")
    if key != "space" and not (len(key) == 1 and key.isascii() and key.isalnum()):
        raise ValueError("Choose Space, a letter or a digit.")
    return 0x4000 | sum(flags[m] for m in mods), 32 if key == "space" else ord(key.upper())


def validate(command: str, desktop: str) -> tuple[str, str]:
    if chord(command) == chord(desktop):
        raise ValueError("Choose two different shortcuts.")
    return command, desktop


def preferences() -> tuple[str, str]:
    try:
        keys = json.loads(PREFS.read_text(encoding="utf8"))
        return validate(str(keys["command"]), str(keys["desktop"]))
    except (OSError, KeyError, TypeError, ValueError):
        return DEFAULTS


class Shortcuts:
    def __init__(self, command: Callable[[], None], desktop: Callable[[], None]) -> None:
        self.actions = (command, desktop)
        self.keys = preferences()
        self.registered = [False, False]
        self.ready = threading.Event()
        self.tid = 0
        self.worker = threading.Thread(target=self._pump, daemon=True, name="tycho-shortcuts")

    def start(self) -> None:
        if sys.platform == "win32":
            self.worker.start()
            self.ready.wait(1)

    def stop(self) -> None:
        if sys.platform == "win32" and self.worker.is_alive() and self.tid:
            import ctypes

            ctypes.windll.user32.PostThreadMessageW(self.tid, 0x12, 0, 0)
            self.worker.join(1)

    def _pump(self) -> None:
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes.wintypes import MSG

        api = ctypes.windll.user32
        msg = MSG()
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        api.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        try:
            for index, key in enumerate(self.keys):
                self.registered[index] = bool(api.RegisterHotKey(None, index + 1, *chord(key)))
                if not self.registered[index]:
                    logger.warning("Shortcut unavailable: %s", key)
            self.ready.set()
            while api.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x312 and msg.wParam in (1, 2):
                    with contextlib.suppress(RuntimeError):
                        self.actions[msg.wParam - 1]()
        finally:
            for index, ok in enumerate(self.registered):
                if ok:
                    api.UnregisterHotKey(None, index + 1)
            self.registered[:] = [False, False]
