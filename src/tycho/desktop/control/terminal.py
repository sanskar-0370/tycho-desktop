from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

_DESTRUCTIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bremove-item\b.*-recurse", re.IGNORECASE),
    re.compile(r"\brm\s+-[rf]{1,2}\b", re.IGNORECASE),
    re.compile(r"\bdel\s+/[sqf]", re.IGNORECASE),
    re.compile(r"\bformat-volume\b|\bdiskpart\b", re.IGNORECASE),
    re.compile(r"\bshutdown\b|\brestart-computer\b|\bstop-computer\b", re.IGNORECASE),
)


def is_destructive_command(command: str) -> bool:
    return any(pat.search(command) for pat in _DESTRUCTIVE_PATTERNS)


def run_powershell(
    command: str,
    *,
    cwd: str | None = None,
    timeout_s: float = 30.0,
    allow_destructive: bool = False,
) -> dict[str, Any]:
    cmd = command.strip()
    if not cmd:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": "Empty command."}
    if not allow_destructive and is_destructive_command(cmd):
        return {
            "ok": False,
            "returncode": -1,
            "stdout": "",
            "stderr": "Blocked destructive command. Confirm explicitly to run.",
            "blocked": True,
        }

    work_dir = Path(cwd) if cwd else Path.cwd()
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip()[:2500],
            "stderr": proc.stderr.strip()[:1200],
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "returncode": -1,
            "stdout": "",
            "stderr": f"Command timed out after {timeout_s}s.",
        }
    except Exception as exc:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(exc)}


def read_text_file(path: str, max_chars: int = 4000) -> dict[str, Any]:
    target = Path(path).expanduser()
    if not target.is_file():
        return {"ok": False, "error": f"File not found: {target}"}
    try:
        with target.open(encoding="utf-8", errors="replace") as stream:
            content = stream.read(max_chars)
        return {"ok": True, "path": str(target), "content": content[:max_chars]}
    except TimeoutError:
        raise
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def write_text_file(path: str, content: str) -> dict[str, Any]:
    target = Path(path).expanduser()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"ok": True, "path": str(target), "bytes": len(content.encode("utf-8"))}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
