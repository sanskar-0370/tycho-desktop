from __future__ import annotations

import httpx

from tycho.desktop.vision.camera import PrivacyGazeTracker, compute_normalized_gaze
from tycho.desktop.vision.screen import analyze_screen, is_screen_vision_trigger
from tycho.shared.config import TychoSettings


def test_screen_vision_triggers_and_gaze_math() -> None:
    assert is_screen_vision_trigger("Hey Tycho, look at my screen") is True
    assert is_screen_vision_trigger("What's on my screen?") is True
    assert is_screen_vision_trigger("open spotify") is False

    yaw, pitch = compute_normalized_gaze((270, 190, 100, 100), 640, 480)
    assert yaw == 0.0
    assert pitch == 0.0

    tracker = PrivacyGazeTracker()
    assert tracker.is_running is False
    assert tracker.get_gaze()["enabled"] is False


async def test_analyze_screen_calls_ollama_multimodal() -> None:
    def _mock_ollama(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": "You have VS Code open on Windows."}},
        )

    settings = TychoSettings(
        _env_file=None,  # type: ignore[call-arg]
        ollama_base_url="http://127.0.0.1:11434",
        ollama_default_model="gemma4:e2b",
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(_mock_ollama))
    reply = await analyze_screen(settings, image_b64="ZmFrZQ==", client=client)
    assert "VS Code" in reply
