from __future__ import annotations

from tycho.desktop.audio.stt import VoiceListener, strip_wake_phrase


def test_voice_listener_lazy_load_and_unload() -> None:
    listener = VoiceListener(model_size="base.en", idle_unload_s=0)
    assert listener.is_model_loaded is False

    # Empty audio should not trigger model loading
    assert listener.transcribe(b"") == ""
    assert listener.is_model_loaded is False

    # Unloading when already unloaded is a safe no-op
    listener.unload()
    assert listener.is_model_loaded is False


def test_strip_wake_phrase() -> None:
    assert strip_wake_phrase("Hey Tycho, what is my RAM usage?") == "what is my RAM usage?"
    assert strip_wake_phrase("ok taiko open spotify") == "open spotify"
