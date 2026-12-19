# TYCHO — Agent Context & Handoff

## Project Overview
TYCHO is a split-node, voice-driven autonomous desktop and server agent:
- **Lenovo Core (optional, over a private link):** 24/7 Ubuntu server running Docker (`tycho-core` on `:8765`), Telegram bot gateway, HITL approval guardrails, SQLite FTS5 memory, and 08:00 IST Morning Digest.
- **ASUS Desktop Node (Windows 11, RTX 4050):** Local FastAPI/WebSocket HUD server (`127.0.0.1:8766`), DRACONIS HUD, `faster-whisper` STT, `edge-tts` + `av` + `sounddevice` TTS, `WakeWordDaemon` (`Hey Tycho` / `Ok Tycho` + `Ctrl+Space`), `DesktopAgent` (PowerShell, browser tabs, apps, files), and `VisionControlLoop` (`gemma4:e2b` + `pyautogui`).

## Hard Constraints (Do Not Break)
- **No `pygame`:** Incompatible with local Python 3.14; audio playback must use `av` (PyAV) + `sounddevice` in memory.
- **GPU / VRAM Budget:** Local Ollama `gemma4:e2b` must keep `think: False` and `num_ctx: 2048` to stay in RTX 4050 VRAM.
- **Cross-Platform CI:** GitHub Actions runs on `ubuntu-latest` (Python 3.11). Guard all Windows-only calls (`ctypes.windll`, `winsound`, `keyboard`) so Linux CI stays green.
- **Quality Gates:** Before any commit, all three must pass:
  - `ruff check src tests`
  - `mypy --strict src tests`
  - `pytest -v`

## Current Status
- **Completed:**
  - Phase 1: HITL + Morning Digest wiring (`src/tycho/server/lifecycle.py`, `main.py`) and hardened multi-stage `Dockerfile` / `docker-compose.yml`.
  - Phase 2: Windows always-on boot script (`scripts/install_autostart.ps1`) and `v0.1.0-alpha` tag.
  - Phase 3: `WakeWordDaemon` (`src/tycho/desktop/audio/wake.py`), global `Ctrl+Space` hotkey, and Win32 foreground focus (`src/tycho/desktop/launcher.py`).
  - Phase 4 (In Progress): `DesktopAgent` (`src/tycho/desktop/control/desktop_agent.py`), `terminal.py`, `browser.py`, and fast-path tab/app execution.
- **Active Focus / Next Steps:**
  1. Finalize reliable voice handoff: `"Hey Tycho"` -> beep -> `"Open GitHub"` (and inline `"Hey Tycho, open GitHub"`) executing locally without hitting offline Lenovo Core.
  2. Expand `DesktopAgent` multi-step PowerShell/file/browser workflows and verify `Esc` / voice (`"stop"` / `"abort"`) kill-switch.
  3. Run final overnight soak test on Lenovo Core and prepare `v1.0.0`.