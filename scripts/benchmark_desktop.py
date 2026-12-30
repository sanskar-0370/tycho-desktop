"""Offline voice replay. Run in a fresh interpreter, with optional cached local models."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import statistics
import sys
import time
import tracemalloc
from types import SimpleNamespace
from unittest.mock import patch

import psutil


def memory() -> float:
    return round(psutil.Process().memory_info().rss / 2**20, 1)


def peak() -> float:
    if sys.platform == "win32":
        return round(psutil.Process().memory_info().peak_wset / 2**20, 1)
    import resource

    unit = 1 if sys.platform == "darwin" else 1024
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit / 2**20, 1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models", action="store_true", help="Replay with cached Kokoro and Whisper"
    )
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--max-peak-mib", type=float)
    parser.add_argument("--max-capture-kib", type=float)
    parser.add_argument("--max-endpoint-ms", type=float)
    parser.add_argument("--max-response-ms", type=float)
    opts = parser.parse_args()
    if opts.runs < 1 or (opts.max_response_ms is not None and not opts.models):
        parser.error("Use positive runs and enable --models for a response budget")
    os.environ["HF_HUB_OFFLINE"] = "1"
    import numpy as np

    from tycho.desktop.audio.stt import VoiceListener
    from tycho.desktop.audio.tts import VoiceSynthesizer
    from tycho.desktop.audio.voice import NeuralVoice
    from tycho.desktop.bridge import GREETINGS
    from tycho.desktop.control.desktop_agent import DesktopAgent
    from tycho.desktop.control.reflexes import KillSwitch
    from tycho.shared.config import TychoSettings

    stats = {"import_mib": memory()}
    if "playwright.sync_api" in sys.modules:
        raise SystemExit("Browser driver loaded during desktop import")
    listener = VoiceListener(idle_unload_s=0)
    sample = np.full(8 * 16000, 0.1, dtype=np.float32)

    class Replay:
        def __init__(self, **kwargs: object) -> None:
            self.pos = 0

        def __enter__(self) -> Replay:
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def read(self, n: int) -> tuple[np.ndarray, bool]:
            chunk = sample[self.pos : self.pos + n]
            self.pos += n
            return np.pad(chunk, (0, n - len(chunk))).reshape(-1, 1), False

    with patch.dict(sys.modules, {"sounddevice": SimpleNamespace(InputStream=Replay)}):
        tracemalloc.start()
        captured = listener.record_command_until_silence()
        stats["capture_peak_kib"] = round(tracemalloc.get_traced_memory()[1] / 1024, 1)
        tracemalloc.stop()
        if len(captured) <= sample.nbytes:
            raise SystemExit("Incomplete audio capture")
        stats["endpoint_ms"] = (len(captured) // 4 - len(sample)) / 16
        if opts.models:
            import threading

            voice = NeuralVoice.installed()
            if not voice:
                raise SystemExit("Local Kokoro files required")
            listener.warm_up()
            voice.warm_up(*GREETINGS)
            stats["warm_mib"] = memory()
            source = voice.render("Open GitHub.")
            if not source or not listener.is_model_loaded:
                raise SystemExit("Cached models failed to load")
            data, rate = source
            sample = np.interp(
                np.arange(0, len(data), rate / 16000), np.arange(len(data)), data
            ).astype(np.float32)
            synth = VoiceSynthesizer(neural=voice)
            agent = DesktopAgent(TychoSettings(), KillSwitch(), llm_fn=lambda _: "invalid")
            responses = []
            decode = []

            def replay() -> None:
                pcm = listener.record_command_until_silence()
                t = time.perf_counter()
                text = listener.transcribe(pcm)
                decode.append((time.perf_counter() - t) * 1000)
                result: list[str] = []
                finished = threading.Event()

                def done(msg: str) -> None:
                    result.append(msg)
                    finished.set()

                if not agent.start(text, execute=False, on_done=done) or not finished.wait(5):
                    raise SystemExit("Preview did not complete")
                if "github.com" not in result[0].lower():
                    raise SystemExit("Speech replay did not route to GitHub")
                rendered = []

                def sink(*_: object) -> None:
                    rendered.append(time.perf_counter())

                with (
                    patch.object(synth, "_play_pcm", sink),
                    patch("tycho.desktop.audio.tts.windows_speech", side_effect=AssertionError),
                ):
                    if not asyncio.run(synth.speak("Opened GitHub.", local=True)):
                        raise SystemExit("No local audio")
                responses.append((rendered[0] - t) * 1000 + stats["endpoint_ms"])

            for _ in range(opts.runs):
                replay()
            stats["decode_median_ms"] = round(statistics.median(decode), 1)
            stats["response_median_ms"] = round(statistics.median(responses), 1)
            stats["response_p95_ms"] = round(sorted(responses)[math.ceil(0.95 * opts.runs) - 1], 1)
            stats["runs"] = opts.runs
            agent.youtube.close()
            agent.browser.close()
            voice.release_idle(0)
            stats["after_voice_release_mib"] = memory()
            listener.unload()
            stats["after_both_released_mib"] = memory()
    stats["peak_mib"] = peak()
    print(json.dumps(stats, indent=2))
    if opts.max_capture_kib is not None and stats["capture_peak_kib"] > opts.max_capture_kib:
        raise SystemExit("Capture allocation budget exceeded")
    if opts.max_endpoint_ms is not None and stats["endpoint_ms"] > opts.max_endpoint_ms:
        raise SystemExit("Silence budget exceeded")
    if opts.max_peak_mib is not None and stats["peak_mib"] > opts.max_peak_mib:
        raise SystemExit("RSS budget exceeded")
    if opts.max_response_ms is not None and stats["response_p95_ms"] > opts.max_response_ms:
        raise SystemExit("Response budget exceeded")


if __name__ == "__main__":
    main()
