"""Exercise the HUD against a temporary loopback server with desktop actions disabled."""

from __future__ import annotations

import json
import socket
import threading

import httpx
import uvicorn
from playwright.sync_api import Page, WebSocketRoute, sync_playwright

from tycho.desktop.bridge import CoreBridgeClient, build_desktop_app
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.launcher import find_chromium_browser
from tycho.shared.config import TychoSettings


def exercise(page: Page, url: str) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.set_default_timeout(6000)
    page.add_init_script("""window.stages = [];
        new MutationObserver(() => {
            const el = document.querySelector('#phase');
            if(el?.textContent && window.stages.at(-1)!==el.textContent)
                window.stages.push(el.textContent);
        }).observe(document,{childList:true,subtree:true});
    """)
    page.goto(url)
    page.wait_for_selector("#genesis:not([hidden])")
    page.wait_for_selector("#genesis[hidden]", state="attached")
    stages = page.evaluate("window.stages")
    print("Startup stages", stages)
    assert len(stages) == 6
    page.wait_for_selector('[data-mode="full"][aria-pressed=true]')
    for mode, shortcut in [
        ("stream", "ArrowRight"),
        ("core", "ArrowRight"),
        ("focus", "End"),
        ("full", "Home"),
    ]:
        page.locator("[data-mode][aria-pressed=true]").press(shortcut)
        page.wait_for_selector(f'[data-mode="{mode}"][aria-pressed=true]')
        assert httpx.get(url + "/api/state", trust_env=False).json()["mode"] == mode
    print("All four workspaces acknowledged")
    page.locator("#privacy").click()
    page.wait_for_selector("body[data-state=privacy]")
    assert page.locator("#speak-btn").is_disabled()
    page.locator("#privacy").click()
    page.wait_for_selector("body[data-state=idle]")
    page.locator("#prompt").fill("Open GitHub")
    page.locator("#prompt").press("Enter")
    page.get_by_text("Preview: https://github.com", exact=False).first.wait_for()
    page.locator("#add").click()
    page.locator("#label").fill("Audit key")
    page.locator("#command").fill("Open YouTube")
    page.locator("#key-edit button").click()
    page.get_by_text("Audit key", exact=True).click()
    page.get_by_text("Preview: https://www.youtube.com", exact=False).first.wait_for()
    page.locator("#system .collapse").click()
    page.locator("#open-system").click()
    page.wait_for_timeout(400)
    resize = page.locator("#system .resize")
    width = int(resize.get_attribute("aria-valuenow") or 0)
    resize.press("ArrowRight")
    assert int(resize.get_attribute("aria-valuenow") or 0) > width
    box = page.locator("#system .handle").bounding_box()
    assert box
    page.mouse.move(box["x"] + 65, box["y"] + 15)
    page.mouse.down()
    page.mouse.move(560, 140, steps=6)
    page.mouse.up()
    page.wait_for_selector("#system[data-side=float]")
    page.reload()
    page.wait_for_selector("#system[data-side=float]")
    page.get_by_text("Audit key", exact=True).wait_for()
    box = page.locator("#system .handle").bounding_box()
    assert box
    page.mouse.move(box["x"] + 65, box["y"] + 15)
    page.mouse.down()
    page.mouse.move(10, 125, steps=6)
    page.mouse.up()
    page.wait_for_selector("#system[data-side=left]")
    print("Privacy, local dry runs, quick keys, panel resize, drag, persistence and snapping OK")
    page.locator("#settings-btn").click()
    page.locator("#replay").click()
    page.keyboard.press("Escape")
    assert page.locator("#genesis").is_hidden()
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_selector("body.reduced")
    for width, height in [(1536, 960), (1280, 720), (960, 600), (390, 844), (640, 400)]:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(120)
        for selector in ["#modes", "#prompt", "#abort", "#controls", "#status"]:
            box = page.locator(selector).bounding_box()
            assert box and min(box["x"], box["y"]) >= -1, (width, selector, box)
            assert box["x"] + box["width"] <= width + 1, (width, selector, box)
            assert box["y"] + box["height"] <= height + 1, (height, selector, box)
        print(f"Controls fit {width} x {height}")
    assert not errors, errors


def exercise_states(page: Page, url: str) -> None:
    """Drive the real display with deterministic events in an isolated page."""
    routes: list[WebSocketRoute] = []
    page.route_web_socket("**/ws?live=1", routes.append)
    page.set_default_timeout(3000)
    page.goto(url)
    page.wait_for_selector("body[data-state=dormant]")
    page.locator("#skip").click()
    page.wait_for_timeout(100)
    ws = routes[0]

    def event(state: str, **payload: object) -> None:
        ws.send(json.dumps(payload))
        page.wait_for_selector(f'body[data-state="{state}"]')

    event("idle", type="state", mode="full", voice_enabled=True, wake_enabled=True)
    ws.send(
        json.dumps(
            {
                "type": "telemetry",
                "asus": {
                    "device": "Test desktop",
                    "tycho_mib": 123.4,
                    "disk_percent": 92,
                    "pressure": ["disk"],
                    "rx_kib_s": 10.7,
                    "tx_kib_s": 4.5,
                },
            }
        )
    )
    page.wait_for_function("document.querySelector('#devices').textContent.includes('123.4 MiB')")
    details = page.locator("#devices").text_content() or ""
    assert "10.7" in details and "High usage" in details
    event("wake", type="wake", greeting="Ready.")
    event("listening", type="listening", active=True, follow_up=True)
    assert "No wake word" in page.locator("#hint").inner_text()
    event("processing", type="transcribing")
    event("speaking", type="state", speaking=True)
    event("processing", type="state", speaking=False)
    ws.send(json.dumps({"type": "state", "task": {"agent": "agent", "goal": "Open GitHub"}}))
    event("executing", type="reply", text="On it.", status="executing")
    ws.send(json.dumps({"type": "state", "task": None}))
    event("completed", type="reply", text="Opened GitHub.", status="completed")
    event("error", type="error", text="Unavailable")
    event("privacy", type="state", privacy=True)
    ws.close()
    page.wait_for_selector("body[data-state=offline]")
    print("All 11 intelligence states displayed")


def main() -> None:
    executable = find_chromium_browser()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        settings = TychoSettings(tycho_core_url=url)
        app = build_desktop_app(
            settings,
            CoreBridgeClient(settings),
            KillSwitch(),
            execute_reflexes=False,
            enable_voice_by_default=False,
            telemetry_interval_s=0,
        )
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=executable, headless=True)
                page = browser.new_page(viewport={"width": 1536, "height": 960})
                try:
                    exercise(page, url)
                    exercise_states(browser.new_page(), url)
                finally:
                    browser.close()
        finally:
            server.should_exit = True
            worker.join(5)


if __name__ == "__main__":
    main()
