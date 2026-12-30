"""Direct YouTube playback. No shell, planner, credentials or desktop screenshots."""

from __future__ import annotations

import re
import shutil
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, quote_plus, urlsplit

from tycho.desktop.launcher import find_chromium_browser, minimize_hud

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Page, Playwright

CHANNEL = "UCjmJDM5pRKbUlVIzDYYWb6g"
BASE = "https://www.youtube.com"
_WARNER = re.compile(r"\b(?:warner\s+(?:bros|brothers)\.?|wb)\b", re.I)
_LATEST = re.compile(r"\b(?:latest|newest|most recent)\b", re.I)
_SKIP = re.compile(
    r"\b(?:tomorrow|countdown|reaction|breakdown|behind the scenes|making of|"
    r"coming soon|premieres? (?:in|on|at)|sneak peek|fan[ -]?made|concept|parody|"
    r"explained|review|fake|tv spot)\b",
    re.I,
)


class YouTubeError(Exception):
    """Safe failure message for the HUD and speech."""


@dataclass(frozen=True)
class Request:
    query: str
    latest_trailer: bool


def youtube_request(text: str) -> Request | None:
    text = " ".join(text.strip(" .?!").split())
    text = re.sub(r"^(?:task|agent|automate)[,: ]+", "", text, flags=re.I)
    text = re.sub(r"\byou[ -]?tube(?:\.com)?\b", "YouTube", text, flags=re.I)
    text = re.sub(r"(?:[,\s]+(?:please|for me|right now|now|thanks))+$", "", text, flags=re.I)
    text = re.sub(r"^(?:i want to|i'd like to|let's) (watch|play) ", r"\1 ", text, flags=re.I)
    opened = re.match(
        r"^(?:(?:open|launch|go to|on|in) )?youtube[,.: ]+(?:and then |and |then )?",
        text,
        re.I,
    )
    if opened:
        text = text[opened.end() :]
    search = re.fullmatch(
        r"(?:search youtube for|search for|find) (.+?) (?:and then|and|then) play (?:it|the video)",
        text,
        re.I,
    )
    if search and (opened or "youtube" in text.lower()):
        text = "play " + search[1]
    match = re.fullmatch(
        r"(?:please )?(?:find and |search and )?(?:play|watch|show me|put on)"
        r"[,\s]+(?:(?:for )?me )?(.+)",
        text,
        re.I,
    )
    if not match:
        return None
    query = match[1]
    first = re.match(r"(?:on|from|in) youtube[,: ]+", query, re.I)
    if first:
        query = query[first.end() :]
    site = re.search(
        r"[,\s.]+(?:(?:on|from|using|in|via) )?(?:the )?youtube(?: app)?"
        r"(?: (?:on|in) (?:my )?(?:browser|desktop|pc))?$",
        query,
        re.I,
    )
    if site:
        query = query[: site.start()].strip(" ,.")
    query = re.sub(r"[,\s]+(?:please|for me)$", "", query, flags=re.I).strip(' "“”')
    trailer = re.search(r"\btrailer\b", query, re.I)
    if not query or re.search(r"\b(?:on|in|from) (?:spotify|netflix|prime video)\b", query, re.I):
        return None
    if not (site or opened or search or trailer or first):
        return None
    latest = bool(_LATEST.search(query) and trailer and _WARNER.search(query))
    return Request(query, latest)


def candidate(title: str, href: str, latest: bool) -> str | None:
    """Accept normal YouTube watch links in display order, never an outbound ad URL."""
    url = urlsplit(href)
    if url.netloc or url.scheme or url.path != "/watch" or not title.strip():
        return None
    ids = parse_qs(url.query).get("v", [])
    if len(ids) != 1 or not re.fullmatch(r"[\w-]{11}", ids[0], re.ASCII):
        return None
    if latest and (not re.search(r"\btrailer\b", title, re.I) or _SKIP.search(title)):
        return None
    return ids[0]


def select_result(request: Request, rows: list[list[str]]) -> tuple[int, str, str] | None:
    """Keep channel order. For a named trailer, rank matching verified uploads first."""
    named = not request.latest_trailer and bool(re.search(r"\btrailer\b", request.query, re.I))
    terms = re.sub(
        r"\b(?:the|a|an|of|to|for|movie|film|official|latest|newest|new|trailer|video)\b",
        " ",
        request.query.casefold(),
    )
    words = re.findall(r"\w+", terms.replace("'", "").replace("’", ""))
    best: tuple[int, str, str] | None = None
    best_score = -1
    for index, (title, href, info, verified) in enumerate(rows):
        video = candidate(title, href, request.latest_trailer or named)
        if not video or re.search(r"(?im)^(?:upcoming|premieres|scheduled for|live)\b", info):
            continue
        if not named:
            return index, video, title
        tokens = re.findall(r"\w+", title.casefold().replace("'", "").replace("’", ""))
        if not words or not (all(word in tokens for word in words) or "".join(words) in tokens):
            continue
        score = 2 * int(verified == "yes") + int(
            bool(re.search(r"\b(?:official|final)\b", title, re.I))
        )
        if score > best_score:
            best_score = score
            best = index, video, title
    return best


def _check(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise YouTubeError("Playback cancelled.")


def _select(page: Page, request: Request, cancelled: Callable[[], bool]) -> tuple[str, str]:
    latest = request.latest_trailer
    url = (
        f"{BASE}/channel/{CHANNEL}/videos?hl=en"
        if latest
        else f"{BASE}/results?search_query={quote_plus(request.query)}&hl=en"
    )
    page.goto(url, wait_until="commit", timeout=15000)
    selector = (
        'ytd-rich-item-renderer h3 a[href^="/watch?"], ytd-rich-item-renderer #video-title-link'
        if latest
        else 'ytd-video-renderer a#video-title[href^="/watch?"]'
    )
    deadline = time.monotonic() + 23
    scanned = 0
    while time.monotonic() < deadline:
        _check(cancelled)
        if not page.url.startswith(BASE + "/"):
            raise YouTubeError("YouTube needs your attention. Check the browser and retry.")
        if latest:
            canonical = page.locator('link[rel="canonical"]')
            if not canonical.count() or canonical.first.get_attribute("href") != (
                f"{BASE}/channel/{CHANNEL}"
            ):
                page.wait_for_timeout(200)
                continue
            selected = page.locator('[role="tab"][aria-selected=true]').all_inner_texts()
            if "Latest" not in selected:
                tab = page.get_by_role("tab", name="Latest", exact=True)
                if tab.count():
                    tab.first.click(timeout=2000)
                page.wait_for_timeout(250)
                continue
        cards = page.locator(selector)
        rows = cards.evaluate_all(
            """links => links.map(a => {
              const card = a.closest('ytd-rich-item-renderer,ytd-video-renderer');
              return [a.innerText.trim(), a.getAttribute('href') || '', card?.innerText || '',
                card?.querySelector('ytd-badge-supported-renderer [aria-label*=Verified]')
                  ? 'yes' : 'no'];
            })"""
        )
        selection = select_result(request, rows)
        if selection:
            index, video, title = selection
            _check(cancelled)
            link = cards.nth(index)
            if link.get_attribute("href") != rows[index][1]:
                page.wait_for_timeout(200)
                continue
            _check(cancelled)
            link.click(timeout=4000)
            return video, str(title)
        if rows and len(rows) > scanned:
            scanned = len(rows)
            if scanned >= (90 if latest else 30):
                break
            cards.last.scroll_into_view_if_needed(timeout=2000)
        page.wait_for_timeout(250)
    raise YouTubeError("No matching video verified. Check the title or YouTube access.")


_SAMPLE = """() => {
    const m = document.querySelector('#movie_player');
    const v = m?.querySelector('video.html5-main-video');
    if (!v || m.classList.contains('ad-showing') || m.classList.contains('ad-interrupting')
        || m.getVideoData?.()?.video_id !== new URL(location.href).searchParams.get('v'))
        return null;
    return {seconds:v.currentTime, paused:v.paused, playing:!v.paused && !v.ended
        && v.readyState >= 2 && m.getPlayerState?.() === 1};
}"""


def verify(page: Page, video: str, cancelled: Callable[[], bool], timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    previous: float | None = None
    retried = False
    while time.monotonic() < deadline:
        _check(cancelled)
        url = urlsplit(page.url)
        if (url.scheme, url.netloc, url.path) == ("https", "www.youtube.com", "/watch"):
            if parse_qs(url.query).get("v") != [video]:
                raise YouTubeError("The selected video changed. Playback stopped.")
            sample = page.evaluate(_SAMPLE)
            if sample and sample["playing"]:
                seconds = float(sample["seconds"])
                if previous is not None and seconds - previous >= 1:
                    _check(cancelled)
                    return
                if previous is None or seconds < previous:
                    previous = seconds
            else:
                previous = None
                if sample and sample["paused"] and not retried:
                    button = page.locator("#movie_player .ytp-play-button")
                    if button.is_visible():
                        _check(cancelled)
                        button.click(timeout=2000)
                        retried = True
        page.wait_for_timeout(300)
    raise YouTubeError("YouTube opened, but I couldn't verify playback of the selected video.")


class YouTubePlayer:
    """Keep the controlled window alive on Playwright's owning thread after the task."""

    def __init__(self, *, muted: bool = False) -> None:
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tycho-media")
        self._driver: Playwright | None = None
        self._browser: Browser | None = None
        self._page: Page | None = None
        self._muted = muted

    def play(
        self,
        request: Request,
        *,
        execute: bool,
        cancelled: Callable[[], bool],
        report: Callable[[str], None],
    ) -> str:
        _check(cancelled)
        if request.latest_trailer and not _WARNER.search(request.query):
            raise YouTubeError("Latest trailer lookup currently supports Warner Bros. only.")
        if not execute:
            label = "the latest Warner Bros. trailer" if request.latest_trailer else request.query
            return f"Preview: find {label} on YouTube and verify playback."
        return self._worker.submit(self._play, request, cancelled, report).result()

    def _play(
        self, request: Request, cancelled: Callable[[], bool], report: Callable[[str], None]
    ) -> str:
        from playwright.sync_api import Error, sync_playwright

        page = None
        verified = False
        try:
            _check(cancelled)
            minimize_hud(include_skydive=False)
            _check(cancelled)
            if not self._driver:
                self._driver = sync_playwright().start()
            if not self._browser or not self._browser.is_connected():
                path = (
                    find_chromium_browser()
                    or shutil.which("google-chrome")
                    or shutil.which("chromium")
                )
                self._browser = self._driver.chromium.launch(
                    executable_path=path,
                    headless=False,
                    chromium_sandbox=True,
                    args=["--mute-audio"] if self._muted else [],
                )
            _check(cancelled)
            previous = self._page
            page = self._browser.new_page(locale="en-US", no_viewport=True)
            self._page = page
            if previous and not previous.is_closed():
                previous.close()
            page.set_default_timeout(3500)
            _check(cancelled)
            report(
                "Checking Warner Bros. uploads…"
                if request.latest_trailer
                else "Searching YouTube for " + request.query[:120] + "…"
            )
            video, title = _select(page, request, cancelled)
            report("Checking playback of " + title[:150])
            verify(page, video, cancelled)
            verified = True
            return "Playing on YouTube: " + title[:150]
        except Error as exc:
            raise YouTubeError(
                "YouTube playback failed. Check your connection and Chrome or Chromium."
            ) from exc
        finally:
            if page and (not verified or cancelled()):
                with suppress(Error):
                    page.close()

    def pause(self) -> None:
        def pause_video() -> None:
            if self._page and not self._page.is_closed():
                from playwright.sync_api import Error

                with suppress(Error):
                    self._page.evaluate("document.querySelector('#movie_player video')?.pause()")

        if self._page:
            self._worker.submit(pause_video)

    def _close(self) -> None:
        if self._browser:
            from playwright.sync_api import Error

            with suppress(Error):
                self._browser.close()
        if self._driver:
            self._driver.stop()

    def close(self) -> None:
        self._worker.submit(self._close).result()
        self._worker.shutdown()
