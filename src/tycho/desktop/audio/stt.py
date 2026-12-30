from __future__ import annotations

import gc
import logging
import math
import re
import threading
from collections import deque
from collections.abc import Sequence
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

WAKE_PATTERN = re.compile(
    r"^\s*(?:hey|ok|okay)[,\s]+(?:tycho|taiko|taco|tyco|tiko|teeko|ty[ -]co)\b[\s,.:!?-]*",
    re.IGNORECASE,
)


def is_wake_phrase(text: str) -> bool:
    return bool(WAKE_PATTERN.search(text))


def strip_wake_phrase(text: str) -> str:
    return WAKE_PATTERN.sub("", text).strip()


def preprocess_audio(
    audio: Sequence[float] | np.ndarray[Any, Any],
    coeff: float = 0.97,
) -> list[float]:
    """Apply pre-emphasis filtering and peak normalization."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.size == 0:
        return []
    if arr.size > 1:
        emphasized = np.empty_like(arr)
        emphasized[0] = arr[0]
        emphasized[1:] = arr[1:] - coeff * arr[:-1]
    else:
        emphasized = arr.copy()
    peak = float(np.max(np.abs(emphasized)))
    if peak > 0.0:
        emphasized = emphasized / peak
    return [float(x) for x in emphasized]


class VoiceListener:
    """Keep Whisper warm for wake detection or unload it between manual sessions."""

    def __init__(
        self,
        *,
        speaking_event: threading.Event | None = None,
        model_size: str = "small.en",
        sample_rate: int = 16000,
        idle_unload_s: float = 120.0,
    ) -> None:
        self._speaking_event = speaking_event or threading.Event()
        self.level = 0.0
        self.interrupt = threading.Event()
        self.muted = threading.Event()
        self.microphone_ready = threading.Event()
        self._model_size = model_size
        self._sample_rate = sample_rate
        self._idle_unload_s = idle_unload_s
        self._lock = threading.Lock()
        self._model: Any | None = None
        self._unload_timer: threading.Timer | None = None

    @property
    def is_model_loaded(self) -> bool:
        return self._model is not None

    def warm_up(self) -> None:
        try:
            self._get_or_load_model()
            logger.info("Local speech recognition ready.")
        except Exception as exc:
            logger.warning("Speech warm-up failed, will retry on speech: %s", exc)

    def _cancel_timer_locked(self) -> None:
        if self._unload_timer is not None:
            self._unload_timer.cancel()
            self._unload_timer = None

    def _schedule_unload_locked(self) -> None:
        self._cancel_timer_locked()
        if self._idle_unload_s > 0:
            timer = threading.Timer(self._idle_unload_s, self.unload)
            timer.daemon = True
            timer.start()
            self._unload_timer = timer

    def _get_or_load_model(self) -> Any:
        with self._lock:
            self._cancel_timer_locked()
            if self._model is None:
                from faster_whisper import WhisperModel  # type: ignore[import-untyped]

                logger.info("Lazy-loading faster-whisper (%s, int8/cpu)...", self._model_size)
                try:
                    self._model = WhisperModel(
                        self._model_size, device="cpu", compute_type="int8", local_files_only=True
                    )
                except OSError:
                    self._model = WhisperModel(self._model_size, device="cpu", compute_type="int8")
            return self._model

    def unload(self) -> None:
        with self._lock:
            self._cancel_timer_locked()
            if self._model is not None:
                self._model = None
                gc.collect()
                logger.info("Unloaded idle faster-whisper model to reclaim RAM.")

    def record_command_until_silence(
        self,
        max_seconds: float = 9.5,
        silence_seconds: float = 0.55,
        threshold: float = 0.015,
        cancel: threading.Event | None = None,
        start_timeout: float | None = None,
    ) -> bytes:
        if self.muted.is_set():
            return b""
        try:
            import sounddevice as sd  # type: ignore[import-untyped]
        except ImportError:
            logger.warning("sounddevice not installed; skipping microphone capture.")
            return b""

        # Consume 50 ms at a time. Keep only a short lead-in while waiting,
        # then append PCM directly instead of keeping an array per block.
        block_frames = max(1, self._sample_rate // 20)
        block_s = block_frames / self._sample_rate
        max_blocks = max(1, math.ceil(max_seconds / block_s))
        silence_blocks_limit = max(1, math.ceil(silence_seconds / block_s))
        pre_roll: deque[bytes] = deque(maxlen=min(6, max_blocks - 1))
        audio = bytearray()
        recorded = 0
        heard_speech = False
        silent_blocks = 0
        waiting_blocks = 0

        try:
            with sd.InputStream(
                samplerate=self._sample_rate,
                channels=1,
                dtype="float32",
                blocksize=block_frames,
            ) as stream:
                self.microphone_ready.set()
                # A wake phrase can begin at any point, even just before an idle timeout.
                # Keep the stream open between phrases with only 300 ms of pre-roll.
                while recorded < max_blocks:
                    if (
                        self.interrupt.is_set()
                        or self.muted.is_set()
                        or (cancel is not None and cancel.is_set())
                    ):
                        return b""
                    if self._speaking_event.is_set():
                        return b""
                    data, _overflowed = stream.read(block_frames)
                    mono = data[:, 0]
                    rms = math.sqrt(float(np.dot(mono, mono)) / len(mono)) if mono.size else 0.0
                    self.level = rms
                    if not heard_speech:
                        if rms < threshold:
                            waiting_blocks += 1
                            if start_timeout is not None:
                                if waiting_blocks * block_s >= start_timeout:
                                    return b""
                            elif cancel is None and waiting_blocks >= max_blocks:
                                return b""
                            pre_roll.append(mono.tobytes())
                            continue
                        heard_speech = True
                        recorded = len(pre_roll)
                        for block in pre_roll:
                            audio.extend(block)
                        pre_roll.clear()
                    audio.extend(mono.tobytes())
                    recorded += 1
                    silent_blocks = silent_blocks + 1 if rms < threshold else 0
                    if silent_blocks >= silence_blocks_limit:
                        break
        except Exception as exc:
            self.microphone_ready.clear()
            logger.warning("Microphone capture failed: %s", exc)
            return b""

        finally:
            self.level = 0
            self.microphone_ready.clear()
        if self.muted.is_set() or self.interrupt.is_set() or (cancel and cancel.is_set()):
            return b""
        return bytes(audio)

    def transcribe(self, pcm_bytes: bytes) -> str:
        if not pcm_bytes:
            return ""
        audio = np.frombuffer(pcm_bytes, dtype=np.float32).copy()
        peak = float(np.max(np.abs(audio))) if audio.size else 0.0
        if peak > 0.0:
            audio /= peak
        if audio.size == 0:
            return ""

        try:
            model = self._get_or_load_model()
            segments, _info = model.transcribe(
                audio,
                language="en",
                beam_size=1,
                vad_filter=True,
                condition_on_previous_text=False,
                no_speech_threshold=0.65,
                initial_prompt=(
                    "Hey Tycho, Ok Tycho, open, launch, notepad, "
                    "GitHub, YouTube, VS Code, terminal."
                ),
            )
            text = " ".join(str(seg.text).strip() for seg in segments).strip()
        except Exception as exc:
            logger.warning("Whisper transcription failed: %s", exc)
            return ""
        finally:
            with self._lock:
                self._schedule_unload_locked()
        return text
