"""A visible, agent-owned Chromium session. Never attach to a personal profile."""

from __future__ import annotations

import re
import shutil
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import TYPE_CHECKING
from urllib.parse import quote_plus, urlsplit

from tycho.desktop.control.apps import resolve
from tycho.desktop.control.workflows import Step
from tycho.desktop.launcher import find_chromium_browser

if TYPE_CHECKING:
    from playwright.sync_api import Browser, Locator, Page, Playwright


def destination(step: Step) -> str:
    if step.kind == "search":
        return "https://www.google.com/search?q=" + quote_plus(step.value)
    if step.kind == "youtube":
        return "https://www.youtube.com/results?search_query=" + quote_plus(step.value)
    parsed = urlsplit(step.subject)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or "\\" in step.subject
        or any(c.isspace() for c in step.subject)
    ):
        raise ValueError("Choose an HTTP or HTTPS page without credentials.")
    return step.subject


def _check(stop: Callable[[], bool]) -> None:
    if stop():
        raise ValueError("Browser action cancelled.")


def _wait(
    ready: Callable[[], bool], stop: Callable[[], bool], message: str, seconds: float = 4
) -> None:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        _check(stop)
        if ready():
            return
        time.sleep(0.09)
    raise ValueError(message)


def _locate(page: Page, step: Step, stop: Callable[[], bool]) -> Locator:
    name = re.compile(r"^\s*" + re.escape(step.subject) + r"\s*$", re.I)
    if step.kind == "web_fill":
        control = (
            page.get_by_label(name)
            .or_(page.get_by_placeholder(name))
            .or_(page.get_by_role("textbox", name=name))
            .or_(page.get_by_role("searchbox", name=name))
        )
    else:
        button = page.get_by_role("button", name=name)
        link = page.get_by_role("link", name=name)
        control = {
            "link": link,
            "button": button,
            "icon": button,
            "menu item": page.get_by_role("menuitem", name=name),
        }.get(step.value, button.or_(link))
    control = control.filter(visible=True)
    _wait(lambda: control.count() > 0, stop, "No matching visible browser control.")
    if control.count() != 1 or not control.is_enabled():
        raise ValueError("Browser control is ambiguous or disabled.")
    return control


def _state(page: Page) -> object:
    # Compare observations locally. Never feed page content into a command parser.
    return page.evaluate("""() => [location.href, document.title,
        document.body.innerText.slice(0, 16000),
        [...document.querySelectorAll('[aria-expanded],[aria-pressed],[aria-selected]')]
        .slice(0,100).map(e => [e.ariaExpanded,e.ariaPressed,e.ariaSelected])]""")


class LiveBrowser:
    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tycho-browser")
        self._driver: Playwright | None = None
        self._browser: Browser | None = None
        self._page: Page | None = None
        self._flavor = ""

    def _open(self, flavor: str) -> Page:
        if not self._driver:
            from playwright.sync_api import sync_playwright

            self._driver = sync_playwright().start()
        if self._browser and self._browser.is_connected() and flavor and flavor != self._flavor:
            self._browser.close()
        if not self._browser or not self._browser.is_connected():
            path = (
                find_chromium_browser() or shutil.which("google-chrome") or shutil.which("chromium")
            )
            if flavor and sys.platform == "win32":
                app = resolve(flavor, "msedge" if flavor == "edge" else "chrome", args=True)
                path = app.target
            elif flavor:
                path = shutil.which("microsoft-edge" if flavor == "edge" else "google-chrome")
                if not path:
                    raise ValueError(f"Could not find {flavor}.")
            self._browser = self._driver.chromium.launch(
                executable_path=path, headless=False, chromium_sandbox=True
            )
            self._flavor = flavor
            self._page = None
        if not self._page or self._page.is_closed():
            self._page = self._browser.new_page(no_viewport=True)
            self._page.set_default_timeout(3000)
        return self._page

    def execute(
        self, step: Step, stop: Callable[[], bool], review: Callable[[str], bool] | None = None
    ) -> str:
        _check(stop)
        from playwright.sync_api import Error

        try:
            return self._pool.submit(self._act, step, stop, review).result()
        except Error as exc:
            raise ValueError(
                "Browser step failed. Check the page or browser installation."
            ) from exc

    def _act(
        self, step: Step, stop: Callable[[], bool], review: Callable[[str], bool] | None
    ) -> str:
        _check(stop)
        if step.kind in {"website", "search", "youtube"}:
            url = destination(step)
            flavor = (step.value if step.kind == "website" else step.subject).lower()
            page = self._open(flavor if flavor in {"chrome", "edge"} else "")
            page.bring_to_front()
            _check(stop)
            response = page.goto(url, wait_until="commit", timeout=12000)
            if not response or not response.ok:
                raise ValueError("Navigation did not return a successful response.")
            _wait(
                lambda: page.locator("body").is_visible(),
                stop,
                "The browser did not display the requested page.",
                10,
            )
            return f"Loaded {urlsplit(page.url).hostname}."

        if not self._page or self._page.is_closed():
            raise ValueError("Open a page in Tycho first.")
        page = self._page
        page.bring_to_front()
        _check(stop)
        if step.kind == "web_verify":
            text = page.get_by_text(step.subject, exact=False).filter(visible=True)
            _wait(lambda: text.count() > 0, stop, "Expected text did not appear.")
            return "Verified visible text."
        if step.kind == "web_scroll":
            before = page.evaluate("window.scrollY")
            page.mouse.wheel(0, 610 if step.subject == "down" else -610)
            _wait(
                lambda: page.evaluate("window.scrollY") != before,
                stop,
                "Scroll position did not change.",
            )
            return "Verified scroll position."
        if step.kind == "web_history":
            method = {"back": page.go_back, "forward": page.go_forward}.get(
                step.subject, page.reload
            )
            before = page.url
            result = method(wait_until="domcontentloaded", timeout=8000)
            if (result and not result.ok) or (not result and page.url == before):
                raise ValueError("Browser navigation did not complete.")
            return "Verified navigation."
        if step.kind not in {"web_invoke", "web_fill"}:
            raise ValueError("Unsupported browser action.")
        before_url = page.url
        control = _locate(page, step, stop)
        if page.url != before_url:
            raise ValueError("The page changed before input.")
        # Pin the actual element. A locator alone can silently retarget a replacement.
        element = control.element_handle()
        try:
            if review:
                if not review(urlsplit(before_url).netloc):
                    raise PermissionError("Action declined or approval expired.")
                _check(stop)
                if page.url != before_url or not control.evaluate(
                    "(current, approved) => current === approved", element
                ):
                    raise ValueError("Page or target changed during review.")
                page.bring_to_front()
            if step.kind == "web_fill":
                if element.evaluate("""el => el.type === 'password' ||
                    /password|one-time-code|cc-/.test(el.autocomplete || '')"""):
                    raise ValueError("Protected field. Enter the value yourself.")
                _check(stop)
                element.fill(step.value)
                if element.input_value() != step.value:
                    raise ValueError("Field value did not match.")
                return "Verified browser field."
            before_state = _state(page)
            count = len(page.context.pages)
            _check(stop)
            element.click()
        finally:
            element.dispose()
        _wait(
            lambda: len(page.context.pages) > count or _state(page) != before_state,
            stop,
            "Click sent once, but no page change was observed.",
        )
        if len(page.context.pages) > count:
            self._page = page.context.pages[-1]
            self._page.bring_to_front()
        return "Verified page change."

    def _close(self) -> None:
        if self._browser:
            from playwright.sync_api import Error

            with suppress(Error):
                self._browser.close()
        if self._driver:
            self._driver.stop()

    def close(self) -> None:
        try:
            self._pool.submit(self._close).result()
        finally:
            self._pool.shutdown()
