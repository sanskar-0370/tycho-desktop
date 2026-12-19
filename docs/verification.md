# Tycho verification · 12 December 2026

The ASUS desktop runs locally on Windows. The checks below distinguish actions performed on the laptop from isolated tests and code inspection. The [startup guide](draconis.md) covers everyday use.

## Voice and command completion

| Request | What was verified |
| --- | --- |
| Wake word, chime, then command | Synthesized “Hey Tyco” followed by “Open GitHub” passed through Whisper, the wake daemon and DesktopAgent. The dry run produced one GitHub URL and zero Core calls. |
| One continuous command | Synthesized “Okay Tyco, open GitHub” produced the same single local action, skipped the greeting and did not request another recording. Tests also cover “Hey Tycho” and punctuation. |
| New voice and cue | Local Kokoro speech loaded on the CPU. The three rendered replies “Ready”, “Yes?” and “Listening” each lasted under a second. A 0.4 second rising chord replaced the old beeps. Speech and the cue use PyAV and sounddevice in memory. |
| Result confirmation and continued listening | A test sent two commands after one wake, checked the spoken results in order, then supplied silence. There is a five-second window to begin the next request. The fast app and website paths report the launch or browser handoff, without claiming the page finished loading. |
| Spotify | The signed-in desktop app did not show a monthly track ranking. With the user's approval, Tycho selected the first song on Spotify's On Repeat, verified the matching title and playback state twice, then paused it. The first cold start exposed a player readiness issue. Tycho now reacquires the player during startup. Automated tests cover document replacement and cancellation. |
| PowerShell, files, apps and browser | Local Gemma produced a PowerShell step in preview mode. The reviewed four-step test wrote and read a temporary file and simulated shell and browser actions. The tests reject a reported success if a compound task ends at opening the app. |
| Screen and input control | Tests cover action parsing, coordinate handling, a simulated screen workflow and denial before capture or input. Real app layouts and model predictions still affect results. |
| Stop and privacy | The Escape callback and “stop” and “abort” transcripts interrupted a simulated inference before its tool could run. Tests cover clearing the queue, declining permissions, cancellation after approval, and pausing microphone, screen and camera access. A finished action cannot be undone by Stop. |

## Desktop and interface

| Request | What was verified |
| --- | --- |
| Always-on startup | Checked both Windows shortcuts and started the listener from the sign-in shortcut. One service listened on the loopback address. Microphone readiness, Ctrl + Space registration, local speech and Whisper were confirmed. Closing the window leaves the background service running. Settings → Exit Tycho shuts it down. |
| Full-screen launch | The desktop shortcut opened a full-screen app window. Restoring from a minimized, windowed HUD used the full display in three repeated cycles. The wake phrase and global hotkey share this handler. F11 exits full screen. |
| Design system and eye | Reviewed the live HUD, shared typography, palette, controls, focus rings and transitions. The browser check drove all eleven eye states with isolated events. The eye uses locally rendered Canvas layers with activity-dependent motion, cached artwork and hidden-window suspension. |
| Genesis | Observed all six stages in the browser. The timeline is configured for 3.5 seconds, with skip and reduced motion. Device, memory and service details come from telemetry. The live panel showed Ollama installed and Lenovo offline. |
| Workspaces | The browser check used keyboard navigation and confirmed Full, Stream, Core and Focus against the local backend. The indicator follows acknowledged state. |
| Panels and console | Browser checks covered collapse, keyboard resizing, dragging, floating, docking, persisted layout, quick-key creation, typed commands, privacy and five viewport sizes. The HUD includes resources, connection health, timeline, process tools, memory search, active task, queue, settings and approval prompts. Native window movement uses Windows. |
| Constraints and quality | No pygame dependency. Inspected the chat, agent, screen and vision calls for disabled reasoning and a 2,048-token context. Ruff and strict mypy passed. All 70 tests passed on Windows. The Linux Python 3.11 mypy check, JavaScript syntax checks, voice file checksums and dependency checks passed. |

## Remaining verification

- The Lenovo node was offline in Tailscale and unreachable from the desktop. The Docker service, shared memory, Telegram delivery, 08:00 IST digest and overnight soak still need a live server check. Local server tests passed. No 1.0 release was published.
- The voice inputs were synthesized. This audit did not test the user's own pronunciation, room noise or a fresh Windows sign-in. The microphone opened and the sign-in shortcut was exercised manually.
- Linux was checked through static typing. A fresh Ubuntu CI run was outside this local check. Desktop automation has a bounded set of tools and still requires approval for sensitive actions.
