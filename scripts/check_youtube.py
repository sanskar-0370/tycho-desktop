"""Opt-in live playback test. Opens isolated muted browser windows and closes them."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from unittest.mock import Mock, patch

import uvicorn
from playwright.sync_api import sync_playwright

from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.youtube import YouTubePlayer
from tycho.desktop.launcher import find_chromium_browser
from tycho.shared.config import TychoSettings

GOAL = "Play the latest trailer uploaded by Warner Bros. on YouTube"
if "--doomsday" in sys.argv:
    GOAL = "Hey Tycho, could you play the Doomsday trailer on YouTube, please?"


def main() -> None:
    player = YouTubePlayer(muted=True)
    core = Mock()
    with (
        socket.socket() as listener,
        patch("tycho.desktop.control.desktop_agent.YouTubePlayer", return_value=player),
        patch("tycho.desktop.control.youtube.minimize_hud"),
        patch("tycho.desktop.control.desktop_agent.run_powershell") as terminal,
        patch("tycho.desktop.control.desktop_agent.DesktopAgent._query_ollama") as planner,
        patch("tycho.desktop.bridge.Review.request", return_value=False) as review,
    ):
        listener.bind(("127.0.0.1", 0))
        base = "http://127.0.0.1:" + str(listener.getsockname()[1])
        app = build_desktop_app(
            TychoSettings(tycho_hands_free=False),
            core,
            KillSwitch(),
            enable_voice_by_default=False,
            telemetry_interval_s=0,
        )
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 12
            while not server.started:
                assert time.monotonic() < deadline, "Bridge startup timed out."
                time.sleep(0.05)
            with sync_playwright() as driver:
                browser = driver.chromium.launch(
                    executable_path=find_chromium_browser(), chromium_sandbox=True
                )
                page = browser.new_page(viewport={"width": 540, "height": 320})
                page.on("pageerror", lambda error: print("Client error:", error))
                replies = []

                def frame(raw: str) -> None:
                    message = json.loads(raw)
                    if message.get("type") == "reply":
                        replies.append(message)
                        print(message["status"], message["text"], flush=True)

                page.on("websocket", lambda ws: ws.on("framereceived", frame))
                if "--hud" in sys.argv:
                    page.set_viewport_size({"width": 1280, "height": 800})
                    page.goto(base)
                    page.wait_for_selector("#genesis[hidden]", state="attached")
                    page.locator("#prompt").fill(GOAL)
                    page.locator("#prompt").press("Enter")
                else:
                    page.goto(base + "/skydive")
                    page.get_by_text("Ready", exact=True).wait_for(timeout=6000)
                    page.locator("#goal").fill(GOAL)
                    page.locator("#run").click()
                deadline = time.monotonic() + 115
                while not replies or replies[-1]["status"] in {"executing", "queued"}:
                    assert time.monotonic() < deadline, "Playback timed out."
                    page.wait_for_timeout(150)
                assert replies[-1]["status"] == "completed", replies[-1]
                assert replies[-1]["text"].startswith("Playing on YouTube:")
                if "--doomsday" in sys.argv:
                    title = replies[-1]["text"].casefold()
                    assert "doomsday" in title and "trailer" in title

                def confirm() -> None:
                    video = player._page
                    assert video is not None
                    clock = (
                        "document.querySelector('#movie_player video.html5-main-video').currentTime"
                    )
                    before = video.evaluate(clock)
                    video.wait_for_timeout(1500)
                    after = video.evaluate(clock)
                    assert after > before + 0.5
                    print(video.url, f"{before:.2f}s -> {after:.2f}s", flush=True)

                player._worker.submit(confirm).result(timeout=8)
                page.close()
                browser.close()
            review.assert_not_called()
            planner.assert_not_called()
            terminal.assert_not_called()
            core.send_command.assert_not_called()
            print("PASS: no reviews, shell calls, planner calls or Core calls.")
        finally:
            server.should_exit = True
            thread.join(20)


if __name__ == "__main__":
    main()
