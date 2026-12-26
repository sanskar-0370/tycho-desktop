from __future__ import annotations

import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from typing import Any

from tycho.desktop.control import apps
from tycho.desktop.launcher import HUD_URL, bring_hud_to_foreground, show_hud

URL_SHORTCUTS: dict[str, str] = {
    "github": "https://github.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "chatgpt": "https://chatgpt.com",
    "gemini": "https://gemini.google.com",
    "reddit": "https://www.reddit.com",
    "docs": "https://docs.google.com",
    "hud": HUD_URL,
    "tycho": HUD_URL,
    "tyco": HUD_URL,
}

APP_ALIASES: dict[str, list[str]] = {
    "microsoft edge": ["msedge"],
    "google chrome": ["chrome"],
    "vscode": ["code"],
    "vs code": ["code"],
    "code": ["code"],
    "terminal": ["wt"],
    "powershell": ["powershell"],
    "notepad": ["notepad"],
    "note pad": ["notepad"],
    "file explorer": ["explorer"],
    "task manager": ["taskmgr"],
    "paint": ["mspaint"],
    "command prompt": ["cmd"],
    "visual studio code": ["code"],
    "explorer": ["explorer"],
    "files": ["explorer"],
    "calculator": ["calc"],
    "calc": ["calc"],
    "chrome": ["chrome"],
    "edge": ["msedge"],
    "spotify": ["spotify"],
    "antigravity": ["agy"],
    "agy": ["agy"],
}


def resolve_url(raw: str) -> str:
    cleaned = raw.strip()
    lower = cleaned.lower()
    if lower in URL_SHORTCUTS:
        return URL_SHORTCUTS[lower]
    if lower.startswith(("http://", "https://")):
        return cleaned
    if "." in cleaned and " " not in cleaned:
        return f"https://{cleaned}"
    return f"https://www.google.com/search?q={cleaned.replace(' ', '+')}"


def open_browser_tabs(targets: list[str], *, execute: bool = True) -> dict[str, Any]:
    resolved = [resolve_url(t) for t in targets if t.strip()]
    if not resolved:
        return {"ok": False, "opened": [], "error": "No valid URLs provided."}
    if execute:
        for url in resolved:
            opened = show_hud() if url.rstrip("/") == HUD_URL else webbrowser.open_new_tab(url)
            if not opened:
                return {"ok": False, "error": "The browser did not accept the tab request."}
    return {"ok": True, "opened": resolved}


def launch_app(
    app_name: str,
    args: list[str] | None = None,
    *,
    execute: bool = True,
    stop: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    key = app_name.strip().lower()
    cmd = list(APP_ALIASES.get(key, [app_name.strip()]))
    if args:
        cmd.extend(args)
    if not execute:
        return {"ok": True, "cmd": cmd, "dry_run": True}

    if sys.platform == "win32":
        try:
            return apps.launch(key, cmd[0], cmd[1:], stop)
        except (ValueError, OSError) as exc:
            return {"ok": False, "cmd": cmd, "error": str(exc)}
    exe = shutil.which(cmd[0]) or cmd[0]
    try:
        subprocess.Popen([exe, *cmd[1:]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "cmd": [exe, *cmd[1:]]}
    except Exception as exc:
        return {"ok": False, "cmd": cmd, "error": str(exc)}


def focus_window(title: str) -> dict[str, Any]:
    focused = bring_hud_to_foreground(title)
    return {"ok": focused, "title": title}
