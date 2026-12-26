# Skydive and verified YouTube playback

## Start here

Double-click **Skydive**, press **Ctrl + Space** for the native capsule or open Tycho's dashboard. The [Skydive web app](http://127.0.0.1:8766/skydive) is available while Tycho Desktop is running.

Skydive stays open after each result, error or cancellation. Silence ends the brief follow-up recording. Type again, choose **Speak**, or press **Ctrl + Space** when the capsule is idle. **Stop** and **Esc** interrupt a task without closing the session.

Click **×**, or say or type **“End this session”** or **“Close Skydive”**. The shared session ends across the capsule and Skydive popups. Tycho keeps running in the background. With voice wake enabled, the close phrase works while idle without a wake word. If a browser blocks closing a manually opened tab, the page disconnects and offers **Start a new session**.

For an existing checkout, exit Tycho and update the desktop dependencies in PowerShell from the project folder.

~~~powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[desktop]"
.\scripts\install_autostart.ps1
~~~

This creates the desktop shortcuts and starts the listener at sign-in. Use an installed Chrome or Edge browser. If no compatible browser is installed, run `python -m playwright install chromium` inside the environment. On a graphical Linux desktop, use Chromium and `python -m tycho.desktop.main --background`, then open the local web app. Windows shortcuts and Windows UI Automation require Windows. The optional Ubuntu Core does not control another PC's browser.

The optional Chromium toolbar launcher lives in [skydive](../skydive). In Chrome or Edge's extensions manager, select **Load unpacked** in developer mode and pick that directory. Click its toolbar icon while Tycho is running. It opens the local client without requesting site access, tab reading or page injection.

## Test the command

For a specific film, try **“Play Doomsday trailer on YouTube”** or **“Hey Tycho, could you play the Doomsday trailer, please?”** Tycho checks the title, skips reactions and concept trailers, and prefers matching uploads from verified channels. If you omit the platform for a trailer, Tycho uses YouTube. If a playback command is unclear, it asks for the missing details locally.

1. In Tycho, type **Play the latest trailer uploaded by Warner Bros. on YouTube** and press Enter.
2. Watch the dedicated browser open the [official channel](https://www.youtube.com/channel/UCjmJDM5pRKbUlVIzDYYWb6g/videos) in Latest order. Tycho selects the first matching trailer, including official teaser trailers. It skips announcements such as “Trailer Tomorrow.”
3. Wait for the video to advance. A results page, paused player or advertisement cannot count as success. Expect **Playing on YouTube** and the selected title, with zero terminal or Tycho permission prompts. Use **Stop** to pause playback or cancel a pending task.
4. Repeat in Skydive with **Play the latest Warner Bros. trailer on YouTube**. Use **Speak** or the text box. Both commands should select the same upload while the channel is unchanged.

For live verification, use the two commands below in the activated environment. Each runs on a temporary loopback port, opens a muted browser, checks progress after completion and closes its own windows. These tests require internet access and a graphical desktop.

~~~powershell
python scripts/check_youtube.py --hud
python scripts/check_youtube.py
python scripts/check_youtube.py --doomsday
python scripts/check_youtube.py --doomsday --hud
~~~

The checks disable hands-free mode and fail if a review, planner, PowerShell or Core call occurs. They exercise typed commands. The ordinary test suite supplies a simulated transcript for the microphone path.

## Why it stopped before

The old local “play” parser recognized Spotify. “Search YouTube for…” only opened results, and “play … on YouTube” could miss the local agent entirely. Other phrasings could reach the planner, which asks for approval for each distinct PowerShell proposal. Launching a browser did not prove a video played. The earlier exact shell proposals could not be verified.

## One shared control path

- The native capsule sends text to the bridge directly. The HUD and Skydive use the same origin-checked WebSocket at `/ws?live=1`. The web clients send `{"type":"command","text":"Play the latest Warner Bros. trailer on YouTube"}` or `{"type":"listen_once"}`. They receive progress and final replies. Stop sends `{"type":"abort"}`.
- [bridge.py](../src/tycho/desktop/bridge.py) queues the request. [DesktopAgent](../src/tycho/desktop/control/desktop_agent.py) dispatches it to [youtube.py](../src/tycho/desktop/control/youtube.py) before planning. The player owns a separate Chromium window on one worker thread. It checks the URL, player video ID, ad flags and advancing playback time. The result appears silently to avoid talking over the video.
- Ordinary “Play … on YouTube” searches select the first regular video result. The newest-trailer rule is specific to Warner Bros. and scans roughly 90 recent uploads at most. A changed layout, unavailable upload, consent screen, sign-in requirement or network failure may prevent playback. Tycho reports an error instead of trying shell commands. The browser uses a separate profile.
- Keyboard, mouse, file, app and browser controls share the same permissions, stop signal and queue across clients. Routine actions use the existing hands-free policy. Sensitive actions such as arbitrary shell commands still require review.
