"""Resolve Windows applications by identity and observe their visible windows."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path


@dataclass(frozen=True)
class App:
    name: str
    target: str
    source: str


def key(name: str) -> str:
    return re.sub(r"[\s._-]+", "", name.strip().casefold().removesuffix(".exe"))


def _registry() -> Iterator[App]:
    if sys.platform != "win32":
        return
    reg = import_module("winreg")
    root = r"Software\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (reg.HKEY_CURRENT_USER, reg.HKEY_LOCAL_MACHINE):
        for view in (reg.KEY_WOW64_64KEY, reg.KEY_WOW64_32KEY):
            with suppress(OSError), reg.OpenKey(hive, root, 0, reg.KEY_READ | view) as base:
                for i in range(reg.QueryInfoKey(base)[0]):
                    with suppress(OSError, ValueError):
                        name = reg.EnumKey(base, i)
                        target = os.path.expandvars(str(reg.QueryValue(base, name)).strip('"'))
                        if (
                            target.lower().endswith(".exe")
                            and not target.startswith("\\\\")
                            and Path(target).is_absolute()
                        ):
                            yield App(name, target, "App Paths")


def _shell() -> Iterator[App]:
    if sys.platform != "win32":
        return
    com = import_module("pythoncom")
    com.CoInitialize()
    try:
        folder = (
            import_module("win32com.client")
            .Dispatch("Shell.Application")
            .NameSpace("shell:AppsFolder")
        )
        if folder:
            for item in folder.Items():
                with suppress(com.com_error):
                    identifier = str(item.Path)
                    if re.fullmatch(r"[\w.-]+![\w.-]+", identifier):
                        yield App(str(item.Name), identifier, "AppsFolder")
    except com.com_error:
        return
    finally:
        com.CoUninitialize()


def _shortcuts() -> Iterator[App]:
    for var in ("APPDATA", "PROGRAMDATA"):
        if var in os.environ:
            root = Path(os.environ[var]) / "Microsoft/Windows/Start Menu/Programs"
            for path in root.rglob("*.lnk"):
                if path.parent.name != "Startup" and not path.is_symlink():
                    yield App(path.stem, str(path), "Start Menu")


_lock = threading.Lock()
_catalog: tuple[App, ...] = ()
_expires = 0.0


def catalog() -> tuple[App, ...]:
    global _catalog, _expires
    if sys.platform != "win32":
        return ()
    with _lock:
        if time.monotonic() >= _expires:
            _catalog = tuple(dict.fromkeys((*_registry(), *_shell(), *_shortcuts())))
            _expires = time.monotonic() + 90
        return _catalog


def lookup(name: str, alias: str, entries: Iterable[App], *, args: bool = False) -> App:
    """Prefer exact names, then unique word prefixes. Never guess between products."""
    names = {key(name), key(alias)}
    matches: list[tuple[int, App]] = []
    for app in entries:
        if args and app.source != "App Paths":
            continue
        exact = key(app.name) in names
        prefix = len(key(name)) >= 3 and app.name.casefold().startswith(name.casefold() + " ")
        if (exact or prefix) and (app.source == "AppsFolder" or Path(app.target).is_file()):
            matches.append((0 if exact else 1, app))
    if not matches:
        raise ValueError(f"Could not find {name} among the installed Windows apps.")
    best = min(rank for rank, _ in matches)
    choices = [app for rank, app in matches if rank == best]
    if best and len({key(a.name) for a in choices}) > 1:
        raise ValueError(
            "Several apps match. Use the full name: "
            + ", ".join(sorted({a.name for a in choices})[:4])
        )
    for source in ("App Paths", "AppsFolder", "Start Menu"):
        group = [app for app in choices if app.source == source]
        if group:
            if source != "App Paths" and len({a.target.casefold() for a in group}) > 1:
                raise ValueError("Multiple installations match. Use the exact app name.")
            return group[0]
    raise ValueError("No usable launch target.")


def resolve(name: str, alias: str, *, args: bool = False) -> App:
    if not key(name) or not re.fullmatch(r"[\w .()+&'-]+", name):
        raise ValueError("Use an installed application name.")
    exe = alias if alias.lower().endswith(".exe") else alias + ".exe"
    for raw in os.get_exec_path():
        directory = Path(raw.strip('"'))
        if not directory.is_absolute() or raw.startswith("\\\\") or directory == Path.cwd():
            continue
        path = directory / exe
        if path.is_file():
            return App(name, str(path), "PATH")
    return lookup(name, alias, catalog(), args=args)


def _visible(app: App, alias: str, pid: int) -> set[int]:
    if sys.platform != "win32":
        return set()
    gui = import_module("win32gui")
    process = import_module("win32process")
    ps = import_module("psutil")
    names = {key(app.name), key(alias), key(Path(app.target).stem)}
    if "calc" in names:
        names.update({"calculator", "calculatorapp"})
    found: set[int] = set()

    def visit(hwnd: int, _: object) -> None:
        if not gui.IsWindowVisible(hwnd) or gui.IsIconic(hwnd):
            return
        title = gui.GetWindowText(hwnd)
        if not title or title.startswith(("TYCHO ·", "Skydive ·")):
            return
        owner = process.GetWindowThreadProcessId(hwnd)[1]
        parts = {key(x) for x in re.split(r"\s+[-–—|·]\s+", title)}
        if owner == pid or names & parts:
            found.add(hwnd)
        else:
            with suppress(ps.Error):
                if key(ps.Process(owner).name()) in names:
                    found.add(hwnd)

    gui.EnumWindows(visit, None)
    return found


def launch(name: str, alias: str, args: list[str], stop: Callable[[], bool]) -> dict[str, object]:
    if sys.platform != "win32":
        raise ValueError("Windows application discovery requires Windows.")
    app = resolve(name, alias, args=bool(args))
    gui = import_module("win32gui")
    before = _visible(app, alias, 0)
    if stop():
        raise ValueError("Launch cancelled.")
    pid = 0
    if app.source == "AppsFolder":
        os.startfile("shell:AppsFolder\\" + app.target)
    elif app.source == "Start Menu":
        os.startfile(app.target)
    else:
        pid = subprocess.Popen(
            [app.target, *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ).pid
    deadline = time.monotonic() + 9
    while time.monotonic() < deadline and not stop():
        matches = _visible(app, alias, pid)
        front = gui.GetForegroundWindow()
        new = matches - before
        handle = front if front in matches else next(iter(new)) if len(new) == 1 else 0
        if handle:
            return {"ok": True, "window": handle, "source": app.source, "cmd": [app.target, *args]}
        time.sleep(0.12)
    raise ValueError(f"Windows received the launch request for {name}, but no window was verified.")
