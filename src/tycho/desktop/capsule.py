"""Native command palette. Tk owns its widgets, asyncio owns commands and approvals."""

from __future__ import annotations

import json
import logging
import math
import queue
import sys
import threading
import time
from collections.abc import Callable
from importlib import import_module
from typing import Any

Event = dict[str, Any]
GOLD = "#ffb750"
INK = "#12151a"
MASK = "#010203"
LABELS = {
    "idle": "Type a command",
    "activating": "Activating",
    "listening": "Listening",
    "transcribing": "Transcribing",
    "understanding": "Understanding",
    "planning": "Planning",
    "executing": "Executing",
    "review": "Confirm action",
    "completed": "Completed",
    "error": "Needs attention",
    "stopped": "Cancelled",
}


def placement(
    work: tuple[int, int, int, int], scale: float, expanded: bool
) -> tuple[int, int, int]:
    left, top, right, _ = work
    width = min(right - left - 16, int((540 if expanded else 428) * scale))
    return left + (right - left - width) // 2, top + int(22 * scale), width


class Capsule:
    def __init__(self, dispatch: Callable[[str, str], None]) -> None:
        self.dispatch = dispatch
        self.events: queue.SimpleQueue[Event] = queue.SimpleQueue()
        self.visible = False
        self.level = 0.0
        self.runnable = False
        self.thread: threading.Thread | None = None

    def show(self) -> bool:
        if sys.platform != "win32":
            return False
        foreground = import_module("win32gui").GetForegroundWindow()
        if not self.thread or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._run, daemon=True, name="tycho-capsule")
            self.thread.start()
        self.visible = True
        self.events.put({"type": "open", "foreground": foreground})
        return True

    def post(self, data: Event) -> None:
        if self.visible and data.get("type") != "telemetry":
            self.events.put(data)

    def close(self) -> None:
        if self.thread:
            self.events.put({"type": "exit"})
            self.thread.join(1)

    def _run(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            import tkinter as tk

            user = ctypes.windll.user32
            user.SetThreadDpiAwarenessContext(-4)
            api = import_module("win32api")
            gui = import_module("win32gui")
            root = tk.Tk()
            root.withdraw()
            root.title("Tycho Command")
            root.overrideredirect(True)
            root.attributes("-topmost", True, "-transparentcolor", MASK, "-alpha", 0.97)
            canvas = tk.Canvas(root, bg=MASK, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            entry = tk.Entry(
                root,
                bg=INK,
                fg="#f7f8fa",
                insertbackground=GOLD,
                relief="flat",
                selectbackground="#805018",
            )
            hint = tk.Label(
                root,
                bg=INK,
                fg="#b3bdc6",
                text="Speak or type a command",
                cursor="xterm",
                anchor="w",
                padx=0,
            )
            hint.bind("<Button-1>", lambda _: edit())
            entry.bind("<Return>", lambda _: submit())
            root.bind("<Escape>", lambda _: self.dispatch("cancel", ""))
            entry.bind("<FocusIn>", lambda _: self.dispatch("typing", ""))
            root.update_idletasks()
            hwnd = gui.GetParent(root.winfo_id()) or root.winfo_id()
            normal = gui.GetWindowLong(hwnd, -20)

            def passive() -> None:
                gui.SetWindowLong(hwnd, -20, normal | 0x08000000 | 0x80)

            def edit() -> None:
                gui.SetWindowLong(hwnd, -20, normal | 0x80)
                entry.focus_force()

            entry.bind("<Button-1>", lambda _: edit())
            passive()
            user.SetWindowDisplayAffinity(hwnd, 0x11)
            state = "idle"
            detail = ""
            decision = ""
            target = 0
            width = height = 0
            scale = 1.0
            work = (0, 0, 1000, 800)
            bars = [0.0] * 13
            closing = False
            last_frame: tuple[object, ...] = ()
            self.runnable = True

            def restore() -> None:
                if gui.GetForegroundWindow() == hwnd and gui.IsWindow(target):
                    user.SetForegroundWindow(target)
                root.focus_set()
                passive()

            def submit() -> None:
                nonlocal state
                value = entry.get().strip()
                if value and not decision:
                    entry.delete(0, "end")
                    restore()
                    state = "understanding"
                    self.dispatch("text", value)

            def action(event: tk.Event[Any]) -> None:
                nonlocal decision
                x = (width - event.x) / scale
                if x < 43:
                    self.dispatch("close", "")
                elif decision and x < 187:
                    if x < 115 and len(detail) > 100:
                        from tkinter import messagebox

                        if len(detail) > 900:
                            self.dispatch("desktop", "")
                            return
                        if not messagebox.askyesno(
                            "Tycho · Confirm once", detail, parent=root, default="no"
                        ):
                            x = 130
                    restore()
                    self.dispatch("yes" if x < 115 else "no", decision)
                    decision = ""
                elif decision:
                    return
                elif x < 82:
                    submit()
                else:
                    edit()

            canvas.bind("<Button-1>", action)

            def tick() -> None:
                nonlocal \
                    last_frame, \
                    width, \
                    height, \
                    work, \
                    scale, \
                    state, \
                    detail, \
                    decision, \
                    target, \
                    closing
                now = time.monotonic()
                while not self.events.empty():
                    event = self.events.get()
                    kind = event["type"]
                    if kind == "exit":
                        root.destroy()
                        return
                    if kind == "open":
                        target = event["foreground"]
                        monitor = api.MonitorFromWindow(target, 2)
                        work = api.GetMonitorInfo(monitor)["Work"]
                        scale = max(1, user.GetDpiForWindow(target) / 96)
                        width, height = int(270 * scale), int(42 * scale)
                        state, detail, decision = "activating", "", ""
                        entry.delete(0, "end")
                        closing = False
                        last_frame = ()
                    elif kind == "review":
                        request = event["pending"]
                        decision = request["id"] if request else ""
                        state = "review" if request else "executing"
                        detail = (
                            request["tool"] + " " + json.dumps(request["args"], ensure_ascii=False)
                            if request
                            else ""
                        )
                    elif kind == "listening" and event["active"]:
                        state = "listening"
                        if not event.get("follow_up"):
                            detail = ""
                    elif kind in ("transcribing", "planning", "understanding"):
                        state = kind
                    elif kind == "reply" and not decision:
                        state = event["status"]
                        detail = event.get("text", "")
                        if state == "stopped":
                            entry.delete(0, "end")
                            restore()
                    elif kind == "idle":
                        state, detail = "idle", ""
                    elif kind == "ready" and state in ("listening", "transcribing"):
                        state = "idle"
                    elif kind in ("clear", "hide"):
                        entry.delete(0, "end")
                        state, detail, decision = "idle", "", ""
                        restore()
                        if kind == "hide":
                            closing = True
                if not self.visible:
                    root.after(100, tick)
                    return
                x, y, w = placement(work, scale, bool(detail))
                h = int(scale * (122 if decision else 94 if detail else 64))
                if closing:
                    h = 0
                height += int((h - height) * 0.36) if abs(h - height) > 3 else h - height
                width += int((w - width) * 0.36) if abs(w - width) > 3 else w - width
                if height < 6:
                    root.withdraw()
                    self.visible = False
                    root.after(90, tick)
                    return
                x += (w - width) // 2
                if not root.winfo_viewable():
                    root.geometry(f"{width}x{height}+{x}+{y}")
                    root.attributes("-disabled", True)
                    root.deiconify()
                    root.update_idletasks()
                    root.after(35, lambda: root.attributes("-disabled", False))
                    passive()
                    root.after(80, restore)
                if gui.GetWindowRect(hwnd) != (x, y, x + width, y + height):
                    gui.SetWindowPos(hwnd, -1, x, y, width, height, 0x10)
                # A persistent, idle capsule needs no continuous canvas animation.
                frame = (
                    state,
                    detail,
                    decision,
                    width,
                    height,
                    scale,
                    root.focus_get(),
                    bool(entry.get()),
                )
                if frame == last_frame and state not in ("listening", "executing", "planning"):
                    root.after(80, tick)
                    return
                last_frame = frame
                canvas.delete("all")
                accent = {"error": "#ff8681", "completed": "#69e6b9", "listening": "#76d7ff"}.get(
                    state, GOLD
                )
                r = min(height / 2, scale * 30)
                canvas.create_polygon(
                    r,
                    1,
                    width - r,
                    1,
                    width - 1,
                    1,
                    width - 1,
                    r,
                    width - 1,
                    height - r,
                    width - 1,
                    height - 1,
                    width - r,
                    height - 1,
                    r,
                    height - 1,
                    1,
                    height - 1,
                    1,
                    height - r,
                    1,
                    r,
                    1,
                    1,
                    smooth=True,
                    splinesteps=20,
                    fill=INK,
                    outline="#574738",
                    width=scale,
                )

                def label(xx: float, yy: float, t: str, c: str, size: int = 11) -> None:
                    canvas.create_text(
                        xx,
                        yy * scale,
                        text=t,
                        fill=c,
                        anchor="w",
                        font=("Segoe UI Semibold", -int(scale * size)),
                    )

                cx = cy = 32 * scale
                for i in range(40):
                    a = i * math.pi / 20
                    length = scale * (17 + 1.4 * math.sin(3 * now + i * 0.32))
                    canvas.create_line(
                        cx + math.cos(a) * 12 * scale,
                        cy + math.sin(a) * 12 * scale,
                        cx + math.cos(a) * length,
                        cy + math.sin(a) * length,
                        fill=accent,
                        width=scale,
                    )
                canvas.create_polygon(
                    cx - 10 * scale,
                    cy,
                    cx,
                    cy - 7 * scale,
                    cx + 10 * scale,
                    cy,
                    cx,
                    cy + 7 * scale,
                    fill=accent,
                )
                canvas.create_polygon(
                    cx - 2 * scale,
                    cy,
                    cx,
                    cy - 7 * scale,
                    cx + 2 * scale,
                    cy,
                    cx,
                    cy + 7 * scale,
                    fill=INK,
                )
                label(63 * scale, 18, "TYCHO   /   " + LABELS.get(state, state).upper(), accent)
                label(width - 32 * scale, 31, "×", "#fdf4e2", 22)
                entry.configure(font=("Segoe UI", -int(scale * 15)))
                if decision:
                    hint.place_forget()
                    entry.place_forget()
                    label(width - 177 * scale, 31, "Deny", "#ff9380", 14)
                    label(
                        width - 107 * scale,
                        31,
                        "Review" if len(detail) > 100 else "Allow",
                        GOLD,
                        14,
                    )
                    if len(detail) > 100:
                        label(63 * scale, 41, "Review full details before allowing", "#ffffff", 13)
                else:
                    label(width - 70 * scale, 32, "↵", GOLD, 20)
                    entry.place(
                        x=int(62 * scale),
                        y=int(29 * scale),
                        width=max(5, width - int(191 * scale)),
                        height=int(23 * scale),
                    )
                    if root.focus_get() != entry and not entry.get():
                        hint.configure(font=("Segoe UI", -int(14 * scale)))
                        hint.place(
                            x=int(62 * scale),
                            y=int(29 * scale),
                            width=max(5, width - int(196 * scale)),
                            height=int(23 * scale),
                        )
                        hint.lift()
                    else:
                        hint.place_forget()
                    bars.append(min(1, self.level * 13) if state == "listening" else 0)
                    bars.pop(0)
                    for n, v in enumerate(bars):
                        p = width - (128 - n * 3) * scale
                        b = (1 + v * 12) * scale
                        canvas.create_line(p, cy - b, p, cy + b, fill=accent, width=1.8 * scale)
                if detail:
                    canvas.create_text(
                        32 * scale,
                        59 * scale,
                        width=width - 64 * scale,
                        anchor="nw",
                        text=detail[:120] + ("…" if len(detail) > 100 else ""),
                        font=("Segoe UI", -int(scale * 12)),
                        fill="#d5dce4",
                    )
                root.after(22 if height != h else 80, tick)

            root.after(0, tick)
            root.mainloop()
            # Break the timer closure cycle on the thread that owns Tcl.
            tick = root.quit
            import gc

            gc.collect()
        except Exception:
            logging.getLogger(__name__).exception("Command window unavailable")
        finally:
            self.runnable = self.visible = False
