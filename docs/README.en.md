# BamAllow - Tap Allow for your Agent from bed via Telegram

![Python](https://img.shields.io/badge/Python-3.12%2B-blue?style=flat-square) ![Platform](https://img.shields.io/badge/Platform-Windows-brightgreen?style=flat-square) [![License](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)](../LICENSE) [![VibeCode](https://img.shields.io/badge/VibeCode-detected-ff69b4?style=flat-square)](./VIBECODE.en.md)

Languages: [Tiếng Việt](../README.md) · **English**

Hey folks. This is a remote bridge connecting **Google Antigravity 2.0 Desktop** on Windows to a **Telegram Bot**, talking over Chrome DevTools Protocol locally on `127.0.0.1:9222`.

To put it plainly: lock your laptop with `Win + L`, grab a coffee, lie down in bed, or go touch some grass, while everything inside Antigravity stays right in your pocket. Send prompts, read long replies, grab screenshots, switch Projects, jump to the exact conversation, change Model and Thinking Effort, and most importantly: **get notified and tap Allow so your Agent keeps moving** without crawling back to your keyboard.

---

## Quick Q&A

### 1. What is this?
It is a local bridge that controls Antigravity Desktop from a Telegram Bot. Your machine connects outbound to Telegram via Long Polling - no router port-forwarding, no VPS rental, and no third-party cloud middleman.

### 2. Is this safe?
Yes... I think so.

Seriously though, the critical boundaries are locked down:
- CDP only binds to `127.0.0.1` loopback; any external IP config is rejected at startup.
- The bot is hard-locked to your numeric `ALLOWED_USER_IDS`; strangers messaging your bot are silently ignored at the door.
- No remote permission-escalation command or arbitrary local file exfiltration - keeping the human-in-the-loop boundary intact so you approve actions instead of bypassing safety.

Still, Telegram Bot API is not end-to-end encrypted, so do not send passwords or API keys over chat. And if your heart is still racing, back up all your data into a new folder, inside a secure drive partition, on a brand-new SSD, inside a brand-new computer that you definitely have to buy just to stay completely safe when installing this tool :))).

### 3. Why do I need this?
Because other remote setups are too complicated for you... or you accidentally copied the install command, accidentally opened PowerShell, accidentally pasted it in, and accidentally pressed Enter.

Or more realistically: life has plenty of bosses to fight, why sit staring at a monitor waiting just to click Allow when your Agent asks to run `echo hello`.

And yes! You could totally vibecode this plugin yourself in 1 prompt, but why burn your own tokens when I already burned mine for you :).

---

## OS Support

- **Windows:** Runs smoothly via `start_remote.bat` or `start_remote.ps1`.
- **macOS and Linux:** Updated occasionally whenever there are tokens left.

---

## 1-Step Setup

Copy the prompt below and paste it straight to your Antigravity assistant:

```text
Please help me install the BamAllow plugin into the current app. GitHub repo: https://github.com/NoNameVI/BamAllow
```

Or set it up yourself in 2 steps below:

### Step 1: Get your Bot Token and User ID
1. Message `@BotFather` on Telegram and run `/newbot` to get `TELEGRAM_BOT_TOKEN`.
2. Message `@userinfobot` to get your numeric **User ID**, e.g. `123456789`.

### Step 2: Clone and run
```powershell
git clone https://github.com/NoNameVI/BamAllow.git
cd BamAllow
.\start_remote.bat
```
Double-clicking `start_remote.bat` bypasses Windows PowerShell script execution restrictions cleanly.

On first launch:
- If `uv` is missing, the script asks to install it automatically and sets up Python for you.
- If `.env` is missing, it launches the `agy-remote setup` wizard asking for your Token, User ID, and `CDP_PORT`, writes `.env`, **auto-installs the BamAllow plugin into Antigravity**, launches Antigravity with local CDP, and starts the bot.

Note on `CDP_PORT`: default is `9222` (valid `1024..65535`). If Chrome debug, Playwright, or another app already occupies `9222` on `127.0.0.1`, pick a different port. To reconfigure later:

```powershell
uv run agy-remote setup
```

---

## Built-in ON / OFF Switch inside Antigravity

Once setup finishes, open **Plugins** in Antigravity and enable **BamAllow**, then click **BamAllow** on the left sidebar:

- **Toggle ON:** Restarts Antigravity with your CDP port enabled and starts the Telegram Bot in the background.
- **Toggle OFF:** Cleanly kills the entire Bot process tree and restarts Antigravity with no CDP port open.
- **Normal Desktop shortcut:** Leaves the CDP port closed by default (your shortcuts are never modified).
- **Port collision guard:** If another app already holds `CDP_PORT` on `127.0.0.1`, the UI warns you and blocks toggling instead of faking ON.

![BamAllow on Antigravity sidebar](./assets/sidebar-plugin.png) ![BamAllow ON/OFF switch UI](./assets/toggle-switch.jpg)

---

## Telegram Commands

- **Any text message:** Sends a prompt directly into the active Antigravity conversation.
- `/menu` - Quick inline control panel.
- `/projects` - Browse and select a sidebar Project.
- `/chats` - List and switch to a specific conversation (add `all` to list across projects).
- `/model` - Switch Model and Thinking Effort.
- `/effort` - Quickly switch Thinking Effort for the active model.
- `/status` - Check CDP connection and Agent status.
- `/shot` - Capture a screenshot of Antigravity.
- `/stop` - Stop the currently running Agent turn.
- `/new` - Start a new conversation.
- `/inspect` and `/dump` - Inspect and dump live DOM snapshots for debugging.

---

## 1-Step Uninstall

If one fine day you decide to walk back to your keyboard and click Allow yourself, do not just remove the plugin inside Antigravity's **Plugins** page - that leaves the background Bot running along with `.env`, `.venv`, and logs.

Double-click [uninstall.bat](../uninstall.bat) (or run it from PowerShell inside the repo folder):

```powershell
.\uninstall.bat
```

It asks for confirmation and cleans up end-to-end: stops the Telegram Bot and MCP process, removes `%USERPROFILE%\.gemini\config\plugins\bamallow` (plus any empty legacy `telegravity` folder), and deletes `.env`, logs, `_remote_uploads`, `_inspect_output`, and `.venv`. It also asks if you want to restart Antigravity cleanly to clear **BamAllow** from the UI cache immediately.

To uninstall via CLI and keep your `.env` for later:

```powershell
uv run --no-sync agy-remote uninstall --keep-env
```

Optional flags: `-y` (skip confirmation) and `--restart-clean` (restart Antigravity without CDP). The source repository folder itself is left untouched - delete the `BamAllow` folder manually afterward if you want it completely gone.

---

## License

MIT License - see [LICENSE](../LICENSE) for details.
