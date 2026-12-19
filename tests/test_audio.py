from __future__ import annotations

import threading
from typing import Any
from unittest.mock import Mock

import numpy as np
import pytest

from tycho.desktop.audio.stt import is_wake_phrase, preprocess_audio, strip_wake_phrase
from tycho.desktop.audio.tts import VoiceSynthesizer, wake_chime
from tycho.desktop.audio.voice import NeuralVoice


def test_wake_chime_fades_and_has_headroom() -> None:
    pcm, rate = wake_chime()
    assert pcm.dtype == np.float32
    assert 0.2 < len(pcm) / rate < 0.5
    assert pcm[0] == pcm[-1] == 0
    assert 0.1 < np.max(np.abs(pcm)) < 0.35


async def test_neural_voice_for_local_and_core_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    neural = Mock(spec=NeuralVoice)
    neural.render.return_value = (np.ones(12, dtype=np.float32), 24000)
    synth = VoiceSynthesizer(neural=neural)
    fallback = Mock(side_effect=AssertionError("Unexpected network speech"))
    play = Mock()
    monkeypatch.setattr(synth, "synthesize_mp3", fallback)
    monkeypatch.setattr(synth, "_play_pcm", play)
    assert await synth.speak("Ready.", local=True)
    assert await synth.speak("A response from Core.")
    assert play.call_count == 2
    fallback.assert_not_called()


def test_wake_phrase_detection_and_stripping() -> None:
    assert is_wake_phrase("Hey Tycho, what is my IP?") is True
    assert is_wake_phrase("ok taiko volume up") is True
    assert is_wake_phrase("turn off the lights") is False

    assert strip_wake_phrase("Hey Tycho, volume up") == "volume up"
    assert strip_wake_phrase("Ok Tycho what is my server status") == "what is my server status"


def test_preprocess_audio_normalizes_peak() -> None:
    processed = preprocess_audio([0.1, 0.5, -0.2, 0.0])
    assert len(processed) == 4
    assert max(abs(x) for x in processed) == 1.0
    assert preprocess_audio([]) == []


async def test_tts_sets_and_clears_echo_lock(monkeypatch: Any) -> None:
    speaking = threading.Event()
    tts = VoiceSynthesizer(speaking_event=speaking)
    saw_lock_active = False
    playback: list[bool] = []
    tts.on_playback = playback.append

    async def _fake_synth(text: str, *, serious: bool = False) -> bytes:
        nonlocal saw_lock_active
        del text, serious
        saw_lock_active = speaking.is_set()
        return b"fake-mp3"

    monkeypatch.setattr(tts, "synthesize_mp3", _fake_synth)
    monkeypatch.setattr(tts, "decode_mp3_to_pcm", lambda _b, _r=24000: [0.0, 0.1])
    monkeypatch.setattr(tts, "_play_pcm", lambda _p, _r: None)

    ok = await tts.speak("Systems online.")
    assert ok is True
    assert saw_lock_active is True
    assert playback == [True, False]
    assert speaking.is_set() is False
