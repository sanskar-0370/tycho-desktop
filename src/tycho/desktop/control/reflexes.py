from __future__ import annotations

import ctypes
import threading
import webbrowser
from dataclasses import dataclass

from tycho.desktop.control.spotify import PlaybackError, play_spotify, playback_query

_ABORT_WORDS = frozenset({"stop", "abort", "cancel", "kill switch"})

_MEDIA_VK: dict[str, tuple[int, str]] = {
    "play music": (0xB3, "Toggled media play/pause."),
    "pause music": (0xB3, "Toggled media play/pause."),
    "next track": (0xB0, "Skipped to next track."),
    "previous track": (0xB1, "Switched to previous track."),
    "volume up": (0xAF, "Increased system volume."),
    "volume down": (0xAE, "Decreased system volume."),
    "mute": (0xAD, "Toggled mute."),
}

_SETTINGS_URIS: dict[str, tuple[str, str]] = {
    "wifi settings": ("ms-settings:network-wifi", "Opened Wi-Fi settings."),
    "bluetooth settings": ("ms-settings:bluetooth", "Opened Bluetooth settings."),
    "display settings": ("ms-settings:display", "Opened Display settings."),
    "sound settings": ("ms-settings:sound", "Opened Sound settings."),
    "windows settings": ("ms-settings:", "Opened Windows Settings."),
}


class KillSwitch:
    def __init__(self) -> None:
        self._event = threading.Event()

    def trigger(self) -> None:
        self._event.set()

    def reset(self) -> None:
        self._event.clear()

    def is_triggered(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True, slots=True)
class ReflexResult:
    handled: bool
    response: str = ""
    aborted: bool = False


def _send_vk(vk_code: int) -> None:
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return
    windll.user32.keybd_event(vk_code, 0, 0, 0)
    windll.user32.keybd_event(vk_code, 0, 2, 0)


def handle_reflex(
    text: str,
    kill_switch: KillSwitch,
    *,
    execute: bool = True,
) -> ReflexResult:
    cleaned = text.strip().lower()
    if not cleaned:
        return ReflexResult(handled=False)

    if cleaned in _ABORT_WORDS:
        kill_switch.trigger()
        return ReflexResult(
            handled=True,
            response="Emergency kill-switch engaged. Desktop automation aborted.",
            aborted=True,
        )

    for phrase, (vk_code, reply) in _MEDIA_VK.items():
        if phrase in cleaned:
            if execute:
                _send_vk(vk_code)
            return ReflexResult(handled=True, response=reply)

    if query := playback_query(cleaned):
        try:
            message = play_spotify(query, execute=execute, cancelled=kill_switch.is_triggered)
        except PlaybackError as exc:
            message = str(exc)
        return ReflexResult(handled=True, response=message)

    for phrase, (uri, reply) in _SETTINGS_URIS.items():
        if phrase in cleaned:
            if execute:
                webbrowser.open(uri)
            return ReflexResult(handled=True, response=reply)

    return ReflexResult(handled=False)
