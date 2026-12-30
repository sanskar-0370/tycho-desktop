from __future__ import annotations

import sys
import threading
import tracemalloc
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tycho.desktop.audio.stt import VoiceListener
from tycho.desktop.audio.voice import NeuralVoice
from tycho.desktop.audio.wake import WakeWordDaemon
from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.telemetry import ResourceMonitor
from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentReply, BrainTarget


def replay(monkeypatch: pytest.MonkeyPatch, levels: list[float]) -> Mock:
    frames = iter(levels)
    stream = Mock()
    stream.read.side_effect = lambda n: (np.full((n, 1), next(frames), dtype=np.float32), False)
    stream.__enter__ = Mock(return_value=stream)
    stream.__exit__ = Mock(return_value=False)
    monkeypatch.setitem(
        sys.modules, "sounddevice", SimpleNamespace(InputStream=lambda **kw: stream)
    )
    return stream


def test_endpoint_and_preroll_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    # 20 s waiting, a phrase with a short pause, then silence.
    stream = replay(monkeypatch, [0.0] * 400 + [0.5] + [0.0] * 8 + [0.25] + [0.0] * 20)
    listener = VoiceListener()
    pcm = listener.record_command_until_silence(cancel=threading.Event())
    samples = np.frombuffer(pcm, dtype=np.float32)
    assert stream.read.call_count == 421
    assert np.flatnonzero(samples)[0] == 4800
    assert samples[-8801] == 0.25
    assert len(samples) == 4800 + 8000 + 8800
    assert not listener.microphone_ready.is_set() and listener.level == 0.0


def test_pcm_allocation_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    replay(monkeypatch, [0.1] * 190)
    listener = VoiceListener()
    if tracemalloc.is_tracing():
        pytest.skip("Capture budget requires a dedicated allocation trace")
    tracemalloc.start()
    try:
        pcm = listener.record_command_until_silence()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(pcm) == 608000
    # Includes mock call records and the final immutable PCM buffer.
    assert peak < 1600 * 1024


def test_silent_timeout_and_interruption(monkeypatch: pytest.MonkeyPatch) -> None:
    listener = VoiceListener()
    stream = replay(monkeypatch, [0.0] * 12)
    assert listener.record_command_until_silence(start_timeout=0.5) == b""
    assert stream.read.call_count == 10
    stop = threading.Event()

    def interrupted(n: int) -> tuple[object, bool]:
        stop.set()
        return np.ones((n, 1), np.float32), False

    stream.read.side_effect = interrupted
    assert listener.record_command_until_silence(cancel=stop, max_seconds=0.05) == b""
    assert not listener.microphone_ready.is_set()


def test_idle_release_keeps_only_fixed_cues() -> None:
    from pathlib import Path

    voice = NeuralVoice(Path("."))
    engine = Mock()
    engine.create.return_value = (np.ones(100, dtype=np.float32), 24000)
    voice._engine = engine
    voice.warm_up("Ready.")
    assert voice.render("An uncached response.") is not None
    voice.release_idle()
    assert voice._engine is engine
    voice.release_idle(0)
    assert voice._engine is None and voice._style is None
    assert voice.render("Ready.") is not None
    assert list(voice._phrases) == ["Ready."]


def test_network_rate_reset_and_pressure_hysteresis() -> None:
    monitor = ResourceMonitor()
    first: dict[str, object] = {"ram_percent": 91}
    monitor.update(first, (1024, 4096), 1)
    assert first["pressure"] == ["ram"] and "rx_kib_s" not in first
    second: dict[str, object] = {"ram_percent": 87}
    monitor.update(second, (3072, 5120), 3)
    assert second["rx_kib_s"] == 1 and second["tx_kib_s"] == 0.5
    assert second["pressure"] == ["ram"]
    third: dict[str, object] = {"ram_percent": 80}
    monitor.update(third, (0, 0), 5)
    assert third["pressure"] == [] and "rx_kib_s" not in third
    stale: dict[str, object] = {}
    monitor.update(stale, (2048, 2048), 60)
    assert "tx_kib_s" not in stale


def test_on_demand_starts_shortcuts_without_models(monkeypatch: pytest.MonkeyPatch) -> None:
    keys = Mock()
    warm = Mock()
    monkeypatch.setattr(WakeWordDaemon, "_register_hotkey", keys)
    monkeypatch.setattr(VoiceListener, "warm_up", warm)
    monkeypatch.setattr(NeuralVoice, "warm_up", warm)
    app = build_desktop_app(
        TychoSettings(tycho_voice_on_demand=True),
        Mock(),
        KillSwitch(),
        enable_wake_daemon=True,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client:
        state = client.get("/api/state").json()
        assert not any(state[k] for k in ("wake_enabled", "wake_running", "whisper_loaded"))
    keys.assert_called_once()
    warm.assert_not_called()


def test_voice_status_and_failed_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    core = Mock()
    core.send_command = AsyncMock(return_value={"brain_used": "offline"})
    model = AsyncMock(
        return_value=AgentReply(event_id="test", text="Unavailable", brain_used=BrainTarget.AUTO)
    )
    monkeypatch.setattr("tycho.desktop.bridge.ModelRouter.generate", model)
    listener = VoiceListener()
    replay(monkeypatch, [0.25] * 10 + [0.0] * 18)
    monkeypatch.setattr(listener, "transcribe", lambda _: "Hey Tycho, system status.")
    monkeypatch.setattr("tycho.desktop.bridge.play_wake_chime", lambda: None)
    app = build_desktop_app(
        TychoSettings(),
        core,
        KillSwitch(),
        listener=listener,
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "listen_once"})
        while (reply := ws.receive_json())["type"] != "reply":
            assert reply["type"] != "error"
        assert reply["status"] == "completed" and "MiB" in reply["text"]
        core.send_command.assert_not_called()
        model.assert_not_called()
        ws.send_json({"type": "command", "text": "What is a vector?"})
        failure = ws.receive_json()
        assert failure["status"] == "error" and "Ollama" in failure["text"]
        model.assert_awaited_once()
