"""Check exactly what Git will publish. Never print credentials or matching lines."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import PurePosixPath

PRIVATE = re.compile(
    r"(^|/)(?:\.env(?:[.~].*|rc)?|[^/]+\.env(?:\..*)?|credentials\.json|secrets(?:\.json|/.*)"
    r"|tycho_keys\.json|tycho_owner_voice\.npy|(?:data|hud_profile|\.venv)/.*"
    r"|[^/]+\.(?:db(?:-.*)?|sqlite.*|log(?:\..*)?|pem|key|pfx|p12|session.*))$",
    re.I,
)
TOKEN = re.compile(
    rb"\d{6,14}:[\w-]{30,55}|AIza[\w-]{35}|gh[pousr]_[a-zA-Z0-9]{30,}|github_pat_\w{20,}"
    rb"|sk-[\w-]{22,}|AKIA[A-Z0-9]{16}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    rb"|https?://[^/\s:@]+:[^/\s@]+@"
)
EMPTY_FIELDS = {b"TELEGRAM_BOT_TOKEN", b"TELEGRAM_ALLOWED_USER_IDS", b"GEMINI_API_KEY"}


def check(path: str, content: bytes) -> str | None:
    if path != ".env.example" and PRIVATE.search(path):
        return "private file"
    if TOKEN.search(content):
        return "possible credential"
    if PurePosixPath(path).name == ".env.example":
        empty = set()
        for line in content.decode("utf-8-sig").encode().splitlines():
            if not line.strip() or line.lstrip().startswith(b"#"):
                continue
            name, sep, value = line.partition(b"=")
            if not sep or not re.fullmatch(rb"[A-Z0-9_]+", name.strip()):
                return "invalid template assignment"
            key = name.strip()
            if key in EMPTY_FIELDS or key.endswith((b"_KEY", b"_TOKEN", b"_PASSWORD", b"_SECRET")):
                if value.strip():
                    return "nonempty credential or user ID"
                empty.add(key)
        if not EMPTY_FIELDS.issubset(empty):
            return "missing blank fields"
    return None


def main() -> int:
    rows = subprocess.check_output(["git", "ls-files", "--stage", "-z"]).split(b"\0")
    errors = 0
    with subprocess.Popen(
        ["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as git:
        assert git.stdin and git.stdout
        for row in filter(None, rows):
            meta, filename = row.split(b"\t", 1)
            mode, oid, stage = meta.split()
            if stage != b"0" or mode not in (b"100644", b"100755"):
                raise SystemExit("Only resolved, regular files can be published")
            git.stdin.write(oid + b"\n")
            git.stdin.flush()
            _, kind, size = git.stdout.readline().split()
            if kind != b"blob":
                raise SystemExit("Unexpected Git object")
            data = git.stdout.read(int(size))
            if git.stdout.read(1) != b"\n":
                raise SystemExit("Incomplete Git object")
            path = filename.decode("utf-8")
            reason = check(path, data)
            if reason:
                print(f"Blocked {path!r} ({reason})", file=sys.stderr)
                errors += 1
        git.stdin.close()
    if git.returncode or errors:
        return 1
    print(f"Checked {len(rows) - 1} indexed files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
