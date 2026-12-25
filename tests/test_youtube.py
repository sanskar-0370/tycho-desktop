from __future__ import annotations

import threading
from collections.abc import Callable
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from tycho.desktop.bridge import build_desktop_app
from tycho.desktop.capsule import Capsule
from tycho.desktop.control.desktop_agent import DesktopAgent, is_agent_task, normalize_request
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.youtube import (
    YouTubeError,
    YouTubePlayer,
    candidate,
    select_result,
    verify,
    youtube_request,
)
from tycho.shared.config import TychoSettings

GOAL = "play the latest trailer uploaded by Warner Bros. on YouTube"
VIDEO = "a1234567890"
DOOMSDAY = "Play Doomsday trailer on YouTube"


@pytest.mark.parametrize(
    "phrase",
    [
        DOOMSDAY,
        "Tycho, play Doomsday trailer in You Tube, please!",
        "Hey Chat, will you play Doomsday trailer on YouTube for me?",
        "Skydiver, please play Doomsday trailer.",
        "Can you please play on YouTube: Doomsday trailer",
        "I want you to play Doomsday trailer on YouTube right now",
        "Open YouTube and play Doomsday trailer",
        "Search YouTube for Doomsday trailer and play it",
        "I want to watch Doomsday trailer on YouTube.com",
    ],
)
def test_natural_playback_requests(phrase: str) -> None:
    assert is_agent_task(phrase)
    assert youtube_request(normalize_request(phrase)) == youtube_request(DOOMSDAY)


def test_named_trailer_selection() -> None:
    request = youtube_request(DOOMSDAY)
    assert request
    link = "/watch?v=" + VIDEO
    others = [
        ["Avengers: Doomsday fan-made concept trailer", link, "", "yes"],
        ["Avengers: Doomsday Trailer Reaction", link, "", "yes"],
        ["Doomsday in theaters soon", link, "", "yes"],
        ["Unrelated | Official Trailer", link, "", "yes"],
    ]
    assert select_result(request, others) is None
    rows = others + [
        ["Doomsday trailer", link, "", "no"],
        ["Avengers: Doomsday | Final Trailer", link, "", "yes"],
    ]
    assert select_result(request, rows) == (5, VIDEO, rows[5][0])
    assert youtube_request("How do I play Doomsday trailer on YouTube?") is None
    assert youtube_request("Play Doomsday trailer on Spotify") is None
    assert normalize_request("Please dictate Please open the file for me.") == (
        "dictate Please open the file for me."
    )


def test_unresolved_playback_does_not_go_to_chat() -> None:
    core = Mock()
    app = build_desktop_app(
        TychoSettings(),
        core,
        KillSwitch(),
        execute_reflexes=False,
        enable_voice_by_default=False,
        telemetry_interval_s=0,
    )
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "command", "text": "Play it for me"})
        response = ws.receive_json()
        assert response["status"] == "error" and "YouTube" in response["text"]
        core.send_command.assert_not_called()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Hey Chat, could you click the Play button, please?", "click the Play button"),
        ("Skydive, will you open GitHub for me?", "open GitHub"),
        ("Tycho, I need you to open Notepad.", "open Notepad."),
    ],
)
def test_desktop_requests_share_framing(text: str, expected: str) -> None:
    assert normalize_request(text) == expected
    assert is_agent_task(text)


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
@pytest.mark.parametrize("phrase", [GOAL, DOOMSDAY, "Tycho, play Doomsday trailer, please."])
def test_single_local_route(entry: str, phrase: str, monkeypatch: pytest.MonkeyPatch) -> None:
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
    listener.transcribe.return_value = phrase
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
            native[0].dispatch("text", phrase)
        elif entry == "voice":
            ws.send_json({"type": "listen_once"})
        else:
            ws.send_json({"type": "command", "text": phrase})
        while True:
            msg = ws.receive_json()
            assert msg.get("type") != "review" and msg.get("status") != "error"
            if msg.get("status") == "completed":
                break
        assert msg["brain_used"] == "desktop-agent"
        play.assert_called_once()
        assert play.call_args.args[0] == youtube_request(normalize_request(phrase))
        terminal.assert_not_called()
        core.send_command.assert_not_called()
