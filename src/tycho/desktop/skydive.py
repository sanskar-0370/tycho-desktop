"""Windowed launcher for the local Skydive app."""

from __future__ import annotations

import subprocess
import sys
import time

import httpx

from tycho.desktop.launcher import (
    HUD_URL,
    SKYDIVE_TITLE,
    bring_hud_to_foreground,
    launch_hud_window,
)


def main() -> None:
    url = HUD_URL + "/skydive"
    with httpx.Client(trust_env=False, timeout=1) as client:
        started = False
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                response = client.get(url)
                if response.is_success and SKYDIVE_TITLE in response.text:
                    break
            except httpx.RequestError:
                if not started:
                    subprocess.Popen([sys.executable, "-m", "tycho.desktop.main", "--background"])
                    started = True
            time.sleep(0.25)
    if not bring_hud_to_foreground(SKYDIVE_TITLE):
        launch_hud_window(url, fullscreen=False)


if __name__ == "__main__":
    main()
