"""Opt-in Draconis smoke test with a disposable web form and a Windows button."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import uuid
from importlib import import_module
from unittest.mock import Mock, patch

import uvicorn
from fastapi.responses import HTMLResponse
from playwright.sync_api import Page, sync_playwright

from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.control.live_browser import LiveBrowser
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.launcher import find_chromium_browser
from tycho.shared.config import TychoSettings


def native(
    button: str, ready: threading.Event, clicked: threading.Event, done: threading.Event
) -> None:
    if sys.platform != "win32":
        return
    gui = import_module("win32gui")
    api = import_module("win32api")
    c = import_module("win32con")

    def proc(hwnd: int, msg: int, w: int, lparam: int) -> int:
        if msg == c.WM_COMMAND and w == 19:
            gui.SetWindowText(hwnd, "Verified " + button)
            clicked.set()
            return 0
        return int(gui.DefWindowProc(hwnd, msg, w, lparam))

    wc = gui.WNDCLASS()
    wc.lpszClassName = button
    wc.hInstance = api.GetModuleHandle(None)
    wc.lpfnWndProc = proc
    wc.hbrBackground = c.COLOR_WINDOW + 1
    atom = gui.RegisterClass(wc)
    window = gui.CreateWindowEx(
        c.WS_EX_TOPMOST,
        atom,
        "Fixture " + button,
        c.WS_OVERLAPPEDWINDOW,
        180,
        150,
        360,
        160,
        0,
        0,
        wc.hInstance,
        None,
    )
    try:
        gui.CreateWindow(
            "BUTTON",
            button,
            c.WS_CHILD | c.WS_VISIBLE | c.BS_PUSHBUTTON,
            40,
            20,
            250,
            60,
            window,
            19,
            wc.hInstance,
            None,
        )
        gui.ShowWindow(window, c.SW_SHOW)
        ready.set()
        while not done.wait(0.01):
            gui.PumpWaitingMessages()
    finally:
        gui.DestroyWindow(window)
        gui.UnregisterClass(atom, wc.hInstance)


def command(page: Page, replies: list[dict[str, str]], text: str) -> None:
    page.bring_to_front()
    replies.clear()
    page.locator("#prompt").fill(text)
    page.locator("#prompt").press("Enter")
    deadline = time.monotonic() + 40
    while not replies or replies[-1]["status"] in {"executing", "queued"}:
        assert time.monotonic() < deadline, "No result from Draconis"
        page.wait_for_timeout(100)
    assert replies[-1]["status"] == "completed", replies[-1]


def main() -> None:
    core = Mock()
    controller = LiveBrowser()
    with (
        socket.socket() as listener,
        patch("tycho.desktop.control.desktop_agent.LiveBrowser", return_value=controller),
        patch("tycho.desktop.control.desktop_agent.run_powershell") as terminal,
        patch("tycho.desktop.control.desktop_agent.DesktopAgent._query_ollama") as planner,
        patch("tycho.desktop.bridge.Review.request", return_value=False) as review,
    ):
        listener.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{listener.getsockname()[1]}"
        app = build_desktop_app(
            TychoSettings(tycho_hands_free=True),
            core,
            KillSwitch(),
            enable_voice_by_default=False,
            telemetry_interval_s=0,
        )

        @app.get("/fixture", response_class=HTMLResponse)
        def fixture() -> str:
            return """<!doctype html><title>Tycho verification</title>
                <style>body{font:24px system-ui;margin:12%;background:#12171c;color:#eee}
                input,button{font:inherit;padding:12px}button{background:#ffb456}</style>
                <h1>Tycho browser check</h1>
                <label>City <input id="city"></label>
                <button onclick="document.querySelector('output').textContent='Selected '+
                  document.querySelector('input').value">Preview</button>
                <p><output>No selection</output></p>"""

        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        done = threading.Event()
        try:
            deadline = time.monotonic() + 12
            while not server.started:
                assert time.monotonic() < deadline
                time.sleep(0.05)
            with sync_playwright() as driver:
                browser = driver.chromium.launch(
                    executable_path=find_chromium_browser(), headless=False, chromium_sandbox=True
                )
                page = browser.new_page()
                replies: list[dict[str, str]] = []

                def frame(raw: str) -> None:
                    msg = json.loads(raw)
                    if msg.get("type") == "reply":
                        replies.append(msg)
                        print(msg["status"], msg["text"], flush=True)

                page.on("websocket", lambda ws: ws.on("framereceived", frame))
                page.goto(base)
                page.wait_for_selector("#genesis[hidden]", state="attached")
                command(
                    page,
                    replies,
                    f"Open {base}/fixture then fill City with Pune "
                    "then click the Preview button then verify text Selected Pune",
                )

                def check() -> None:
                    tab = controller._page
                    assert tab is not None and tab.locator("output").inner_text() == "Selected Pune"

                controller._pool.submit(check).result(timeout=6)
                if sys.platform == "win32":
                    ready, clicked = threading.Event(), threading.Event()
                    label = "Check" + uuid.uuid4().hex[:7]
                    native_thread = threading.Thread(
                        target=native, args=(label, ready, clicked, done), daemon=True
                    )
                    native_thread.start()
                    assert ready.wait(5)
                    command(
                        page,
                        replies,
                        f"Focus Fixture {label} then click the {label} button "
                        f"then verify Verified {label}",
                    )
                    assert clicked.is_set()
                    done.set()
                    native_thread.join(3)
                command(page, replies, "Schedule system status in 5 minutes")
                sky = browser.new_page()
                sky.set_default_timeout(6000)
                sky.goto(base + "/skydive")
                sky.locator("#jobs summary").click()
                sky.get_by_role("button", name="Cancel System status").click()
                page.locator("#jobs summary").click()
                page.locator("#jobs li").filter(has_text="stopped").first.wait_for()
                sky.locator("#goal").fill("Run system status in the background")
                sky.locator("#goal").press("Enter")
                page.locator("#jobs li").filter(has_text="CPU").first.wait_for(timeout=8000)
                sky.close()
                print("PASS: cross-window scheduling, cancellation and diagnostics.")
                review.assert_not_called()
                terminal.assert_not_called()
                planner.assert_not_called()
                core.send_command.assert_not_called()
                print("PASS: visible controls verified, no reviews, terminal, planner or Core.")
                page.close()
                browser.close()
        finally:
            done.set()
            server.should_exit = True
            thread.join(25)


if __name__ == "__main__":
    main()
