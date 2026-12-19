from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from tycho.shared.config import TychoSettings
from tycho.shared.models import AgentEvent, BrainTarget, EventType, NodeSource
from tycho.shared.router import ModelRouter

ROOT = Path(__file__).resolve().parents[1]


def test_public_defaults_use_loopback_and_no_credentials() -> None:
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    fields = dict(line.split("=", 1) for line in template.splitlines() if "=" in line)
    assert not fields["TELEGRAM_BOT_TOKEN"]
    assert not fields["TELEGRAM_ALLOWED_USER_IDS"]
    assert not fields["GEMINI_API_KEY"]
    assert fields["OLLAMA_BASE_URL"] == "http://127.0.0.1:11434"
    assert fields["TYCHO_CORE_URL"] == "http://127.0.0.1:8765"
    assert TychoSettings.model_fields["tycho_core_bind"].default == "127.0.0.1"


def test_index_scanner_blocks_staged_secrets_even_after_worktree_fix(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    def scan() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts/check_secrets.py")],
            cwd=tmp_path,
            text=True,
            capture_output=True,
        )

    git("init")
    (tmp_path / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
    template = tmp_path / ".env.example"
    template.write_bytes((ROOT / ".env.example").read_bytes())
    private = tmp_path / ".env.local"
    private.write_text("private")
    git("add", "-A")
    git("check-ignore", ".env.local", ".env")
    assert scan().returncode == 0
    sample = "123456789:" + "X" * 35
    notes = tmp_path / "notes.txt"
    notes.write_text(sample)
    git("add", "notes.txt")
    notes.write_text("safe")
    result = scan()
    assert result.returncode and "notes.txt" in result.stderr
    assert sample not in result.stderr + result.stdout
    git("add", "notes.txt")
    template.write_bytes(template.read_bytes().replace(b"USER_IDS=", b"USER_IDS=123"))
    git("add", ".env.example")
    assert "nonempty credential" in scan().stderr
    git("add", "--force", ".env.local")
    assert "private file" in scan().stderr


async def test_gemini_key_stays_out_of_url_and_log(caplog: pytest.LogCaptureFixture) -> None:
    settings = TychoSettings(
        _env_file=None,  # type: ignore[call-arg]
        gemini_api_key="sample-value",
    )
    requests: list[httpx.Request] = []

    def failed(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(403)

    event = AgentEvent(
        source=NodeSource.TELEGRAM,
        event_type=EventType.USER_MESSAGE,
        user_id="1",
        text="hello",
        brain=BrainTarget.GEMINI,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(failed)) as client:
        await ModelRouter(settings, client=client).generate(event, history=[])
    assert requests[0].headers["x-goog-api-key"] == "sample-value"
    assert "sample-value" not in str(requests[0].url)
    assert "sample-value" not in repr(settings)
    assert "sample-value" not in caplog.text
