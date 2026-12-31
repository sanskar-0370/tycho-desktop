from __future__ import annotations

import errno
import logging
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import psutil  # type: ignore[import-untyped]

# Redirect stdout/stderr when launched windowless via pythonw.exe
if sys.stdout is None or sys.stderr is None:
    _log_file = Path("tycho.log").open("a", encoding="utf-8", buffering=1)  # noqa: SIM115
    if sys.stdout is None:
        sys.stdout = _log_file
    if sys.stderr is None:
        sys.stderr = _log_file

import uvicorn

from tycho.desktop.bridge import CoreBridgeClient, build_desktop_app
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.launcher import show_hud
from tycho.desktop.standby import desktop_session, signal
from tycho.shared.config import TychoSettings

logger = logging.getLogger(__name__)


def _open_when_ready(server: uvicorn.Server, fullscreen: bool) -> None:
    while not server.started:
        if server.should_exit:
            return
        time.sleep(0.05)
    show_hud(fullscreen=fullscreen)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = TychoSettings()
    # A shared config can point at the desktop's own network adapter.
    endpoint = urlsplit(settings.ollama_base_url.rstrip("/"))
    if (
        endpoint.scheme == "http"
        and endpoint.port == 11434
        and not endpoint.path
        and endpoint.hostname in {
            addr.address for addresses in psutil.net_if_addrs().values() for addr in addresses
        }
    ):
        settings.ollama_base_url = "http://127.0.0.1:11434"
    kill_switch = KillSwitch()
    bridge = CoreBridgeClient(settings)
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    capsule = "--capsule" in sys.argv
    hidden = "--no-browser" in sys.argv or "--background" in sys.argv or capsule
    fullscreen = "--windowed" not in sys.argv
    mode = "capsule" if capsule else "background" if hidden else "desktop"
    if signal("windowed" if not fullscreen else mode):
        return
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", 8766))
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            if not hidden:
                show_hud(fullscreen=fullscreen)
            return

        def shutdown() -> None:
            server.should_exit = True

        app = build_desktop_app(
            settings,
            bridge,
            kill_switch,
            enable_wake_daemon=True,
            open_capsule=capsule,
            follow_up_seconds=5.0,
            popup_on_wake="--no-browser" not in sys.argv,
            shutdown=shutdown,
            job_path=Path("data/desktop-jobs.sqlite"),
        )
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        if not hidden:
            threading.Thread(
                target=_open_when_ready,
                args=(server, fullscreen),
                name="tycho-hud-launcher",
                daemon=True,
            ).start()
        logger.info("Starting Tycho Desktop Node on 127.0.0.1:8766")
        with desktop_session():
            server.run(sockets=[listener])


if __name__ == "__main__":
    main()
