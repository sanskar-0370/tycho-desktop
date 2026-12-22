"""Spotify desktop playback through the signed-in app's accessible controls."""

from __future__ import annotations

import logging
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from importlib import import_module
from typing import Any
from urllib.parse import quote

logger = logging.getLogger(__name__)
_TOP = re.compile(
    r"(?:(?:my|the) )?(?:most[ -]played|most listened to|top|number one) "
    r"(?:song|track)(?: this month)?",
    re.I,
)
_OPEN = re.compile(
    r"^(?:open|launch|start) spotify[.,! ]+(?:and |then |and then )?(?:please )?play ", re.I
)


def playback_query(text: str) -> str | None:
    text = " ".join(text.strip(" .?!").split())
    opened = _OPEN.match(text)
    if opened:
        query = text[opened.end() :]
    elif text.casefold().startswith("play "):
        query = text[5:]
        if not (_TOP.fullmatch(query) or query.casefold().endswith(" on spotify")):
            return None
    else:
        return None
    return re.sub(r" on spotify$", "", query, flags=re.I).strip(" ,") or None


class PlaybackError(Exception):
    """A short message suitable for speaking to the user."""


@dataclass
class Track:
    title: str
    button: Any
    source: str


class SpotifyDesktop:
    def __init__(self, ui: Any, cancelled: Callable[[], bool]) -> None:
        self.ui = ui
        self.cancelled = cancelled
        self.root: Any = None

    def _check(self) -> None:
        if self.cancelled():
            raise PlaybackError("Playback cancelled.")

    def _wait(self, read: Callable[[], Any], seconds: float) -> Any:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self._check()
            try:
                value = read()
                if value:
                    return value
            except PlaybackError:
                raise
            except Exception:
                # Spotify replaces its accessibility tree during navigation.
                logger.debug("Waiting for Spotify controls", exc_info=True)
            time.sleep(0.16)
        return None

    def _open(self, uri: str) -> None:
        self._check()
        if sys.platform != "win32":
            raise PlaybackError("Spotify desktop control requires Windows.")
        os.startfile(uri)

    def _document(self) -> Any:
        psutil = import_module("psutil")

        for window in self.ui.GetRootControl().GetChildren():
            if window.ClassName != "Chrome_WidgetWin_1":
                continue
            if psutil.Process(window.ProcessId).name().lower() != "spotify.exe":
                continue
            doc = window.DocumentControl(AutomationId="RootWebArea")
            if doc.Exists(0.2, 0.1):
                return doc
        return None

    def connect(self) -> None:
        self._open("spotify:")

        def player_document() -> Any:
            # The splash screen and the signed-in player can have different
            # accessibility trees. Reacquire the document on every cold-start poll.
            doc = self._document()
            if doc and doc.GroupControl(Name="Player controls").Exists(0.2, 0.1):
                return doc
            return None

        self.root = self._wait(player_document, 24)
        if not self.root:
            raise PlaybackError("Spotify's player isn't ready. Check the desktop app and sign in.")

    def _top_tracks(self) -> Any:
        nav = self.root.GroupControl(AutomationId="global-nav-bar")
        if not nav.Exists(0.6):
            return None
        # UIA_IsExpandCollapsePatternAvailablePropertyId identifies the account menu.
        menus = [
            b
            for b in nav.GetChildren()
            if b.ControlTypeName == "ButtonControl" and b.GetPropertyValue(30028)
        ]
        if len(menus) != 1:
            return None
        self._check()
        menus[0].GetExpandCollapsePattern().Expand()
        profile = self.root.MenuItemControl(Name="Profile")
        if not profile.Exists(1):
            return None
        self._check()
        profile.GetLegacyIAccessiblePattern().DoDefaultAction()
        section = self.root.GroupControl(Name="Top tracks this month")
        if self._wait(lambda: section.Exists(0.2), 2.5):
            return section.DataGridControl()
        return None

    def _search(self, query: str) -> Any:
        self._open("spotify:search:" + quote(query, safe=""))
        return self.root.DataGridControl(Name="Search results")

    def _repeat(self) -> Any:
        grid = self._search("On Repeat")

        def playlist_id() -> str | None:
            row = grid.DataItemControl(Name="On Repeat", searchDepth=1)
            if not row.Exists(0.2) or not row.HyperlinkControl(Name="Spotify").Exists(0.2):
                return None
            link = row.HyperlinkControl(Name="On Repeat")
            if not link.Exists(0.2):
                return None
            # UIA_ValueValuePropertyId is the visible hyperlink's URL.
            match = re.search(r"/playlist/([a-zA-Z0-9]{22})$", link.GetPropertyValue(30045))
            return match[1] if match else None

        identifier = self._wait(playlist_id, 8)
        if not identifier:
            raise PlaybackError("I couldn't find Spotify's On Repeat playlist.")
        self._open("spotify:playlist:" + identifier)
        return self.root.DataGridControl(Name="On Repeat")

    @staticmethod
    def _track(grid: Any, source: str, query: str = "") -> Track | None:
        if not grid.Exists(0.2):
            return None
        for row in grid.GetChildren():
            if row.ControlTypeName != "DataItemControl":
                continue
            if query:
                link = row.HyperlinkControl(
                    Compare=lambda c, _: "/track/" in str(c.GetPropertyValue(30045))
                )
                if not link.Exists(0.05, 0.05):
                    continue
                title = link.Name
                names = [
                    c.Name for c in _descendants(row) if c.ControlTypeName == "HyperlinkControl"
                ]
                words = set(re.findall(r"\w+", " ".join(names).casefold()))
                requested = set(re.findall(r"\w+", query.casefold())) - {"by"}
                if not requested or not requested.issubset(words):
                    continue
            else:
                cells = [c for c in row.GetChildren() if c.ControlTypeName == "DataItemControl"]
                if len(cells) < 2 or not cells[0].TextControl(Name="1").Exists(0.05, 0.05):
                    continue
                label = cells[1].TextControl()
                if not label.Exists(0.1):
                    return None
                title = label.Name
            button = row.ButtonControl(RegexName=r"^(Play|Pause)( |$)")
            if title and button.Exists(0.15):
                return Track(title, button, source)
        return None

    def select(self, query: str) -> Track:
        playlist = re.fullmatch(r"(?:my )?playlist(?: called| named)?(?: (.+))?", query, re.I)
        if playlist:
            title = playlist[1]
            if not title:
                raise PlaybackError(
                    "Please name the playlist. Say play playlist followed by its name on Spotify."
                )
            links = self.root.HyperlinkControl(
                Name=title, Compare=lambda c, _: "/playlist/" in str(c.GetPropertyValue(30045))
            )
            if not links.Exists(1):
                raise PlaybackError("I couldn't find that named playlist in your visible library.")
            match = re.search(r"/playlist/([a-zA-Z0-9]{22})", str(links.GetPropertyValue(30045)))
            if not match:
                raise PlaybackError("Unable to verify the playlist link.")
            self._check()
            self._open("spotify:playlist:" + match[1])
            grid = self.root.DataGridControl(Name=title)
            track = self._wait(lambda: self._track(grid, "from " + title), 8)
            if not isinstance(track, Track):
                raise PlaybackError("Unable to verify the first track.")
            return track
        top = bool(_TOP.fullmatch(query))
        if top:
            grid = self._top_tracks()
            if grid:
                first = self._wait(lambda: self._track(grid, "your top track this month"), 2)
                if isinstance(first, Track):
                    return first
        if top or query.casefold() == "on repeat":
            grid = self._repeat()
            track = self._wait(lambda: self._track(grid, "first on Spotify's On Repeat"), 8)
        else:
            grid = self._search(query)
            track = self._wait(lambda: self._track(grid, "on Spotify", query), 8)
        if not isinstance(track, Track):
            raise PlaybackError("I couldn't identify a playable track on Spotify.")
        return track

    def _playing(self, title: str) -> bool:
        player = self.root.GroupControl(Name="Player controls")
        if not player.Exists(0.2) or not player.ButtonControl(Name="Pause").Exists(0.2):
            return False
        bar = player.GetParentControl()
        return bool(bar.HyperlinkControl(Name=title).Exists(0.2))

    def play(self, track: Track) -> str:
        self._check()
        if not self._playing(track.title):
            if not track.button.Name.startswith("Play"):
                raise PlaybackError("I couldn't verify the selected song on Spotify.")
            self._check()
            track.button.GetInvokePattern().Invoke()
        if not self._wait(lambda: self._playing(track.title), 7):
            raise PlaybackError("Spotify opened, but I couldn't confirm playback.")
        return f"Playing {track.title}, {track.source}."


def _descendants(control: Any, depth: int = 0) -> Iterator[Any]:
    if depth < 6:
        for child in control.GetChildren():
            yield child
            yield from _descendants(child, depth + 1)


def play_spotify(query: str, *, execute: bool, cancelled: Callable[[], bool]) -> str:
    if not execute:
        return f"Preview: play {query} on Spotify."
    if sys.platform != "win32":
        raise PlaybackError("Spotify desktop control requires Windows.")
    try:
        ui = import_module("uiautomation")
        with ui.UIAutomationInitializerInThread():
            player = SpotifyDesktop(ui, cancelled)
            player.connect()
            return player.play(player.select(query))
    except PlaybackError:
        raise
    except Exception as exc:
        logger.warning("Spotify desktop controls unavailable: %s", exc)
        raise PlaybackError("I couldn't confirm playback. Check the Spotify desktop app.") from exc
