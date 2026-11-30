# PC Controller

Control a Windows PC from your phone: power, apps, live screen, and an AI agent that does tasks for you.
Free stack: Python + FastAPI, Tailscale (secure remote access), Gemini/Groq free tier or Ollama (local, offline).

```
Phone browser ──(Tailscale, encrypted)──> FastAPI agent on the PC ──> Windows (power, windows, input)
                                                   └──> AI model (screenshot in, one action out, repeat)
```

## Setup (about 10 minutes)

1. **Install Python 3.11+** (tick "Add to PATH").
2. **Install Tailscale** on the PC and the phone (free, tailscale.com), sign in to the same account.
   This gives your phone a private, encrypted route to the PC from anywhere. No port forwarding.
3. **Get a free AI key**: Gemini at aistudio.google.com/apikey (default) or Groq at console.groq.com/keys.
   Prefer fully offline? Install Ollama, run `ollama pull qwen2.5vl:7b`, set `AI_PROVIDER=ollama`.
4. Copy `.env.example` to `.env` and paste your key.
5. Double-click **start.bat**. First run installs dependencies, then prints a link and QR code.
6. Scan the QR with your phone (it opens the controller and stores your token). Use "Add to Home Screen".

## Using it
- **Home**: CPU/RAM/disk/battery, lock, and hold-to-confirm sleep/restart/shutdown (10 s cancel window).
- **Apps**: open any app by name, see/switch/close windows, end heavy background processes.
- **Agent**: type a task in plain language. The agent looks at the screen, picks one action, does it, re-checks, repeats.
  Turn on *Approve every step* while you build trust. Risky key combos always ask first.
- **Screen**: live view; tap to click, type, scroll, shortcut keys. Works even without the AI.

## Run at login
Task Scheduler > Create Task > Trigger "At log on" > Action: `<project>\.venv\Scripts\pythonw.exe -m server.main`, start in `<project>`.
It must run in your logged-in session (not as a Windows Service) because only that session can see and click the desktop.

## Security (read this)
This tool can control your machine, so treat the token like a password.
- Keep it on Tailscale. Do not expose port 8765 to the internet. Setting `HOST` to your Tailscale IP enforces this.
- Every API call needs the secret token. Rotate it by deleting `CONTROLLER_TOKEN` from `.env`.
- Hard stop: slam the mouse into a screen corner (pyautogui failsafe), or press Stop on the phone.
- The agent has no shell access, cannot kill processes, and cannot power off. Only you can, from the Home and Apps tabs.
- Screenshots are sent to your chosen AI provider. Use Ollama if screen contents must never leave the PC.

## Known limits
- Cannot interact with UAC prompts, the lock screen, or a sleeping PC (Windows blocks this by design).
- **Powering on** needs Wake-on-LAN from another always-on device (router or Raspberry Pi); a sleeping PC can't wake itself.
- Primary monitor only. `sleep` hibernates if hibernation is enabled (`powercfg /hibernate off` to change).
- Vision agents are imperfect: simple tasks work well, long multi-app tasks need supervision.

## Roadmap (next upgrades)
1. Windows UI Automation (pywinauto): read the real control tree so the agent clicks by name, not pixels (faster, more reliable, works with text-only models).
2. Hybrid "plan then act" mode, task templates ("morning setup"), scheduled tasks.
3. File browser/transfer, clipboard sync, push notifications when a task finishes.
