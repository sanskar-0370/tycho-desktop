from __future__ import annotations

import asyncio
import io
import logging
import re
import sys
import textwrap
import threading
import wave
from collections.abc import Callable
from typing import Any

import numpy as np

from tycho.desktop.audio.voice import Audio, NeuralVoice

logger = logging.getLogger(__name__)


def wake_chime() -> Audio:
    """A single rising glass chord, with a soft attack and a short, quiet tail."""
    rate = 24000
    t = np.arange(int(rate * 0.40)) / rate
    mix = np.zeros_like(t)
    for hz, delay, level in ((329.63, 0, 0.09), (493.88, 0.035, 0.11), (739.99, 0.082, 0.08)):
        age = np.maximum(0.0, t - delay)
        phase = 2 * np.pi * hz * age
        envelope = (1 - np.exp(-age * 130)) * np.exp(-age * 12)
        mix += level * envelope * (np.sin(phase) + 0.16 * np.sin(phase * 2.01))
    mix *= np.minimum(1.0, (t[-1] - t) / 0.055)
    return mix.astype(np.float32), rate


def play_wake_chime() -> None:
    try:
        VoiceSynthesizer._play_pcm(*wake_chime())
    except Exception as exc:
        logger.warning("Chime unavailable, continuing with voice input: %s", exc)


def windows_speech(text: str) -> bytes:
    """Synthesize plain text into an in-memory WAV, without playing via SAPI."""
    if sys.platform != "win32":
        raise RuntimeError("Windows speech is unavailable")
    from importlib import import_module

    com = import_module("pythoncom")
    dispatch = import_module("win32com.client").Dispatch
    com.CoInitialize()
    try:
        stream = dispatch("SAPI.SpMemoryStream")
        stream.Format.Type = 18  # SAFT16kHz16BitMono
        voice = dispatch("SAPI.SpVoice")
        male = voice.GetVoices("Gender=Male;Language=409")
        if male.Count:
            voice.Voice = male.Item(0)
        voice.AllowAudioOutputFormatChangesOnNextSet = False
        voice.AudioOutputStream = stream
        voice.Rate = 0
        voice.Speak(text, 16)  # SVSFIsNotXML
        data = io.BytesIO()
        with wave.open(data, "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            output.writeframes(bytes(stream.GetData()))
        return data.getvalue()
    finally:
        com.CoUninitialize()


class VoiceSynthesizer:
    """Local neural speech with Windows and Edge fallbacks, played entirely in memory."""

    def __init__(
        self,
        voice: str = "en-GB-ThomasNeural",
        speaking_event: threading.Event | None = None,
        neural: NeuralVoice | None = None,
    ) -> None:
        self.voice = voice
        self.neural = neural
        self.is_speaking = speaking_event or threading.Event()
        self.on_playback: Callable[[bool], None] | None = None
        self._interrupted = threading.Event()

    def interrupt(self) -> None:
        self._interrupted.set()
        if self.is_speaking.is_set():
            try:
                import sounddevice as sd  # type: ignore[import-untyped]

                sd.stop()
            except Exception as exc:
                logger.warning("Could not interrupt playback: %s", exc)

    async def synthesize_mp3(self, text: str, *, serious: bool = False) -> bytes:
        import edge_tts

        rate = "+4%" if serious else "+0%"
        pitch = "-8Hz" if serious else "-4Hz"
        communicate = edge_tts.Communicate(text, voice=self.voice, rate=rate, pitch=pitch)

        buf = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                data = chunk.get("data")
                if isinstance(data, bytes):
                    buf.write(data)
        return buf.getvalue()

    def decode_mp3_to_pcm(self, mp3_bytes: bytes, target_rate: int = 24000) -> Any:
        import av
        audio_buf = io.BytesIO(mp3_bytes)
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=target_rate)
        chunks: list[Any] = []

        codec = "wav" if mp3_bytes.startswith(b"RIFF") else "mp3"
        with av.open(audio_buf, format=codec) as container:
            for frame in container.decode(audio=0):  # type: ignore[union-attr]
                for resampled in resampler.resample(frame):
                    arr = resampled.to_ndarray()
                    chunks.append(arr.reshape(-1))
            if chunks:
                chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(None))

        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks).astype(np.float32, copy=False)

    async def _render(self, text: str, local: bool, serious: bool) -> Audio | None:
        if self.neural:
            result = await asyncio.to_thread(self.neural.render, text)
            if result is not None:
                return result
        audio = b""
        if not local and not self._interrupted.is_set():
            try:
                audio = await asyncio.wait_for(self.synthesize_mp3(text, serious=serious), 6)
            except Exception as exc:
                logger.info("Online speech unavailable: %s", exc)
        if not audio and not self._interrupted.is_set() and sys.platform == "win32":
            audio = await asyncio.to_thread(windows_speech, text)
        if not audio or self._interrupted.is_set():
            return None
        pcm = await asyncio.to_thread(self.decode_mp3_to_pcm, audio, 24000)
        return (pcm, 24000) if len(pcm) else None

    async def speak(self, text: str, *, serious: bool = False, local: bool = False) -> bool:
        cleaned = text.strip()
        if not cleaned:
            return False

        self._interrupted.clear()
        self.is_speaking.set()
        playing = False
        try:
            parts = [cleaned]
            if self.neural and len(cleaned) > 160:
                sentences = re.split(r"(?<=[.!?])\s+", cleaned)
                parts = [part for s in sentences for part in textwrap.wrap(s, 160)]
            audio = await self._render(parts[0], local, serious)
            for i in range(len(parts)):
                if self._interrupted.is_set() or audio is None:
                    return False
                if not playing and self.on_playback:
                    self.on_playback(True)
                playing = True
                playback = asyncio.to_thread(self._play_pcm, *audio)
                if i + 1 < len(parts):
                    # Synthesize only the next chunk while this one is audible.
                    _, audio = await asyncio.gather(
                        playback, self._render(parts[i + 1], local, serious)
                    )
                else:
                    await playback
            return not self._interrupted.is_set()
        except Exception as exc:
            logger.warning("TTS playback failed: %s", exc)
            return False
        finally:
            self.is_speaking.clear()
            if playing and self.on_playback:
                self.on_playback(False)

    @staticmethod
    def _play_pcm(pcm: Any, samplerate: int) -> None:
        import av
        import sounddevice as sd

        if len(pcm) == 0:
            return
        # Match the output device's native mix rate for both speech and the cue.
        rate = int(sd.query_devices(kind="output")["default_samplerate"])
        frame = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="fltp", layout="mono")
        frame.sample_rate = samplerate
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=rate)
        frames = resampler.resample(frame) + resampler.resample(None)
        samples = np.concatenate([f.to_ndarray().ravel() for f in frames])
        sd.play(samples, samplerate=rate)
        sd.wait()
