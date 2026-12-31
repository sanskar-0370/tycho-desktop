<div align="center">

# TYCHO

**A voice-controlled Windows desktop with a live view of what the assistant is doing.**

[Start here · 4 pages](docs/start-here.md) · [Download the short PDF](output/pdf/tycho-start-here.pdf) · [Install on Windows](#install-on-windows) · [Try a command](#try-a-command) · [Set up Telegram](#set-up-telegram)

</div>

![Tycho Full workspace in amber. The timeline shows DesktopAgent previewing Open GitHub while the optional Core is offline.](docs/images/tycho-full.png)

Say **“Hey Tycho, open GitHub”** or type it into the console. Tycho recognizes the site and hands it to the local desktop agent. The eye shows activity, the timeline records the result, and a short listening window lets you give a second voice command.

Start with one PC. **Opening known apps and sites requires no bot token, AI model or second computer.** Add Ollama for chat and planning, then add Core if you want Telegram and shared conversation history.

**[Skydive and verified YouTube playback](docs/skydive.md)** · Open the Skydive shortcut or the [local command window](http://127.0.0.1:8766/skydive) while Tycho is running. Try “Play the latest Warner Bros. trailer on YouTube.”

> [!IMPORTANT]
> This is an alpha desktop automation tool. It runs with your Windows permissions. Start as a regular user, review requested actions and keep the machine attended during automation. The screenshots show a dry run. The normal launcher performs actions.

## Tycho Command for Windows

![Tycho Command capsule, captured in its own test window](docs/images/tycho-command.png)

**Ctrl + Space** opens the compact command window and starts listening. After each task the window stays open. Type your next command or press **Ctrl + Space** again when idle to speak. **Esc** cancels the current task and leaves the session open. Click **×** or say **“End this session”** to close Skydive. **Ctrl + Shift + Space** brings back the full desktop HUD. A spoken wake still opens the full HUD.

In **Settings → Windows shortcuts**, assign two distinct combinations of Ctrl or Alt, optional Shift, and a letter, digit or Space. Save, exit Tycho and restart. Check the status beside each shortcut. Another program may already own it.

Set `TYCHO_HANDS_FREE=true` in your local `.env` and restart to skip routine prompts. This covers searches, named buttons such as “Click Play”, field fills, dictation, simple new files, on-demand screen reading and ordinary navigation. Keep private content off screen. Anyone or any audio within microphone range could trigger actions. Tycho still reviews sensitive or unverified clicks, model-generated shell and file operations, and process termination. Use `false` to restore the default prompts.

| Try this | What Tycho does by default |
| --- | --- |
| `Arrange Chrome and VS Code side by side` | Finds two unique windows and checks their new positions. |
| `Open Chrome and search for the latest Python documentation` | Requests permission before passing the search to Chrome. |
| `Find the PDF I downloaded yesterday` | Checks local creation dates in Downloads. |
| `Create file practice.txt then rename practice.txt to sample.txt` | Asks before each step. Relative file names start in your home directory. |
| `Fill the City field with Pune` | Uses the active application's accessible field name, asks permission and checks the value. |
| `Read what is currently on my screen` | Requests permission. Tries accessible labels, Windows OCR and local screen analysis. |
| `Open Notepad and write down what I dictate` | Speak this command, wait for the dictation prompt and dictate one short passage. Requires an empty, accessible Notepad editor. |

For a visual action, try `Automate, scroll down`. Review each input before allowing it. Screen analysis targets local Ollama on port 11434. Vision coordinates use the primary screen. The capsule and window arrangement use monitor work areas. Labels and layouts vary by app, so stay present. **Stop** prevents later actions but cannot undo completed actions.

The [four-page beginner’s guide](docs/start-here.md) covers daily use, troubleshooting and a first Python edit. For individual functions, look them up in the [full technical reference](docs/handbook.md) or its [PDF](output/pdf/tycho-handbook.pdf). See the [test report](docs/command-validation.md) for verification details.

## Install on Windows

Use Windows 11 x64, [Git for Windows](https://git-scm.com/download/win), [Python 3.11 x64](https://www.python.org/downloads/windows/) or a newer compatible version with Tcl/Tk enabled, and Chrome or Edge for the full-screen window. Enable microphone access for desktop apps if you plan to speak. Allow time for the first model downloads.

**1.** Open PowerShell in the folder where you keep projects. Create an isolated environment and install the desktop components.

```powershell
git clone --branch codex/voice-command https://github.com/sanskar-0370/tycho-desktop.git
Set-Location tycho-desktop
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[desktop]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

If you installed another Python version, replace `-3.11` with that version. Leave the key fields blank for a desktop-only setup. Open future PowerShell sessions in this folder and activate the environment again.

**2.** Start Tycho. A browser app window should open full screen. For the first test, type **Open GitHub** and press Enter. Check that GitHub opens and the timeline reports the result.

```powershell
python -m tycho.desktop.main
```

The HUD is served at `http://127.0.0.1:8766`. A missing Core is normal on a single PC. Local Whisper downloads `small.en` on first use. You can type while speech recognition starts.

**3.** Optional upgrades can be installed independently. Exit Tycho in Settings first, then relaunch it after installing.

| To enable | What to do |
| --- | --- |
| Local speech output | Run `python .\scripts\install_voice.py`. It verifies the Kokoro model and voices against SHA-256 checksums and stores them in `data/voice/`. Windows speech is the local fallback. |
| Chat, task planning and screen analysis | Install [Ollama for Windows](https://ollama.com/download/windows), start it, then run `ollama pull gemma4:e2b`. Check `ollama list`. The [model](https://ollama.com/library/gemma4) runs with thinking disabled and a 2,048-token context. |
| Automatic start at sign-in | Run `.\scripts\install_autostart.ps1`. It creates a desktop shortcut and starts Tycho in the background now and at future sign-ins. Ctrl + Space also works after Exit. Remove the startup entry with `.\scripts\uninstall_autostart.ps1`. |
| Spotify playback | Sign in to the English Windows Spotify desktop app. Playback depends on your account, available tracks and Spotify's interface. |
| Telegram and cross-device memory | Follow [Set up Telegram](#set-up-telegram). Docker is optional. |

## Try a command

Ask **System status** for local CPU, RAM, disk and Tycho process memory even when Core and Ollama are offline. In Draconis, **Node details** also shows network rates after two samples. High RAM or disk use triggers a local warning at 90%.

### Track a task or schedule a check

1. Type **Schedule system status in 5 minutes** in Draconis or Skydive. For an immediate check, use **Run system status in the background**.
2. Expand **Jobs** in the Draconis timeline or below the Skydive command box. Both windows show the same jobs. Open **Recent jobs** to see the CPU, RAM and disk result.
3. Choose **Cancel** beside a job to leave other work alone. You can also type **List jobs** and then **Cancel job** followed by the displayed ID. **Esc** stops current work and clears the desktop queue. Cancel future checks individually.

Only a local system check can run on a schedule. Choose a delay of one second to 24 hours. Tycho skips checks that are over a minute late or due during privacy mode. Scheduled checks do not wake the PC. If an interrupted task says **Check before retrying**, inspect the app or file before giving the command again.

Tycho keeps job IDs, types, times and outcomes in `data/desktop-jobs.sqlite` on this PC. The job log omits commands and results. Reconnecting shows current progress. Restarting clears the detailed results and never replays desktop actions.

For lower idle memory, set `TYCHO_VOICE_ON_DEMAND=true` in your local `.env` and restart. This turns off passive wake listening. Press **Ctrl + Space** or use **Speak** to start a voice turn. The first response after idle may take longer. Keep the default `false` for **Hey Tycho**. See the [architecture, release gates and benchmarks](docs/desktop-intelligence.md).

| Say or type | What to expect |
| --- | --- |
| **Hey Tycho** → wait for the cue → **Open GitHub** | A short greeting and chime, then a local browser action. **Okay Tyco** also works. |
| **Hey Tycho, open GitHub and YouTube** | Both sites open without a second recording. Omit the wake phrase when typing. |
| **Open Spotify and play my most played song** | Tycho checks the monthly top tracks. If missing, it tries track one from **On Repeat** and names that source. It checks the title and player state before reporting playback. |
| **Task, list the folders in Downloads** | Ollama can propose a local file or PowerShell step. Inspect the proposed action before approving. |
| **Automate, open Notepad** | By default, asks for permission to use screen images, keyboard and mouse for the goal. Watch the actions and stop if the target changes. |

After a spoken result, start another command within **five seconds**. Silence or **“That's all”** returns to standby. Press **Esc** or say **“stop”** or **“abort”** to interrupt automation. An action already sent to an app may finish.

### Live Windows and browser control

Use **Ctrl + Shift + Space** for Draconis or **Ctrl + Space** for the capsule. Both send commands to the same desktop agent. With `TYCHO_HANDS_FREE=true` in your local `.env`, routine controls run directly. Restart Tycho after changing this setting.

1. Try **Open Clock**. Windows looks for an executable on PATH, Registry App Paths, packaged apps in AppsFolder and Start Menu shortcuts. Tycho waits for a matching visible window. If several apps match, use the full name.
2. Try **Open https://example.org then verify text Example Domain**. Watch the browser and the step counter. Use **In browser, scroll down** on a longer page to continue in that session. Multi-step web commands use a visible, isolated Chrome or Edge window. It has separate cookies and closes when Tycho exits. Simple shortcuts like **Open GitHub** still use your default browser.
3. For an existing Windows app, try **Focus Calculator then click the Seven button** with Calculator already open in English. Match the accessible name in the app. If Windows blocks focus or the result cannot be verified, check the app before repeating the command.

Use **then** to chain up to eight supported steps. A click checks for an observable change. Add **then verify text** and the expected words when the exact outcome matters. App layouts, disabled controls, sign-in pages and permissions can prevent completion. Sensitive actions and explicit shell operations still use review. **Esc** stops further steps.

To check the controller without an account or external website, run the following from the project folder on an unlocked Windows desktop with Chrome or Edge installed. Let the test control focus while it runs.

```powershell
.\.venv\Scripts\Activate.ps1
python scripts/check_live.py
```

The test opens a temporary Draconis session, enters **Pune** in a local form, clicks **Preview** and verifies **Selected Pune**. It then focuses a disposable Windows app, clicks its button and checks the new title. It fails if Tycho requests review, calls PowerShell, or hands the task to Ollama or Core. The test closes its windows on exit.

### Reopen and control Tycho

- **Ctrl + Space** opens Tycho Command. **Ctrl + Shift + Space** restores the full HUD. Closing the HUD leaves the background process running.
- **Settings → Exit Tycho** stops the assistant and microphone. With automatic startup installed, only the shortcut listener stays active. Press **Ctrl + Space** to restart. Otherwise double-click the **Tycho** shortcut or rerun `python -m tycho.desktop.main`. Add `--background` to start hidden or `--windowed` to open in a regular window.
- **F11** toggles full screen. **Alt + 1–4** selects Full, Stream, Core or Focus. Drag panel titles to float or dock them. Resize with the inner borders. Settings includes reduced motion and a startup animation switch.
- **Privacy** pauses Tycho's microphone, camera, screen capture and speech for the session. Typed commands still run. Muting spoken replies alone leaves the microphone available.

| Core · Glacial | Focus · Emerald |
| :---: | :---: |
| [![Blue Draconis eye in the minimal Core workspace](docs/images/tycho-core.png)](docs/images/tycho-core.png) | [![Focus workspace with 25-minute timer and command timeline](docs/images/tycho-focus.png)](docs/images/tycho-focus.png) |

These are captures of the running HUD in an isolated browser. The device name is anonymized, actions are disabled, and the optional server is disconnected. **Core** in the workspace selector is a view of the eye. **Lenovo Core** in Connections is the optional server, which can run on other hardware.

## How it works

```text
Microphone → local Whisper ─┐
Keyboard / HUD ─────────────┴→ Windows desktop bridge  127.0.0.1:8766
                                ├─ DesktopAgent → apps, sites, Spotify, reviewed tools
                                ├─ Ollama → local model and screen analysis
                                └─ optional Core  127.0.0.1:8765
                                     ├─ Telegram bot and 08:00 IST digest
                                     ├─ per-user SQLite FTS5 conversation memory
                                     └─ Ollama or optional Gemini
```

The [desktop bridge](src/tycho/desktop/bridge.py) routes recognized actions first. General questions go to Core when available. With Core offline, Auto and Local can fall back to desktop Ollama. The [model router](src/tycho/shared/router.py) can send prompts and recent conversation context to Gemini if you configure `GEMINI_API_KEY` on Core and select Cloud or allow Auto fallback. Leave the key empty to disable it. Cloud services may incur charges.

## Set up Telegram

Use your own private bot. The Windows assistant works without this step. For a single PC, open a **second PowerShell window** in the cloned folder.

1. Open the official [@BotFather](https://t.me/BotFather) in Telegram and send `/newbot`. Choose a name and username following [Telegram's instructions](https://core.telegram.org/bots/features#botfather).
2. Open your local `.env` in an editor. Paste the token after `TELEGRAM_BOT_TOKEN=`. Leave `TELEGRAM_ALLOWED_USER_IDS=` empty for the first start. Save the file. Keep the token out of commands, screenshots, issues and Git.
3. Install the server components and start Core.

   ```powershell
   .\.venv\Scripts\Activate.ps1
   python -m pip install -e ".[server]"
   python -m tycho.server.main
   ```

4. In a **private chat with your new bot**, press Start and send `/whoami`. It returns your numeric Telegram ID without granting access. Stop Core with **Ctrl + C**. Set `TELEGRAM_ALLOWED_USER_IDS=` to that number in `.env`, then restart Core and the desktop so both reload the ID.
5. Send `/status` to the bot. A reply with system information confirms the allowlist and polling work. Check `http://127.0.0.1:8765/health` locally. Try `/approve_test` to exercise a demonstration approval. Normal chat needs a configured model.

The desktop uses the lowest configured numeric ID for its conversation history. Use one ID on a personal setup. Run only one polling process per bot. For a separate server, see [Core deployment and Docker](docs/mcp-tools.md). Keep the token only on the Core machine.

## Privacy and security

- Keep the HUD, Core and Ollama on loopback. These local APIs trust the host. A Telegram ID alone cannot authenticate a network client. Avoid public port forwarding.
- Whisper runs locally after download. If the local neural voice is unavailable, some replies can use online Edge speech. Screen analysis uses Windows accessibility, local OCR or loopback Ollama. Other model-driven actions can use your configured Ollama host. Review endpoints before handling private material.
- Core stores conversations in `data/tycho_memory.db`. Protect the database, logs, browser profile and `.env` as private files. Share only the blank [configuration template](.env.example).
- If a token was shared or committed, revoke it in [BotFather](https://t.me/BotFather), generate a replacement, update your private configuration and restart Core. Git ignores do not remove old commits. Follow [GitHub's exposed credential guidance](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No window appears | Open `http://127.0.0.1:8766` in Edge or Chrome. For a background launch, inspect `tycho.log` locally. |
| The wake phrase does nothing | Check Windows microphone permissions and Privacy mode. Inspect `wake_running`, `microphone_ready`, `whisper_loaded` and `hotkey` at `http://127.0.0.1:8766/api/state`. |
| Sites open but chat fails | Check `ollama list` and `OLLAMA_BASE_URL`. The template uses `gemma4:e2b` for regular and coding questions. |
| Bot is silent | Use a private chat, verify the numeric ID with `/whoami`, restart after edits, and check for duplicate bot pollers. |
| PowerShell can't find a module | Open the repository root, activate `.venv`, and reinstall the relevant extra with `python -m pip install -e ".[desktop]"` or `".[server]"`. |

## Run the checks

From the repository root in PowerShell, install the developer dependencies and run the same Python checks used in [CI](.github/workflows/ci.yml).

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[desktop,server,dev]"
python scripts/check_secrets.py
ruff check src tests
mypy --strict src tests
pytest -v
```

For the optional browser test, install Playwright with `python -m pip install playwright` and run `python scripts/check_hud.py` with Chrome or Edge installed. It uses a temporary loopback server and previews desktop actions.

[Interface guide](docs/draconis.md) · [Verification checklist](docs/verification.md) · [Core and Docker](docs/mcp-tools.md) · [Project configuration](pyproject.toml)
