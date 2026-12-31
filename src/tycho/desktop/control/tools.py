"""Policy shared by parsed workflows and the desktop model's tool calls."""

from __future__ import annotations

import time
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from tycho.desktop.control.browser import APP_ALIASES, URL_SHORTCUTS
from tycho.desktop.control.workflows import PRIVATE, Step, location, routine_step

Arguments = dict[str, Any]
Approve = Callable[[str, Arguments], bool]


@dataclass(frozen=True)
class Tool:
    effect: Literal["read", "interactive", "write", "shell"]
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    seconds: float = 30

    def validate(self, args: Arguments) -> None:
        if (
            set(args).difference(self.required, self.optional)
            or not set(self.required) <= args.keys()
        ):
            raise ValueError("Missing or unexpected tool arguments.")
        for key, value in args.items():
            if key in ("args", "urls"):
                if not isinstance(value, list) or len(value) > 8 or (key == "urls" and not value):
                    raise ValueError("Expected a list of up to eight items.")
                values = value
            else:
                values = [value]
            if any(
                not isinstance(v, str)
                or "\x00" in v
                or len(v) > 32768
                or (key != "content" and not v.strip())
                for v in values
            ):
                raise ValueError("Invalid tool argument.")

    def verified(self, result: Arguments) -> bool:
        if result.get("ok") is not True or result.get("blocked") or result.get("error"):
            return False
        return self.effect != "shell" or result.get("returncode", 0) == 0


TOOLS = {
    "open_tabs": Tool("interactive", ("urls",)),
    "focus_window": Tool("interactive", ("title",)),
    "launch_app": Tool("interactive", ("app",), ("args",)),
    "read_file": Tool("read", ("path",), seconds=10),
    "write_file": Tool("write", ("path", "content")),
    "run_powershell": Tool("shell", ("command",), ("cwd",), seconds=35),
}


def needs_review(tool: str, args: Arguments, hands_free: bool) -> bool:
    if tool == "focus_window":
        return False
    if hands_free and tool == "launch_app" and not args.get("args"):
        return args["app"].lower() not in APP_ALIASES
    if hands_free and tool == "open_tabs":
        return not all(url.lower() in URL_SHORTCUTS for url in args["urls"])
    return True


def review_step(step: Step, hands_free: bool) -> bool:
    if step.kind in {
        "find",
        "yesterday",
        "switch to",
        "focus",
        "tab",
        "launch",
        "minimize",
        "maximize",
        "restore",
        "arrange",
    }:
        return False
    return not (hands_free and routine_step(step))


def _identity(path: str) -> tuple[Path, int, int, int] | tuple[Path]:
    if path.startswith(("//", "\\\\")):
        raise ValueError("Use a local path.")
    source = Path(path).expanduser()
    target = source.resolve()
    if (
        PRIVATE.search(str(target))
        or source.is_symlink()
        or getattr(source, "is_junction", lambda: False)()
    ):
        raise ValueError("Protected or linked path.")
    try:
        info = target.stat()
    except FileNotFoundError:
        return (target,)
    return target, info.st_dev, info.st_ino, info.st_mtime_ns


def authorize(
    tool: str, args: Arguments, approve: Approve | None, cancelled: Callable[[], bool]
) -> bool:
    if not approve or cancelled():
        return False
    original = deepcopy(args)

    def identity() -> tuple[Path, int, int, int] | tuple[Path] | None:
        if tool in ("read_file", "write_file"):
            return _identity(args["path"])
        if tool in ("rename", "move", "copy", "organize", "open file", "open document"):
            return _identity(str(location(args["target"], Path.home())))
        return None

    before = identity()
    start = time.monotonic()
    if not approve(tool, args) or cancelled() or args != original or time.monotonic() - start >= 90:
        return False
    return before == identity()


def invoke(spec: Tool, run: Callable[[], Arguments], cancelled: Callable[[], bool]) -> Arguments:
    """A synchronous OS call retains ownership until it returns, even after timeout."""
    for attempt in range(2):
        if cancelled():
            raise ValueError("Stopped.")
        start = time.monotonic()
        try:
            result = run()
            if time.monotonic() - start >= spec.seconds:
                raise TimeoutError
        except TimeoutError:
            if spec.effect == "read" and attempt == 0:
                continue
            raise ValueError("Tool timed out. Check the result before trying again.") from None
        if cancelled():
            raise ValueError("Stopped.")
        if not spec.verified(result):
            raise ValueError("Tool failed. Check the result before trying again.")
        return result
    raise AssertionError("Unreachable")
