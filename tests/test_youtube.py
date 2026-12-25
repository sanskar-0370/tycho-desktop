from __future__ import annotations

import threading
from collections.abc import Callable
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.capsule import Capsule
from tycho.desktop.control.desktop_agent import DesktopAgent, is_agent_task
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.youtube import (
    YouTubeError,
    YouTubePlayer,
    candidate,
    verify,
    youtube_request,
)
from tycho.shared.config import TychoSettings

GOAL = "play the latest trailer uploaded by Warner Bros. on YouTube"
VIDEO = "a1234567890"


@pytest.mark.parametrize(
    "text",
    [
        GOAL,
        "Play the latest Warner Bros. trailer on YouTube.",
        "Open YouTube and play the most recent trailer from Warner Brothers",
        "Task, play the newest WB trailer on You Tube!",
        "Automate, play the latest trailer from Warner Bros.",
    ],
)
def test_trailer_intent(text: str) -> None:
    request = youtube_request(text)
    assert request and request.latest_trailer and is_agent_task(text)


def test_other_media_and_search_stay_separate() -> None:
    for text in ["Open YouTube", "Play my top song on Spotify", "Search YouTube for piano"]:
        assert youtube_request(text) is None
    request = youtube_request("play piano lessons on YouTube")
    assert request and request.query == "piano lessons" and not request.latest_trailer


def test_only_regular_trailer_watch_links() -> None:
    link = "/watch?v=" + VIDEO
    title = "Film | Official Teaser Trailer"
    assert candidate(title, link, True) == VIDEO
    for other in ["Behind the scenes", "Trailer Tomorrow", "Trailer reaction", "TV Spot"]:
        assert not candidate(other, link, True)
    for uri in ["/shorts/" + VIDEO, "https://other.test" + link, "/watch?v=bad", "/redirect"]:
        assert not candidate(title, uri, True)


def test_playback_requires_advancing_content_after_ad(monkeypatch: pytest.MonkeyPatch) -> None:
    page = Mock(url="https://www.youtube.com/watch?v=" + VIDEO)
    playing = {"playing": True, "seconds": 0}
    page.evaluate.side_effect = [
        playing,
        None,
        dict(playing, seconds=2),
        dict(playing, seconds=3.2),
    ]
    verify(page, VIDEO, lambda: False)
    assert page.evaluate.call_count == 4
    page.evaluate.side_effect = None
    page.evaluate.return_value = playing
    with monkeypatch.context() as mp:
        mp.setattr(
            "tycho.desktop.control.youtube.time", Mock(monotonic=Mock(side_effect=[0, 1, 2, 9]))
        )
        with pytest.raises(YouTubeError, match="verify playback"):
            verify(page, VIDEO, lambda: False, timeout=5)
    with pytest.raises(YouTubeError, match="changed"):
        verify(page, "other", lambda: False)
    with pytest.raises(YouTubeError, match="cancelled"):
        verify(page, VIDEO, lambda: True)


@pytest.mark.parametrize("mode", ["preview", "failure"])
def test_never_retries_with_terminal(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    model, review, done = Mock(), Mock(), threading.Event()
    agent = DesktopAgent(TychoSettings(), KillSwitch(), llm_fn=model, approve=review)
    play = Mock(side_effect=YouTubeError("Video unavailable"))
    monkeypatch.setattr(agent.youtube, "_play", play)
    try:
        assert agent.start(GOAL, execute=mode == "failure", on_done=lambda _: done.set())
        assert done.wait(3)
        if mode == "failure":
            assert agent.outcome == "error" and agent.history[-1] == "Video unavailable"
        else:
            assert agent.history[-1].startswith("Preview:")
            play.assert_not_called()
        model.assert_not_called()
        review.assert_not_called()
    finally:
        agent.youtube.close()


@pytest.mark.parametrize("entry", ["hud", "capsule", "voice"])
def test_single_local_route(entry: str, monkeypatch: pytest.MonkeyPatch) -> None:
    core, play, terminal = Mock(), Mock(return_value="Playing on YouTube: Test"), Mock()
    native: list[Capsule] = []

    def capsule(dispatch: Callable[[str, str], None]) -> Capsule:
        window = Capsule(dispatch)
        native.append(window)
        return window

    monkeypatch.setattr("tycho.desktop.bridge.Capsule", capsule)
    monkeypatch.setattr(YouTubePlayer, "play", play)
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.run_powershell", terminal)
    monkeypatch.setattr("tycho.desktop.bridge.play_wake_chime", lambda: None)
    listener = Mock()
    listener.record_command_until_silence.return_value = b"audio"
    listener.transcribe.return_value = GOAL
    app = build_desktop_app(
        TychoSettings(tycho_hands_free=False),
        core,
        KillSwitch(),
        listener=listener,
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws?live=1") as ws:
        assert ws.receive_json()["pending"] is None
        assert client.get("/skydive").headers["x-frame-options"] == "DENY"
        if entry == "capsule":
            native[0].dispatch("text", GOAL)
        elif entry == "voice":
            ws.send_json({"type": "listen_once"})
        else:
            ws.send_json({"type": "command", "text": GOAL})
        while True:
            msg = ws.receive_json()
            assert msg.get("type") != "review" and msg.get("status") != "error"
            if msg.get("status") == "completed":
                break
        assert msg["brain_used"] == "desktop-agent"
        play.assert_called_once()
        assert play.call_args.args[0] == youtube_request(GOAL)
        terminal.assert_not_called()
        core.send_command.assert_not_called()
