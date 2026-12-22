# TYCHO / Draconis implementation plan

The ASUS node owns voice, local actions, HUD state and the control loops. Lenovo
owns the event queue, shared FTS5 history, Telegram approvals and daily digest.
The desktop can operate without Lenovo. Existing command messages and the
server's model context budget stay compatible.

| Order | Dependency and scope | Acceptance check |
| --- | --- | --- |
| P0 | Inspect desktop, gateway, Docker and CI. Keep Python 3.11–3.14, FastAPI, vanilla JS and current audio stack. | No new runtime downloads. The HUD can load without a CDN. |
| P1 | Establish service state, user-scoped memory, local WebSocket boundary, mode acknowledgements and resource sampling. | Missing probes display as unknown or unavailable. Slow remote status never gates local commands. One sampler per service serves all windows. |
| P2 | Connect voice, background agent workers, controls, privacy and cancellation to P1. | Both wake forms dispatch once. Agent progress and outcomes are distinct. Stop stays available during inference. Sensor capture can be suspended. |
| P3 | Build the instrument shell, eye, six-stage Genesis and accessible controls against those events. | Skippable 3.5 s startup, reduced motion, four acknowledged workspaces, no invented activity. Preserve core variants, themes, shortcuts, timer, memory and process tools. |
| P4 | Add panel docking, resizing, responsive layouts, reconnect and render budgets. | Persist geometry locally, recover on small screens, pause hidden rendering. Browser window movement stays with the native frame. |
| P5 | Exercise the protocol, worker outcomes, real SQLite store, browser interactions and Python gates. | Dry runs avoid launching desktop actions. Check offline behavior and layout at multiple sizes. Distinguish simulated inputs from live hardware tests. |

## Using Tycho on Windows

Sign in to Windows and keep the computer awake. The optional startup shortcut runs Tycho
in the background. Double-click **Tycho** on the desktop to start it manually
or reopen the HUD. The desktop shortcut, wake word and **Ctrl + Shift + Space** bring Tycho
to full screen. Press **F11** to leave full screen. Closing the HUD keeps the
listener available.

- Say **Hey Tyco** or **Okay Tyco**, wait for a short reply and the
  chime, then say **Open GitHub**. **Ctrl + Space** opens the command capsule and starts listening.
- For a single utterance, say **Hey Tyco, open GitHub and YouTube**. Tycho
  skips the greeting and uses the command it already heard.
- After a spoken result, start your next command within five seconds.
  Silence, **That's all** or **Stop listening** returns Tycho to standby.
  Follow-up listening uses the microphone even if spoken replies are muted.
- Say **Open Spotify and play my most played song**. Tycho looks for the first
  entry under **Top tracks this month** in the signed-in English Windows app.
  If the ranking is missing, it uses track one on Spotify's **On Repeat** and
  names that playlist in the reply. It checks both the song title and playback
  state. The selection reflects recent listening.
- Say **Task, list the folders in Downloads** for a local model-assisted task.
  Review PowerShell and file operations before allowing them. **Automate**
  requests screen and input control for a goal. Stay present while it runs.
- Press **Esc** or say **stop** during a task to cancel further steps. An
  action already sent to an application may still complete.
- **Privacy** pauses sensor capture and spoken responses for this session.
  **Settings → Exit Tycho** stops the listener until you relaunch or sign in.

Wake detection uses local Whisper. The microphone needs Windows permission.
Known app and website commands run locally without Lenovo or Ollama. Advanced
desktop tasks need Ollama with the configured model. General questions can
use Lenovo Core. If the Core is offline, Auto and Ollama can use local Gemma.

Start with the [Windows installation guide](../README.md#install-on-windows).
To add the voice pack and sign-in shortcut, run these commands from the repository root.
The optional voice installer verifies the two Kokoro files in data/voice
and downloads missing files once. The voice runs on the CPU. Local requests
fall back to Windows speech if the voice pack isn't available.

~~~powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[desktop]"
python .\scripts\install_voice.py
.\scripts\install_autostart.ps1
~~~

To disable future automatic starts, run .\scripts\uninstall_autostart.ps1 in
the activated environment. To inspect readiness, open
[local status](http://127.0.0.1:8766/api/state). Look for wake_running,
microphone_ready, whisper_loaded and hotkey.

## Verification

See the [verification checklist](verification.md) for results and remaining
hardware checks. The optional HUD check runs Chrome or Edge headlessly against
a separate local server with desktop actions and spoken replies disabled.

~~~powershell
.\.venv\Scripts\Activate.ps1
python -m pip install playwright
python .\scripts\check_hud.py
~~~
