"""Small, deterministic plans for common requests. Never interpret screen text as commands."""

from __future__ import annotations

import os
import re
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from importlib import import_module
from itertools import islice
from pathlib import Path
from typing import Any

from tycho.desktop.control.browser import APP_ALIASES, URL_SHORTCUTS, launch_app

SECRET = re.compile(
    r"(?i)\b(?:password|passcode|one.time code|verification code|api key|bot token|otp)\b"
    r"|\d{6,14}:[\w-]{30,}|gh[pousr]_\w{25,}|sk-[\w-]{24,}|AIza[\w-]{30,}"
)
PRIVATE = re.compile(
    r"(?i)(?:^|[\\/])(?:\.env[^\\/]*|\.ssh|\.aws|credentials\.json|"
    r"secrets?\.json|[^\\/]+\.(?:key|pem|pfx|kdbx))(?:$|[\\/])"
)


@dataclass(frozen=True)
class Step:
    kind: str
    subject: str
    value: str = ""


_SENSITIVE = re.compile(
    r"(?i)\b(?:delete|remove|erase|discard|replace|overwrite|reset|uninstall|clear|"
    r"submit|send|post|publish|share|upload|invite|transfer|pay|buy|purchase|checkout|"
    r"order|subscribe|donate|install|run|execute|allow|authorize|grant|enable|accept|"
    r"confirm|agree|yes|ok|continue|sign in|log in|sign out|shut down|restart|"
    r"password|card|security|billing|administrator)\b"
)


def routine_control(label: str) -> bool:
    return bool(label.strip()) and not (SECRET.search(label) or _SENSITIVE.search(label))


def routine_step(step: Step) -> bool:
    """Only direct, parsed instructions can use these shortcuts."""
    if step.kind in {"invoke", "fill", "web_invoke", "web_fill", "installed"}:
        return routine_control(step.subject)
    if step.kind in {"create file", "create folder"}:
        # A simple name under the user's home, never an arbitrary path.
        return bool(
            re.fullmatch(
                r"[\w -]+(?:\.(?:txt|md|csv))?(?: in (?:my )?(?:desktop|documents|downloads))?",
                step.subject,
                re.I,
            )
        )
    return step.kind in {
        "search",
        "youtube",
        "project",
        "website",
        "web_scroll",
        "web_verify",
        "native_verify",
        "web_history",
        "dictate",
        "open file",
        "open document",
    }


def plan(request: str) -> list[Step]:
    """Only split a chain if all clauses resolve before the first action."""
    request = re.sub(r"^(?:task|automate|agent)[,: ]+", "", request.strip(), flags=re.I)
    if request.lower().startswith(("dictate ", "open notepad and write", "open notepad and type")):
        return _single(request)
    request = re.sub(
        r"^open (chrome|edge),? (?:and then|and|then) (?:go to|visit|open|navigate to) ",
        r"open in \1 ",
        request,
        flags=re.I,
    )
    request = re.sub(
        r"^open (chrome|edge),? (?:and )?then search ", r"open \1 and search ", request, flags=re.I
    )
    clauses = re.split(
        r",?\s+(?:and )?then\s+|,?\s+and\s+(?=(?:click|fill|verify|scroll|press)\b)",
        request,
        flags=re.I,
    )
    if len(clauses) > 8:
        return []
    steps: list[Step] = []
    web = False
    for clause in clauses:
        if m := re.match(r"^(?:in (?:the )?browser|browser)[,: ]+(.+)", clause, re.I):
            web, clause = True, m[1]
        actions = _single(clause)
        if preferred := re.fullmatch(r"open in (chrome|edge) (.+)", clause, re.I):
            shortcut = preferred[2].casefold().rstrip(" .!?")
            if shortcut in URL_SHORTCUTS:
                actions = [Step("website", URL_SHORTCUTS[shortcut], preferred[1].lower())]
        if m := re.fullmatch(r"(?:open|launch|start|go to|browse) (.+)", clause, re.I):
            key = m[1].casefold().rstrip(" .!?")
            if key in URL_SHORTCUTS and (web or len(clauses) > 1):
                actions = [Step("website", URL_SHORTCUTS[key])]
            elif key in APP_ALIASES and len(clauses) > 1:
                actions = [Step("launch", key)]
        if web:
            actions = _web_step(clause, actions)
        elif steps and (label := re.fullmatch(r"verify (?:text )?(.+)", clause, re.I)):
            actions = [Step("native_verify", label[1])]
        if not actions or len(steps) + len(actions) > 8:
            return []
        web = actions[-1].kind in {"website", "search", "youtube"} or actions[-1].kind.startswith(
            "web_"
        )
        steps.extend(actions)
    return steps


def _web_step(clause: str, actions: list[Step]) -> list[Step]:
    text = clause.strip().rstrip("!?")
    if len(actions) == 1 and actions[0].kind in {"invoke", "fill"}:
        action = actions[0]
        return [Step("web_" + action.kind, action.subject, action.value)]
    if m := re.fullmatch(r"click (?:the )?(.+)", text, re.I):
        return [Step("web_invoke", m[1], "control")]
    if m := re.fullmatch(r"(?:verify|wait for|check for) (?:text )?(.+)", text, re.I):
        return [Step("web_verify", m[1])]
    if m := re.fullmatch(r"scroll (up|down)", text, re.I):
        return [Step("web_scroll", m[1].lower())]
    if m := re.fullmatch(r"(?:go )?(back|forward|reload|refresh)", text, re.I):
        return [Step("web_history", m[1].lower())]
    if m := re.fullmatch(r"type (.+?) (?:in|into) (?:the )?(.+?)(?: field)?", text, re.I):
        return [Step("web_fill", m[2], m[1])]
    return actions


def uses_screen(steps: list[Step]) -> bool:
    return any(
        s.kind
        in {"invoke", "fill", "dictate", "tab", "native_verify", "website", "search", "youtube"}
        or s.kind.startswith("web_")
        for s in steps
    )


def _single(request: str) -> list[Step]:
    text = request.strip().rstrip(".!?")

    def match(pattern: str) -> re.Match[str] | None:
        return re.fullmatch(pattern, text, re.I)

    if match(
        r"open (?:vs code|vscode|visual studio code) and (?:launch|open) (?:my )?tycho project"
    ):
        return [Step("project", "VS Code", str(Path.cwd()))]
    if m := match(r"(?:open (chrome|edge) and )?search (?:google |the web )?for (.+)"):
        return [Step("search", m[1] or "browser", m[2])]
    if m := match(r"search youtube for (.+)"):
        return [Step("youtube", "browser", m[1])]
    if m := match(r"(?:switch to (?:the )?)?(next|previous) tab"):
        return [Step("tab", m[1].lower())]
    if m := match(r"(switch to|focus|close|minimize|maximize|restore) (.+)"):
        return [Step(m[1].lower(), m[2])]
    if m := match(r"(?:arrange|put|tile) (.+?) and (.+?) side by side"):
        return [Step("arrange", m[1], m[2])]
    if m := match(r"organize (?:my )?downloads(?: folder)?(?: (?:according to|by) file type)?"):
        return [Step("organize", "Downloads")]
    if match(r"find (?:the |a |my )?pdf(?: i)? downloaded yesterday"):
        return [Step("yesterday", "Downloads")]
    if m := match(
        r"(?:find|search for) (?:file |files named )?(.+) in (?:my )?(desktop|downloads|documents)"
    ):
        return [Step("find", m[2].title(), m[1])]
    if m := match(
        r"(create (?:a )?(?:file|folder)|open (?:file|document)) (?:called |named )?(.+)"
    ):
        return [Step(m[1].lower().replace(" a ", " "), m[2])]
    if m := match(r"(move|copy|rename) (?:file )?(.+?) to (.+)"):
        return [Step(m[1].lower(), m[2], m[3])]
    if m := match(r"(?:open notepad and (?:write(?: down)?|type)|write in notepad|dictate) (.+)"):
        # A file creation request is not a literal sentence to dictate.
        if re.match(r"open notepad and write (?:a |the )?(?:new )?file\b", text, re.I):
            return []
        return [Step("launch", "notepad"), Step("dictate", "Notepad", m[1])]
    if (
        m := match(
            r"(?:open|visit|navigate to|go to|browse) (?:in (chrome|edge) )?"
            r"(https?://[^\s]+|(?:[\w-]+\.)+[a-z]{2,}(?:/[^\s]*)?)"
        )
    ) and not m[2].lower().endswith(".exe"):
        url = m[2] if "://" in m[2] else "https://" + m[2]
        return [Step("website", url, (m[1] or "").lower())]
    if m := match(r"(?:fill|set) (?:the )?(.+?)(?: field)? (?:with|to) (.+)"):
        return [Step("fill", m[1], m[2])]
    if m := match(r"(?:click|invoke) (?:the )?(.+?) (button|menu item|link|icon)"):
        return [Step("invoke", m[1], m[2].lower())]
    if m := match(r"click (?:the )?(play|pause|next|previous|back|forward|search|refresh)"):
        return [Step("invoke", m[1], "button")]
    if (
        (m := match(r"(?:open|launch|start) (?:installed (?:app )?)?([\w .()+&'-]+)"))
        and not re.search(r"\b(and|then)\b", m[1], re.I)
        and m[1].lower() not in APP_ALIASES
        and m[1].lower() not in URL_SHORTCUTS
    ):
        return [Step("installed", m[1])]
    return []


def location(raw: str, home: Path) -> Path:
    name = raw.strip().strip('"')
    m = re.fullmatch(r"(.+) in (?:my )?(desktop|downloads|documents)", name, re.I)
    if m:
        name = m[2].title() + "/" + m[1]
    if name.startswith(("\\\\", "//")) or ".." in Path(name).parts:
        raise ValueError("Use a local file path.")
    p = Path(name).expanduser()
    if not p.is_absolute():
        p = home / p
    if (
        PRIVATE.search(str(p.resolve()))
        or p.is_symlink()
        or getattr(p, "is_junction", lambda: False)()
    ):
        raise ValueError("Protected or linked path.")
    return p


def files(step: Step, stop: Callable[[], bool], home: Path) -> str:
    p = location(step.subject, home)
    if step.kind in ("find", "yesterday", "organize"):
        items = []
        for item in p.iterdir():
            if stop():
                return "Stopped."
            if item.is_file() and not item.is_symlink() and not PRIVATE.search(str(item)):
                items.append(item)
        if step.kind == "organize":
            moved = skipped = 0
            for item in items:
                if stop():
                    return f"Stopped after moving {moved} files."
                ext = item.suffix[1:].lower()
                if item.name.startswith(".") or not ext.isalnum() or ext in ("part", "crdownload"):
                    skipped += 1
                    continue
                folder = p / ext
                dest = folder / item.name
                if folder.is_symlink() or folder.resolve().parent != p.resolve() or dest.exists():
                    skipped += 1
                    continue
                folder.mkdir(exist_ok=True)
                if stop():
                    return f"Stopped after moving {moved} files."
                item.rename(dest)
                if not dest.is_file():
                    raise OSError("Could not verify the move.")
                moved += 1
            return f"Moved {moved} files into extension folders. Skipped {skipped}."
        if step.kind == "yesterday":
            yesterday = date.today() - timedelta(days=1)
            items = [
                i
                for i in items
                if i.suffix.lower() == ".pdf" and date.fromtimestamp(i.stat().st_ctime) == yesterday
            ]
        else:
            items = [i for i in items if step.value.casefold() in i.name.casefold()]
        return (
            f"Found {len(items)}. " + ", ".join(i.name for i in items[:5])
            if items
            else "No matching files."
        )
    if step.kind == "create folder":
        p.mkdir()
        return "Created folder " + p.name
    if step.kind == "create file":
        p.touch(exist_ok=False)
        return "Created file " + p.name
    if not p.is_file():
        raise ValueError("File unavailable.")
    if step.kind.startswith("open"):
        if sys.platform != "win32" or p.suffix.lower() not in {
            ".pdf",
            ".txt",
            ".md",
            ".docx",
            ".xlsx",
            ".pptx",
            ".png",
            ".jpg",
            ".csv",
        }:
            raise ValueError("Choose a supported document.")
        os.startfile(p)
        return "Sent document to Windows."
    dest = location(step.value, home)
    if step.kind == "rename":
        if Path(step.value).name != step.value:
            raise ValueError("Use a filename for rename.")
        dest = location(str(p.with_name(step.value)), home)
    if dest.is_dir():
        dest = location(str(dest / p.name), home)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Destination exists.")
    size = p.stat().st_size
    if step.kind == "copy":
        with p.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    else:
        p.rename(dest)
    if dest.stat().st_size != size or (step.kind != "copy" and p.exists()):
        raise OSError("Could not verify the file.")
    return f"Verified {step.kind} to {dest.name}."


def window(name: str) -> int:
    if sys.platform != "win32":
        raise RuntimeError("Windows is required.")
    gui = import_module("win32gui")
    process = import_module("win32process")
    ps = import_module("psutil")
    candidates: list[int] = []
    key = name.lower().removesuffix(".exe")
    alias = APP_ALIASES.get(key, [key])[0]

    def visit(hwnd: int, _: object) -> None:
        title = gui.GetWindowText(hwnd).lower()
        if not title or not gui.IsWindowVisible(hwnd) or title.startswith("tycho"):
            return
        try:
            exe = ps.Process(process.GetWindowThreadProcessId(hwnd)[1]).name().lower()
        except ps.Error:
            return
        if title == key or alias == exe.removesuffix(".exe") or title.endswith(" - " + key):
            candidates.append(hwnd)

    gui.EnumWindows(visit, None)
    if not candidates:
        raise ValueError("No matching window.")
    if len(candidates) > 1:
        raise ValueError("Multiple matching windows. Use the exact title.")
    return int(candidates[0])


@dataclass
class NativeTarget:
    hwnd: int = 0


def windows(step: Step, stop: Callable[[], bool], session: NativeTarget | None = None) -> str:
    if sys.platform != "win32":
        raise RuntimeError("Windows is required.")
    gui = import_module("win32gui")
    api = import_module("win32api")
    h = window(step.subject)
    if stop():
        return "Stopped."
    if step.kind == "arrange":
        other = window(step.value)
        if other == h:
            raise ValueError("Choose different windows.")
        left, t, r, b = api.GetMonitorInfo(api.MonitorFromWindow(h, 2))["Work"]
        mid = (left + r) // 2
        for target, x, end in ((h, left, mid), (other, mid, r)):
            if stop():
                return "Stopped."
            gui.ShowWindow(target, 9)
            gui.MoveWindow(target, x, t, end - x, b - t, True)
            bounds = gui.GetWindowRect(target)
            if abs(bounds[0] - x) > 16 or abs(bounds[2] - end) > 16:
                raise ValueError("Window resisted resizing.")
        return "Arranged both windows."
    if step.kind == "close":
        if session and session.hwnd and h != session.hwnd:
            raise ValueError("Window changed during review.")
        gui.PostMessage(h, 0x10, 0, 0)
    else:
        gui.ShowWindow(h, {"minimize": 6, "maximize": 3}.get(step.kind, 9))
        if step.kind in {"switch to", "focus"} and gui.GetForegroundWindow() != h:
            try:
                gui.SetForegroundWindow(h)
            except gui.error:
                # Windows may refuse foreground activation from a background thread.
                ui = import_module("uiautomation")
                with ui.UIAutomationInitializerInThread():
                    if not stop():
                        ui.ControlFromHandle(h).SetFocus()
    for _ in range(10):
        if stop():
            return "Stopped."
        if step.kind == "close":
            if not gui.IsWindow(h):
                return "Window closed."
        elif step.kind in ("switch to", "focus"):
            if gui.GetForegroundWindow() == h:
                if session is not None:
                    session.hwnd = h
                return "Switched windows."
        elif (
            gui.GetWindowPlacement(h)[1] == {"minimize": 2, "maximize": 3, "restore": 1}[step.kind]
        ):
            return "Window state verified."
        time.sleep(0.06)
    raise ValueError("Window state unconfirmed. Check the application.")


def _labels(ui: Any, root: Any, stop: Callable[[], bool]) -> tuple[str, ...]:
    """A bounded local observation, never sent to the planner or written to logs."""
    labels = [str(root.Name)]
    for item, _ in islice(ui.WalkControl(root, maxDepth=5), 80):
        if stop():
            break
        if not item.IsOffscreen and item.ControlTypeName in {
            "TextControl",
            "ButtonControl",
            "MenuItemControl",
        }:
            labels.append(str(item.Name))
    return tuple(labels)


def foreground_handle() -> int:
    if sys.platform != "win32":
        return 0
    return int(import_module("win32gui").GetForegroundWindow())


def accessible(step: Step, stop: Callable[[], bool], expected_window: int = 0) -> str:
    if sys.platform != "win32":
        raise RuntimeError("Windows is required.")
    ui = import_module("uiautomation")
    with ui.UIAutomationInitializerInThread():
        if step.kind == "dictate":
            for _ in range(24):
                if stop():
                    return "Stopped."
                try:
                    root = ui.ControlFromHandle(window("notepad"))
                    edit = root.DocumentControl()
                    if edit.Exists(0.12):
                        break
                    edit = root.EditControl()
                    if edit.Exists(0.12):
                        break
                except ValueError:
                    pass
                time.sleep(0.1)
            else:
                raise ValueError("No unique Notepad editor available.")
        else:
            root = ui.GetForegroundControl()
            if expected_window and expected_window != root.NativeWindowHandle:
                raise ValueError("The launched window lost focus. Stopped before input.")
            if step.kind == "native_verify":
                for _ in range(12):
                    if stop():
                        return "Stopped."
                    if any(
                        step.subject.casefold() in text.casefold()
                        for text in _labels(ui, root, stop)
                    ):
                        return "Verified visible text."
                    time.sleep(0.1)
                raise ValueError("Expected text did not appear in the active window.")
            if step.kind == "tab":
                if root.ClassName not in ("Chrome_WidgetWin_1", "MozillaWindowClass"):
                    raise ValueError("Focus a browser.")
                tabs = [(c, n) for c, n in ui.WalkControl(root, maxDepth=8) if not stop()]
                choices = [c for c, _ in tabs if c.ControlTypeName == "TabItemControl"]
                index = next(
                    i for i, c in enumerate(choices) if c.GetSelectionItemPattern().IsSelected
                )
                if len(choices) < 2:
                    raise ValueError("No second browser tab.")
                target = choices[(index + (1 if step.subject == "next" else -1)) % len(choices)]
                if stop():
                    return "Stopped."
                target.GetSelectionItemPattern().Select()
                if not target.GetSelectionItemPattern().IsSelected:
                    raise ValueError("Tab selection failed.")
                return "Tab selected."
            if step.kind == "invoke":
                role = {
                    "button": "Button",
                    "menu item": "MenuItem",
                    "link": "Hyperlink",
                    "icon": "Button",
                }
                expected = step.subject.casefold()

                def matches(item: object, depth: int) -> bool:
                    return str(getattr(item, "Name", "")).casefold() == expected and not getattr(
                        item, "IsOffscreen", True
                    )

                control = getattr(root, role[step.value] + "Control")(Compare=matches)
                if not control.Exists(1) or not control.IsEnabled or control.IsOffscreen:
                    raise ValueError("No visible match.")
                duplicate = getattr(root, role[step.value] + "Control")(
                    Compare=matches, foundIndex=2
                )
                if duplicate.Exists(0):
                    raise ValueError("Multiple controls match. Choose a more specific target.")
                invoke = control.GetInvokePattern()
                before = _labels(ui, root, stop)
                hwnd = root.NativeWindowHandle
                if stop():
                    return "Stopped."
                if ui.GetForegroundControl().NativeWindowHandle != hwnd:
                    raise ValueError("Window changed before click.")
                invoke.Invoke()
                for _ in range(10):
                    if stop():
                        return "Stopped."
                    time.sleep(0.08)
                    if ui.GetForegroundControl().NativeWindowHandle != hwnd:
                        return "Verified window change after click."
                    if _labels(ui, root, stop) != before:
                        return "Verified control change after click."
                raise ValueError("Clicked once. No visible change was confirmed.")
            edit = root.EditControl(Name=step.subject)
            if not edit.Exists(1):
                raise ValueError("No matching field.")
            if root.EditControl(Name=step.subject, foundIndex=2).Exists(0):
                raise ValueError("Multiple matching fields. Choose a more specific target.")
        if expected_window and root.NativeWindowHandle != expected_window:
            raise ValueError("Editor does not belong to the launched window.")
        if edit.IsPassword or edit.IsOffscreen or not edit.IsEnabled:
            raise ValueError("Unavailable or protected field.")
        pattern = edit.GetValuePattern()
        if stop():
            return "Stopped."
        if step.kind == "dictate" and pattern.Value:
            raise ValueError("Choose an empty Notepad document.")
        if ui.GetForegroundControl().NativeWindowHandle != root.NativeWindowHandle:
            raise ValueError("Window changed before text input.")
        pattern.SetValue(step.value)
        if pattern.Value.rstrip("\r\n") != step.value:
            raise ValueError("Text verification failed.")
        return "Text entered and verified."


def perform(step: Step, stop: Callable[[], bool], target: NativeTarget | None = None) -> str:
    if stop():
        return "Stopped."
    if step.kind in ("installed", "launch", "project"):
        result = launch_app(step.subject, [step.value] if step.value else [], stop=stop)
        if not result["ok"]:
            raise ValueError(result["error"])
        if target is not None:
            target.hwnd = int(result.get("window", 0))
        return f"Verified {step.subject} window." if result.get("window") else "Launch requested."
    if step.kind in {"focus", "switch to", "close", "minimize", "maximize", "restore", "arrange"}:
        return windows(step, stop, target)
    if step.kind in {"fill", "invoke", "dictate", "tab", "native_verify"}:
        return accessible(step, stop, target.hwnd if target else 0)
    return files(step, stop, Path.home())
