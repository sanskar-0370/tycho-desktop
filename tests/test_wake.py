from __future__ import annotations

import threading
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tycho.desktop.audio.stt import VoiceListener
from tycho.desktop.audio.tts import VoiceSynthesizer
from tycho.desktop.audio.wake import WakeWordDaemon, match_wake_transcript
from tycho.desktop.bridge import GREETINGS, CoreBridgeClient, build_desktop_app
from tycho.desktop.control.browser import open_browser_tabs
from tycho.desktop.control.desktop_agent import DesktopAgent
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.launcher import HUD_URL, show_hud
from tycho.shared.config import TychoSettings


def test_match_wake_transcript_variants_and_inline() -> None:
    assert match_wake_transcript("Hey Tycho") == (True, "")
    assert match_wake_transcript("ok taiko, open VS Code") == (True, "open VS Code")
    assert match_wake_transcript("Hey tyco check RAM") == (True, "check RAM")
    assert match_wake_transcript("hello world") == (False, "")
    assert match_wake_transcript("I said hey Tyco, open GitHub") == (False, "")


def test_wake_daemon_respects_speaking_echo_lock() -> None:
    speaking = threading.Event()
    triggered: list[str] = []
    listener = VoiceListener(speaking_event=speaking, idle_unload_s=0)
    daemon = WakeWordDaemon(
        listener,
        speaking,
        triggered.append,
        enable_voice_wake=False,
        cooldown_s=0.0,
    )

    speaking.set()
    daemon._fire("open chrome")
    assert triggered == []

    speaking.clear()
    daemon._fire("open chrome")
    assert triggered == ["open chrome"]


@pytest.mark.parametrize("trigger", ["Escape", "Stop!", "Abort."])
def test_stop_during_model_inference(monkeypatch: pytest.MonkeyPatch, trigger: str) -> None:
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    listen = threading.Event()
    kill = KillSwitch()
    daemons: list[WakeWordDaemon] = []
    core = Mock(spec=CoreBridgeClient)
    listener = VoiceListener()
    tool = Mock()

    def infer(self: DesktopAgent, messages: list[dict[str, str]]) -> str:
        started.set()
        release.wait(4)
        return '{"tool":"launch_app","args":{"app":"notepad"}}'

    def record(**options: Any) -> bytes:
        if trigger == "Escape" or finished.is_set():
            release.wait(4)
            return b""
        listen.wait(4)
        finished.set()
        return trigger.encode()

    monkeypatch.setattr(DesktopAgent, "_query_ollama", infer)
    monkeypatch.setattr(DesktopAgent, "_execute_tool", tool)
    monkeypatch.setattr(WakeWordDaemon, "_register_hotkey", lambda self: daemons.append(self))
    monkeypatch.setattr(listener, "record_command_until_silence", record)
    monkeypatch.setattr(listener, "transcribe", bytes.decode)
    app = build_desktop_app(
        TychoSettings(),
        core,
        kill,
        listener=listener,
        execute_reflexes=False,
        enable_wake_daemon=True,
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "task check cancellation"})
        assert ws.receive_json()["status"] == "executing"
        assert started.wait(2)
        listen.set()
        if trigger == "Escape":
            daemons[0]._escape()
        try:
            assert ws.receive_json()["status"] == "stopped"
            assert kill.is_triggered()
        finally:
            release.set()
        assert ws.receive_json()["status"] == "executing"
        assert ws.receive_json()["status"] == "stopped"
    tool.assert_not_called()
    core.send_command.assert_not_called()


@pytest.mark.parametrize(
    ("wake", "follow_up"),
    [("Hey Tycho", "Open GitHub."), ("Hey Tycho, open GitHub", None), ("Hey Tycho", "")],
)
def test_voice_handoff_without_hud(
    monkeypatch: pytest.MonkeyPatch, wake: str, follow_up: str | None
) -> None:
    resumed = threading.Event()
    finished = threading.Event()
    opened = threading.Event()
    events: list[str] = []
    urls: list[str] = []

    def record(**options: float) -> bytes:
        if not options:
            events.append("capture")
            return (follow_up or "").encode()
        if not events:
            events.append("wake")
            return wake.encode()
        resumed.set()
        finished.wait(5)
        return b""

    def open_tabs(targets: list[str], *, execute: bool) -> dict[str, Any]:
        assert not execute
        result = open_browser_tabs(targets, execute=execute)
        urls.extend(result["opened"])
        opened.set()
        return result

    listener = Mock(spec=VoiceListener)
    listener.interrupt = threading.Event()
    listener.microphone_ready = threading.Event()
    listener.record_command_until_silence.side_effect = record
    listener.transcribe.side_effect = bytes.decode
    core = Mock(spec=CoreBridgeClient)
    ollama = Mock(side_effect=AssertionError("Unexpected Ollama request"))
    monkeypatch.setattr("httpx.Client.post", ollama)
    monkeypatch.setattr(WakeWordDaemon, "_register_hotkey", lambda self: None)
    monkeypatch.setattr("tycho.desktop.bridge.show_hud", Mock())
    monkeypatch.setattr("tycho.desktop.bridge.play_wake_chime", lambda: events.append("beep"))
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.open_browser_tabs", open_tabs)
    app = build_desktop_app(
        TychoSettings(_env_file=None),  # type: ignore[call-arg]
        core,
        KillSwitch(),
        listener=listener,
        enable_wake_daemon=True,
        enable_voice_by_default=False,
        execute_reflexes=False,
    )
    try:
        with TestClient(app):
            assert resumed.wait(3)
            if follow_up != "":
                assert opened.wait(3)
    finally:
        finished.set()

    assert events == (["wake", "beep"] if follow_up is None else ["wake", "beep", "capture"])
    assert urls == ([] if follow_up == "" else ["https://github.com"])
    core.send_command.assert_not_called()
    ollama.assert_not_called()


@pytest.mark.parametrize("phrase", ["Hey, Tyco!", "Okay Tyco, please open Git Hub."])
def test_background_wake_and_popup(monkeypatch: pytest.MonkeyPatch, phrase: str) -> None:
    events: list[str] = []
    daemons: list[WakeWordDaemon] = []
    core = Mock(spec=CoreBridgeClient)
    listener = VoiceListener()
    tts = VoiceSynthesizer()

    def show(*, wake: bool) -> bool:
        assert wake
        events.append("popup")
        return True

    def record() -> bytes:
        events.append("capture")
        return b"Open GitHub."

    async def speak(text: str, *, local: bool = False) -> bool:
        assert local
        events.append(text)
        return True

    monkeypatch.setattr(WakeWordDaemon, "start", lambda self: daemons.append(self))
    monkeypatch.setattr("tycho.desktop.bridge.show_hud", show)
    monkeypatch.setattr("tycho.desktop.bridge.play_wake_chime", lambda: events.append("chime"))
    monkeypatch.setattr(listener, "record_command_until_silence", record)
    monkeypatch.setattr(listener, "transcribe", bytes.decode)
    monkeypatch.setattr(tts, "speak", speak)
    app = build_desktop_app(
        TychoSettings(_env_file=None),  # type: ignore[call-arg]
        core,
        KillSwitch(),
        listener=listener,
        synthesizer=tts,
        enable_wake_daemon=True,
        popup_on_wake=True,
        execute_reflexes=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws?live=1") as ws:
        assert ws.receive_json()["wake_enabled"]
        matched, inline = match_wake_transcript(phrase)
        assert matched
        daemons[0]._fire(inline)
        assert ws.receive_json() == {"type": "wake", "greeting": None if inline else GREETINGS[0]}
        while True:
            message = ws.receive_json()
            if message.get("status") in {"completed", "error"}:
                break
        assert message["source"] == "agent"
        assert message["text"] == "Preview: https://github.com"
        assert ws.receive_json()["task"] is None
        assert events == (
            ["popup", "chime", message["text"]]
            if inline
            else ["popup", GREETINGS[0], "chime", "capture", message["text"]]
        )
        assert daemons[0].try_pause()
        core.send_command.assert_not_called()


def test_popup_restores_existing_window(monkeypatch: pytest.MonkeyPatch) -> None:
    launch = Mock(return_value=True)
    monkeypatch.setattr("tycho.desktop.launcher._last_launch", -10.0)
    monkeypatch.setattr("tycho.desktop.launcher.launch_hud_window", launch)
    focus = Mock(side_effect=[False, False, True])
    monkeypatch.setattr("tycho.desktop.launcher.bring_hud_to_foreground", focus)
    assert show_hud(wake=True)
    assert show_hud(wake=True)
    assert show_hud()
    launch.assert_called_once_with(HUD_URL + "/?wake=1", fullscreen=True)
    assert all(call.kwargs == {"fullscreen": True} for call in focus.call_args_list)
    assert focus.call_count == 3


def test_spoken_result_then_follow_up_until_silence(monkeypatch: pytest.MonkeyPatch) -> None:
    listener = VoiceListener()
    tts = VoiceSynthesizer()
    daemons: list[WakeWordDaemon] = []
    events: list[str] = []
    audio = iter([b"Open GitHub.", b"Open YouTube.", b""])

    def record(**opts: Any) -> bytes:
        if opts:
            assert opts["start_timeout"] == 5
            events.append("follow-up")
        else:
            events.append("first")
        return next(audio)

    async def say(text: str, *, local: bool) -> bool:
        assert local
        events.append(text)
        return True

    monkeypatch.setattr(WakeWordDaemon, "start", lambda self: daemons.append(self))
    monkeypatch.setattr(listener, "record_command_until_silence", record)
    monkeypatch.setattr(listener, "transcribe", bytes.decode)
    monkeypatch.setattr(tts, "speak", say)
    monkeypatch.setattr("tycho.desktop.bridge.play_wake_chime", lambda: events.append("cue"))
    core = Mock(spec=CoreBridgeClient)
    app = build_desktop_app(
        TychoSettings(),
        core,
        KillSwitch(),
        listener=listener,
        synthesizer=tts,
        enable_wake_daemon=True,
        execute_reflexes=False,
        follow_up_seconds=5,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws?live=1") as ws:
        ws.receive_json()
        daemons[0]._fire()
        ended = 0
        while ended < 3:
            data = ws.receive_json()
            assert data.get("status") != "error"
            if data["type"] == "listening" and not data["active"]:
                ended += 1
        assert events == [
            "Ready.",
            "cue",
            "first",
            "Preview: https://github.com",
            "follow-up",
            "Preview: https://www.youtube.com",
            "follow-up",
        ]
        assert not client.get("/api/state").json()["follow_up"]
        assert daemons[0].try_pause()
        core.send_command.assert_not_called()
