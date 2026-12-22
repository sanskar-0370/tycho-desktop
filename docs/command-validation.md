# Command branch · Validation record

Windows 11, Python 3.14, one physical display. This is a point-in-time engineering check. Repeat the tests after changing the model, UI, audio devices or input permissions.

## Exercised on the laptop

| Test | Observed outcome |
| --- | --- |
| Installation | Both independently based checkouts passed the three required gates with 91 tests. The public environment installed the desktop, server and developer extras. |
| Native hotkeys | Both chords registered. A second registration attempt reported conflicts. Synthesized Windows keyboard input fired each callback. Shutdown unregistered both. The desktop callback was instrumented to avoid disrupting the live desktop. |
| Escape | In a disposable window, both the virtual-key-only and physical-style scan-code events reached the stop callback in about 5–7 ms. This measures notification, not how long an external application takes to stop. |
| Capsule | The real window centered at the top, accepted typed Open GitHub, sent the submission callback, returned focus and dismissed on cancellation. The screenshot in the README came from this window. |
| Application control | Two temporary Tk windows were arranged, focused and minimized. A real pointer click and keyboard input wrote hello inside the disposable editor. The test checked foreground and target handles before typing. |
| Browser | An isolated Chromium profile with accessibility enabled filled City, read back the expected value, invoked Save, verified the page changed and selected the previous tab. No external form was submitted. |
| OCR | Windows recognized the generated image text Tycho reads 742 in memory. |
| Voice | Local Kokoro audio passed through the real Whisper recognizer. It recognized Hey Tycho, Open GitHub, inline Okay Tyco plus Open GitHub and Stop the current task. No live microphone was used for those measurements. |
| Existing dashboard | The headless browser test exercised six startup stages, four workspaces, eleven states, privacy, previews, quick keys, resize, docking, persistence, reduced motion and five viewport sizes. |

## Measured samples

A standalone capsule probe after the focus fix measured about 153 ms from invocation to Tk readiness and an 18.1 MiB process memory increase. The visible animation used about 4.7% of one logical CPU during one one-second sample. This excludes the model, voice stack and full HUD. These figures do not measure long-term background use. Whisper took about 4.1 seconds for the first synthetic sample, then 1.8 to 2.5 seconds per sample on the warm CPU path. Timings include inference and exclude speaking time.

## Controlled checks

Temporary files exercised creation, move, rename, copy, organization, search and collision handling. Test doubles isolated microphone handoff, approval rejection, cancellation during inference, browser opening, the screen loop and Core disconnection. Synthetic monitor rectangles included negative origins and several scaling factors. Direct app launches, a live on-screen Gemma goal, physical multi-monitor movement, your own microphone, Spotify playlist playback, a fresh sign-in, live Telegram, Docker and the Lenovo overnight soak remain manual checks for this branch.

## Repeat the checks

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[desktop,server,dev]"
python scripts/check_secrets.py
ruff check src tests
mypy --strict src tests
pytest -v
python -m pip install playwright
python scripts/check_hud.py
```

For a manual check, use a disposable file and browser form. Confirm that denying the first action leaves the target unchanged. Try stopping after the first step of a two-step plan and check both the timeline and the actual target. Close Tycho using Settings, then confirm the keys are available to other programs.
