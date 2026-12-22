"""Windows sign-in launcher. Only keyboard shortcuts stay active after Exit."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import import_module
from typing import Any

from tycho.desktop.shortcuts import Shortcuts

_PREFIX = "Local\\Tycho.Desktop."


def signal(name: str) -> bool:
    """Notify an existing launcher in this Windows session, if present."""
    if sys.platform != "win32":
        return False
    events = import_module("win32event")
    try:
        handle = events.OpenEvent(2, False, _PREFIX + name)  # EVENT_MODIFY_STATE
    except events.error:
        return False
    events.SetEvent(handle)
    return True


@contextmanager
def desktop_session() -> Iterator[None]:
    """Allow the launcher to wait for a desktop that predates installation."""
    if sys.platform != "win32":
        yield
        return
    events = import_module("win32event")
    active = events.CreateMutex(None, False, _PREFIX + "active")
    events.WaitForSingleObject(active, events.INFINITE)
    try:
        yield
    finally:
        events.ReleaseMutex(active)


def _wait_for_launch(stop: Any) -> list[str] | None:
    events = import_module("win32event")
    names = ("capsule", "desktop", "background", "windowed")
    handles = [events.CreateEvent(None, False, False, _PREFIX + name) for name in names]
    keys = Shortcuts(lambda: events.SetEvent(handles[0]), lambda: events.SetEvent(handles[1]))
    keys.start()
    try:
        index = events.WaitForMultipleObjects([stop, *handles], False, events.INFINITE)
        if index == events.WAIT_OBJECT_0:
            return None
        mode = names[index - events.WAIT_OBJECT_0 - 1]
    finally:
        keys.stop()
    return [] if mode == "desktop" else ["--" + mode]


def main() -> None:
    if sys.platform != "win32":
        return
    events = import_module("win32event")
    api = import_module("win32api")
    instance = events.CreateMutex(None, False, _PREFIX + "launcher")
    if api.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return
    try:
        stop = events.CreateEvent(None, True, False, _PREFIX + "stop")
        args: list[str] | None = ["--background"]
        while args is not None:
            # Wait on the process handle, without polling or retaining any audio devices.
            subprocess.run([sys.executable, "-m", "tycho.desktop.main", *args], check=False)
            with desktop_session():
                pass
            if events.WaitForSingleObject(stop, 0) == events.WAIT_OBJECT_0:
                break
            args = _wait_for_launch(stop)
    finally:
        instance.Close()


if __name__ == "__main__":
    main()
