# Tycho in four pages

## 1. Try your first command

Tycho lets you use your Windows PC by voice or by typing. Start with one simple test. Can you open GitHub without touching the browser?

### Start Tycho

If automatic startup is installed, go straight to the typing test. Ctrl + Space works even after you exit Tycho. Otherwise, double-click the Tycho desktop shortcut or run these two lines in PowerShell from your Tycho folder.

```powershell
.\.venv\Scripts\Activate.ps1
python -m tycho.desktop.main
```

The first line selects the Python environment for this project. The second starts Tycho. On a new PC, follow the [Windows setup instructions](../README.md#install-on-windows) first.

### Try it by typing, then by voice

![Tycho’s compact command window](images/tycho-command.png)

1. Press **Ctrl + Space** to open the small window. Click the text field, type **Open GitHub** and press Enter. Your browser should open GitHub.
2. Say **“Hey Tycho.”** Wait for the chime, then say **“Open GitHub.”** You can also say **“Hey Tycho, open GitHub”** in one breath.
3. After a spoken result, you have five seconds to start another command. Try **“Open Notepad.”** Stay silent to return to standby.

**Remember** — Ctrl + Shift + Space opens the full dashboard. Esc stops an active task. Closing the window leaves Tycho running. Choose Settings → Exit Tycho to stop the listener.

## 2. Follow one command through the code

When you say **“Hey Tycho, open GitHub,”** the answer is already in a short list of websites. That’s why this command works even if the optional server is offline.

### From speech to a browser tab

1. **Listen.** Whisper turns sound into text on your PC. The listener recognizes “Hey Tycho” and keeps “open GitHub” as the instruction.
2. **Choose a route.** The desktop bridge receives the instruction. It sends an app or website command to DesktopAgent, the part of Tycho that performs desktop actions.
3. **Look up the address.** DesktopAgent finds the name `github` in a Python dictionary. A dictionary pairs a name with a value. Here the value is `https://github.com`.
4. **Report the result.** Tycho asks Windows to open the address and reports whether the browser accepted the request. The website can still fail to load if your internet connection is down.

### When does Tycho need AI?

**“Explain the error on my screen”** needs more than a lookup. Ollama runs an AI model called Gemma on your PC. It can help interpret a screenshot or suggest the next step in a longer task. Check its suggestions before approving them.

**Core** is the optional server for Telegram and shared chat history. You can leave it off while learning desktop commands.

**Try this** — Type “Open GitHub.” You’ve skipped the speech step. The remaining steps are the same.

## 3. Stay in control

Tycho can act with your Windows account’s permissions. Before allowing a change, check which app or file it will affect and what it will do.

### Practice saying no

In hands-free mode, a command like **“Click the Play button”** runs right away. To practice refusing a change, type **“Rename tycho-practice.txt to example.txt”** and choose **Deny**. Tycho asks before renaming, even if the file is missing.

- **Esc** interrupts the current task. It cannot undo a click or file change that already happened.
- **Privacy** pauses the microphone, camera, screen capture and spoken replies. Typed commands can still run.
- Turning **Voice** off only silences replies. Never dictate passwords or sign-in codes. Close private windows before asking Tycho to look at your screen.

### If something goes wrong

**The shortcut does nothing.** Start Tycho, then check Settings → Windows shortcuts. If a key combination is unavailable, choose another one, save, exit Tycho and restart.

**Typing works but speaking fails.** Check Privacy mode and Windows microphone access for desktop apps. The first use may need time to download Whisper.

**Websites open but questions fail.** Check that Ollama is running. In PowerShell, run `ollama list`. If `gemma4:e2b` is missing, run `ollama pull gemma4:e2b` to download it.

**Core says offline.** Try a known website or app. If it works, you can keep using those commands without setting up a server.

## 4. Add your first Python shortcut

This page is optional. You’ll teach Tycho to open the Python documentation when you say **“Open Python docs.”** You only need to add one line of code.

### Find the website list

Open the following file in your code editor. Start from the project folder you use to launch Tycho.

```text
src/tycho/desktop/control/browser.py
```

Search for `URL_SHORTCUTS`. Inside its braces, find the GitHub entry. Add the second line shown below directly beneath it. Keep all the other entries.

```python
    "github": "https://github.com",
    "python docs": "https://docs.python.org/3/",
```

The name on the left is what you say after “Open.” The address on the right is where Tycho sends your browser. The comma separates one entry from the next.

### Test the change

1. Save the file. Choose **Settings → Exit Tycho**, then restart it using page 1.
2. Type **Open Python docs**. You should see the Python 3 documentation in your browser.
3. Try the same command by voice. If typing works but speech fails, check which words Tycho heard in the activity panel.

**To undo it**, remove just the line you added, save and restart. You’ve now followed a voice command all the way to the Python code that handles it.
