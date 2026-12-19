from __future__ import annotations

import threading
from unittest.mock import Mock

import pytest

from tycho.desktop.control.desktop_agent import DesktopAgent, is_agent_task
from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.spotify import PlaybackError, SpotifyDesktop, Track, playback_query
from tycho.shared.config import TychoSettings


def test_spotify_cold_start_replaces_splash_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    player = SpotifyDesktop(Mock(), lambda: False)
    splash, ready = Mock(), Mock()
    splash.GroupControl.return_value.Exists.return_value = False
    ready.GroupControl.return_value.Exists.return_value = True
    opened = Mock()
    documents = Mock(side_effect=[None, splash, ready])
    monkeypatch.setattr(player, "_open", opened)
    monkeypatch.setattr(player, "_document", documents)
    monkeypatch.setattr("tycho.desktop.control.spotify.time.sleep", lambda _: None)
    player.connect()
    opened.assert_called_once_with("spotify:")
    assert player.root is ready
    assert documents.call_count == 3


def test_stop_during_spotify_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped = threading.Event()
    player = SpotifyDesktop(Mock(), stopped.is_set)
    monkeypatch.setattr(player, "_open", Mock())
    monkeypatch.setattr(player, "_document", stopped.set)
    with pytest.raises(PlaybackError, match="cancelled"):
        player.connect()


@pytest.mark.parametrize(
    "goal",
    [
        "Open Spotify and play my most played song.",
        "Can you please open Spotify, then play my most-played track?",
        "Play my top song on Spotify",
    ],
)
def test_spotify_goals_never_end_at_launch(monkeypatch: pytest.MonkeyPatch, goal: str) -> None:
    assert is_agent_task(goal)
    play = Mock(return_value="Playing Example, first on Spotify's On Repeat.")
    model = Mock(side_effect=AssertionError("Unexpected model call"))
    monkeypatch.setattr("tycho.desktop.control.desktop_agent.play_spotify", play)
    agent = DesktopAgent(TychoSettings(), KillSwitch(), llm_fn=model)
    done = threading.Event()
    assert agent.start(goal, execute=False, on_done=lambda _: done.set())
    assert done.wait(2)
    assert agent.outcome == "completed"
    assert agent.history[-1] == play.return_value
    assert play.call_count == 1
    assert not play.call_args.kwargs["execute"]
    model.assert_not_called()


def test_spotify_select_and_verify(monkeypatch: pytest.MonkeyPatch) -> None:
    assert playback_query("Open Spotify") is None
    assert playback_query("Play music") is None
    assert playback_query("Play Example on Spotify") == "Example"
    player = SpotifyDesktop(Mock(), lambda: False)
    grid = Mock()
    button = Mock(Name="Play Example")
    monkeypatch.setattr(player, "_top_tracks", lambda: None)
    monkeypatch.setattr(player, "_repeat", lambda: grid)
    selected = Mock(side_effect=lambda g, source: Track("Example", button, source))
    monkeypatch.setattr(player, "_track", selected)
    track = player.select("my most played song")
    selected.assert_called_once_with(grid, "first on Spotify's On Repeat")
    monkeypatch.setattr(player, "_playing", Mock(side_effect=[False, True]))
    assert player.play(track) == "Playing Example, first on Spotify's On Repeat."
    button.GetInvokePattern.return_value.Invoke.assert_called_once()


def test_spotify_never_claims_unverified_playback(monkeypatch: pytest.MonkeyPatch) -> None:
    player = SpotifyDesktop(Mock(), lambda: False)
    button = Mock(Name="Play Example")
    track = Track("Example", button, "on Spotify")
    monkeypatch.setattr(player, "_playing", lambda title: False)
    monkeypatch.setattr(player, "_wait", lambda read, seconds: None)
    with pytest.raises(PlaybackError, match="confirm playback"):
        player.play(track)
    player.cancelled = lambda: True
    with pytest.raises(PlaybackError, match="cancelled"):
        player.play(track)
    button.GetInvokePattern.return_value.Invoke.assert_called_once()


def test_partial_agent_goal_is_not_reported_as_completed() -> None:
    model = Mock(
        side_effect=[
            '{"tool":"launch_app","args":{"app":"notepad"}}',
            '{"tool":"done","args":{"summary":"All done"}}',
            '{"tool":"done","args":{"summary":"All done"}}',
        ]
    )
    agent = DesktopAgent(TychoSettings(), KillSwitch(), llm_fn=model)
    done = threading.Event()
    assert agent.start("Open Notepad and write a file", execute=False, on_done=lambda _: done.set())
    assert done.wait(2)
    assert agent.outcome == "error"
    assert "couldn't verify" in agent.history[-1]
