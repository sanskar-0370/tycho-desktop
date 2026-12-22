from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from tycho.desktop.audio.stt import (
    VoiceListener,
    is_wake_phrase,
    strip_wake_phrase,
)
from tycho.desktop.shortcuts import Shortcuts

logger = logging.getLogger(__name__)


def match_wake_transcript(transcript: str) -> tuple[bool, str]:
    """Only respond to a wake phrase at the beginning of an utterance."""
    if is_wake_phrase(transcript):
        return True, strip_wake_phrase(transcript)
    return False, ""


class WakeWordDaemon:
    """Manages global Ctrl+Space hotkey and optional background wake-word listening."""

    def __init__(
        self,
        listener: VoiceListener,
        speaking_event: threading.Event,
        on_wake: Callable[[str], None],
        *,
        hotkey: str = "ctrl+space",
        shortcuts: Shortcuts | None = None,
        enable_voice_wake: bool = True,
        abort_active: Callable[[str], bool] | None = None,
        cooldown_s: float = 1.5,
    ) -> None:
        self._listener = listener
        self._speaking_event = speaking_event
        self._on_wake = on_wake
        self.shortcuts = shortcuts
        self._hotkey = hotkey
        self._enable_voice_wake = enable_voice_wake
        self._abort_active = abort_active
        self._cooldown_s = cooldown_s
        self._stop_event = threading.Event()
        self.private = threading.Event()
        self._paused = threading.Event()
        self._capture_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._hotkey_handle: Any | None = None
        self._escape_handle: Any | None = None
        self._last_trigger = 0.0

    @property
    def hotkey_registered(self) -> bool:
        if self.shortcuts:
            return self.shortcuts.registered[0]
        return self._hotkey_handle is not None

    @property
    def is_running(self) -> bool:
        return not self._stop_event.is_set() and (
            self._hotkey_handle is not None
            or (self._thread is not None and self._thread.is_alive())
        )

    def try_pause(self) -> bool:
        with self._capture_lock:
            if self._paused.is_set() or self._stop_event.is_set() or self.private.is_set():
                return False
            self._paused.set()
            return True

    def resume(self) -> None:
        self._paused.clear()

    def _fire(self, inline_command: str = "") -> None:
        now = time.monotonic()
        if self.private.is_set() or now - self._last_trigger < self._cooldown_s:
            return
        if self._speaking_event.is_set() or self._stop_event.is_set() or self._paused.is_set():
            return
        if not inline_command and not self.try_pause():
            return
        self._last_trigger = now
        try:
            self._on_wake(inline_command)
        except Exception as exc:
            if not inline_command:
                self.resume()
            logger.warning("Wake callback failed: %s", exc)

    def _register_hotkey(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import keyboard  # type: ignore[import-untyped]

            if self.shortcuts:
                self.shortcuts.start()
                # The Windows keyboard backend reports a virtual Escape without
                # a hardware scan code as negative VK_ESCAPE (27).
                self._escape_handle = keyboard.on_press_key(("esc", -27), lambda _: self._escape())
                return
            self._hotkey_handle = keyboard.add_hotkey(
                self._hotkey,
                lambda: self._fire(""),
            )
            if self._abort_active:
                self._escape_handle = keyboard.add_hotkey("esc", self._escape)
            logger.info("Registered global wake hotkey: %s", self._hotkey)
        except Exception as exc:
            logger.info("Global hotkey (%s) unavailable: %s", self._hotkey, exc)

    def _escape(self) -> None:
        if self._abort_active and self._abort_active("stop") and not self._stop_event.is_set():
            self._on_wake("stop")

    def _voice_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._paused.is_set() or self._speaking_event.is_set() or self.private.is_set():
                time.sleep(0.25)
                continue
            pcm = self._listener.record_command_until_silence(
                max_seconds=8.0,
                silence_seconds=0.65,
                threshold=0.015,
                cancel=self._paused,
            )
            if not pcm:
                self._stop_event.wait(0.5)
                continue
            if self._stop_event.is_set() or self._speaking_event.is_set() or self.private.is_set():
                continue
            transcript = self._listener.transcribe(pcm)
            if self.private.is_set() or self._paused.is_set() or self._stop_event.is_set():
                continue
            if self._abort_active and self._abort_active(transcript):
                try:
                    self._on_wake(transcript)
                except Exception:
                    logger.exception("Voice stop failed")
                continue
            matched, inline = match_wake_transcript(transcript)
            if matched:
                logger.info("Wake phrase detected (inline=%s)", bool(inline))
                self._fire(inline)

    def start(self) -> None:
        self._stop_event.clear()
        self._paused.clear()
        self._register_hotkey()
        if self._enable_voice_wake:
            self._thread = threading.Thread(
                target=self._voice_loop,
                name="tycho-wake-daemon",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._paused.set()
        if self.shortcuts and sys.platform == "win32":
            self.shortcuts.stop()
            if self._escape_handle is not None:
                import keyboard

                keyboard.unhook(self._escape_handle)
                self._escape_handle = None
        if self._hotkey_handle is not None and sys.platform == "win32":
            try:
                import keyboard

                keyboard.remove_hotkey(self._hotkey_handle)
                if self._escape_handle is not None:
                    keyboard.remove_hotkey(self._escape_handle)
                    self._escape_handle = None
            except Exception:
                pass
            self._hotkey_handle = None
