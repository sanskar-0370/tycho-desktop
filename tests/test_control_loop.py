from __future__ import annotations

import time

from tycho.desktop.control.reflexes import KillSwitch
from tycho.desktop.control.vision_loop import (
    VisionControlLoop,
    extract_control_goal,
    is_desktop_control_trigger,
    is_voice_abort,
    normalized_to_screen,
    parse_vision_action,
)
from tycho.shared.config import TychoSettings


def test_triggers_and_action_parsing() -> None:
    assert is_desktop_control_trigger("automate open settings") is True
    assert extract_control_goal("automate open settings") == "open settings"
    assert is_voice_abort("STOP!") is True
    assert is_voice_abort("abort") is True

    px, py = normalized_to_screen(500, 1000, 1920, 1080)
    assert (px, py) == (960, 1079)

    parsed = parse_vision_action('```json\n{"action": "click", "x": 250, "y": 500}\n```')
    assert parsed["action"] == "click"
    assert parsed["x"] == 250.0


def test_vision_control_loop_dry_run_and_kill_switch() -> None:
    settings = TychoSettings(_env_file=None, telegram_allowed_user_ids="101")  # type: ignore[call-arg]
    ks = KillSwitch()
    steps = iter(
        [
            '{"action": "click", "x": 100, "y": 200, "reason": "focus input"}',
            '{"action": "done", "reason": "finished"}',
        ]
    )
    loop = VisionControlLoop(
        settings,
        ks,
        max_steps=4,
        step_delay_s=0.01,
        capture_fn=lambda: ("ZmFrZQ==", (1920, 1080)),
        infer_fn=lambda _goal, _img, _step: next(steps),
    )
    assert loop.start("open notepad", execute=False) is True
    deadline = time.time() + 2.0
    while loop.is_running and time.time() < deadline:
        time.sleep(0.01)

    assert len(loop.history) == 2
    assert "click" in loop.history[0]
    assert "Completed" in loop.history[1]

    # Verify kill-switch aborts immediately when triggered during inference
    def _infer_and_abort(_goal: str, _img: str, _step: int) -> str:
        ks.trigger()
        return '{"action": "click", "x": 10, "y": 10}'

    loop2 = VisionControlLoop(
        settings,
        ks,
        max_steps=4,
        step_delay_s=0.01,
        capture_fn=lambda: ("ZmFrZQ==", (1920, 1080)),
        infer_fn=_infer_and_abort,
    )
    assert loop2.start("should abort", execute=False) is True
    deadline = time.time() + 2.0
    while loop2.is_running and time.time() < deadline:
        time.sleep(0.01)

    assert any("Aborted" in entry for entry in loop2.history)
