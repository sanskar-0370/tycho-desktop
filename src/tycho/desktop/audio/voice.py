from __future__ import annotations

import logging
import threading
import time
from importlib import import_module
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

MODEL = "kokoro-v1.0.int8.onnx"
VOICES = "voices-v1.0.bin"
Audio = tuple[np.ndarray[Any, np.dtype[np.float32]], int]


class NeuralVoice:
    """Local British English voice. Synthesis runs on a CPU worker, never on the HUD loop."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._lock = threading.Lock()
        self._engine: Any = None
        self._style: Any = None
        self._disabled = False
        self._last_used = 0.0
        self._phrases: dict[str, Audio] = {}

    @classmethod
    def installed(cls) -> NeuralVoice | None:
        folder = Path("data/voice")
        if (folder / MODEL).is_file() and (folder / VOICES).is_file():
            return cls(folder)
        return None

    def _load(self) -> None:
        runtime = import_module("onnxruntime")
        kokoro = import_module("kokoro_onnx")
        options = runtime.SessionOptions()
        options.intra_op_num_threads = 4
        # Keep temporary allocations for long phrases out of the idle working set.
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        session = runtime.InferenceSession(
            str(self.folder / MODEL), options, providers=["CPUExecutionProvider"]
        )
        engine = kokoro.Kokoro.from_session(session, str(self.folder / VOICES))
        self._style = (
            0.64 * engine.get_voice_style("bm_lewis") + 0.36 * engine.get_voice_style("bm_daniel")
        )
        self._engine = engine

    def warm_up(self, *phrases: str) -> None:
        # Only fixed system prompts are kept in memory. Never cache user content.
        for text in phrases:
            result = self.render(text)
            if result is None:
                return
            with self._lock:
                self._phrases[text] = result
        logger.info("Local British neural voice ready.")

    def render(self, text: str) -> Audio | None:
        with self._lock:
            if self._disabled:
                return None
            if text in self._phrases:
                return self._phrases[text]
            if self._engine is None:
                try:
                    self._load()
                except Exception as exc:
                    self._disabled = True
                    logger.warning("Neural voice unavailable, using fallback: %s", exc)
                    return None
            try:
                pcm, rate = self._engine.create(text, voice=self._style, lang="en-gb", speed=1.02)
                if len(pcm) and np.isfinite(pcm).all():
                    return np.clip(pcm, -1.0, 1.0).astype(np.float32, copy=False), int(rate)
            except Exception as exc:
                logger.warning("Could not synthesize speech: %s", exc)
            finally:
                self._last_used = time.monotonic()
            return None

    def release_idle(self, seconds: float = 120.0) -> None:
        """Retain the fixed greetings, release the larger session between conversations."""
        with self._lock:
            if self._engine is not None and time.monotonic() - self._last_used >= seconds:
                self._engine = None
                self._style = None
