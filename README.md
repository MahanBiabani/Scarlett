<p align="center">
  <a href="https://discord.gg/eha6uj52h">
    <img src="https://img.shields.io/badge/Discord-Join%20Our%20Community-5865F2?style=for-the-badge&logo=discord&logoColor=white" alt="Join our Discord"/>
  </a>
</p>

# Scarlett

**S**mart **C**onversational **A**ssistant for **R**eal-time **L**earning, **E**xecution & **T**ask **T**racking

A personal, Jarvis-style voice assistant with a real-time avatar UI, a live video feed, and a plugin system that lets it actually *do* things on your computer and around your home — not just talk about them.

Scarlett runs as a small **Electron desktop app** (React frontend) talking to a **Python backend** that streams your mic and webcam to **Google's Gemini Live API** and gets back a natural, interruptible voice conversation — with full function-calling access to a growing set of tools.


[![demo placeholder](https://github.com/MahanBiabani/Scarlett/raw/main/docs/demo.png)](docs/demo.png)

---

## Table of Contents

- [What It Can Do](#what-it-can-do)
- [Architecture](#architecture)
- [Plugin System](#plugin-system)
- [Installing Plugins](#installing-plugins)
- [Getting Started](#getting-started)
  - [Quick Install](#quick-install-recommended)
  - [Configure Environment Variables](#4-configure-environment-variables)
  - [Run It](#5-run-it)
- [MQTT Broker (Smart Home)](#mqtt-broker-smart-home)
- [Writing Your Own Plugin](#writing-your-own-plugin)
- [Platform Support](#platform-support)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [Credits](#credits)
- [License](#license)

---

## What it can do

Scarlett talks like a person (via Gemini's native-audio model), not a script — she interrupts, jokes, pushes back, and remembers things about you across the conversation. On top of that, she can:

- 🗣️ **Real-time voice conversation** — full-duplex audio in/out, live transcription of both sides, camera + screen-share vision so she can see what you see.
- 🧠 **Persistent memory** — a real long-term memory built on SQLite: durable facts and preferences, habits inferred from repeated behaviour, and one-paragraph summaries of past sessions. It is recalled with hybrid semantic + full-text search, injected into every session, and consolidates conversations automatically in the background. There is also a **Memory browser** window to inspect, search, export and delete everything she knows.
- ⏰ **Timers & reminders** — countdown timers and clock-time reminders that speak up when they fire, with an always-on system HUD at the top of the screen (presets, custom durations, smooth countdowns, live cancel).
- 🌤️ **Weather** — current conditions and a 5-day forecast via OpenWeatherMap (`OPENWEATHER_API_KEY`, optional default `WEATHER_CITY`).
- 📸 **Sight on demand** — captures the screen and shows it to the model, or reads on-screen text with Tesseract OCR (needs the `tesseract-ocr` system package).
- 🖥️ **System control** — volume, brightness, lock/suspend/shutdown, Wi-Fi, Bluetooth, media keys, and a CPU/RAM/disk/battery health summary.
- 📅 **Calendar** — reads, creates and deletes Google Calendar events through the same desktop OAuth flow as email.
- 🖥️ **Computer control** — keyboard/shortcut control, running terminal commands, reading/writing files inside project folders.
- 🌐 **Web agent** — drives a real browser (Playwright) to complete multi-step tasks, streaming a live view of the page to the UI.
- 🧊 **CAD generation** — generates and iterates parametric 3D models from natural language (via `build123d`) and shows them in an interactive viewer.
- 💡 **Smart home** — controls smart lights, door locks and robots over MQTT (see `firmware/`).
- 📧 **Email** — drafts and sends email in your voice/personality, from just a stated reason (no dictating subject/body).
- ♟️ **Games** — full interactive chess matches against Scarlett, on-screen boards.
- 🎵 **Music** — search/play/control a local music library with a synced player UI with navidrome music server.
- 🧩 **A real plugin system** — every feature above is a self-contained plugin. Adding a new tool means adding a folder; nothing else in the app needs to change. Plugins can be packaged (`.splugin`), shared, and installed through a UI, similar to a tiny extension marketplace.

## Architecture

```
┌──────────────────────────┐        Socket.IO / REST         ┌───────────────────────────┐        Gemini Live API
│   Electron + React UI    │ <────────────────────────────>  │   Python backend          │ <────────────────────>  (audio, video,
│   (src/)                 │                                 │   FastAPI + python-       │                          function calling,
│   - avatar / audio bars  │                                 │   socketio (backend/)     │                          google_search)
│   - chat, tool windows   │                                 │   - AudioLoop (core loop) │
│   - per-plugin UI panels │                                 │   - ToolDispatcher        │
└──────────────────────────┘                                 └─────────────┬─────────────┘
                                                                             │
                                                               ┌─────────────▼──────────────┐
                                                               │   Plugin registry          │
                                                               │   backend/plugins/*        │
                                                               │   (auto-discovered)        │
                                                               └────────────────────────────┘
```

- **`backend/Scarlett.py`** owns the `AudioLoop` — the core session with Gemini Live: mic/camera capture, audio playback, transcription, and Scarlett's full system prompt/personality.
- **`backend/server.py`** is the process entry point: a FastAPI app wrapped in a Socket.IO server. It owns app-wide settings, the plugin manager REST API, and every Socket.IO event the frontend listens to.
- **`backend/core/`** holds reusable mixins (`AudioIOMixin`, `VideoIOMixin`) and `ToolDispatcher`, which replaced what used to be a 500-line `if/elif` chain of tool handling.
- **`backend/plugins/`** is where every capability lives — see [Plugin System](#plugin-system) below.
- **`src/`** is the Electron renderer: a single large `App.jsx` that owns UI state and a Socket.IO client, plus one component per feature/plugin window. `Visualizer.jsx` renders the audio-reactive avatar with Three.js (`@react-three/fiber` + `@react-three/drei`).

## Plugin System

This is the part of the codebase worth understanding first if you want to extend Scarlett.

- Each plugin is a folder under `backend/plugins/<id>/`. Its Python module registers tools with a shared `ToolRegistry` using a `@tool(...)` decorator (see `plugins/base.py`).
- `plugins/loader.py` auto-discovers and imports every plugin folder at startup — **adding a capability is just adding a folder**, nothing else needs to be wired up.
- `core/tool_dispatcher.py` routes every Gemini function call to the right plugin handler, checks whether the tool is enabled in Settings, and — for tools flagged `requires_confirmation` — pops a confirmation prompt in the UI before running.
- Plugins that need one canonical, process-wide instance (an agent, a client, a connection pool) use the `lazy_singleton` helper in `plugins/base.py`, so both a tool handler *and* an unrelated REST route in `server.py` can reach the same instance without manual wiring.
- Plugins that ship a UI window declare it in `plugin.json` under `frontend`; installing one updates `src/plugins.manifest.json` and regenerates `src/pluginRegistry.jsx` automatically (`backend/plugin_tools/registry_sync.py`) — that file is generated, **never hand-edited**.
- Plugins can be **packaged** (`backend/plugin_tools/exporter.py` → a `.splugin` zip) and **installed** through the in-app Plugin Manager (Settings → Full Settings → Plugin Manager), which inspects the manifest, shows the user its pip/npm dependencies and requested permissions, and only installs after explicit confirmation.

See [Writing Your Own Plugin](#writing-your-own-plugin) for a minimal example.

## Installing Plugins

You can extend Scarlett's capabilities by installing plugins using the provided `scarlett-cli` tool.

### Prerequisites

Ensure you have activated the Scarlett virtual environment (`Scarlett_env`) in your terminal before running the CLI.

### Usage

```bash
scarlett-cli install <source> [flags]
```

#### Sources:
- **Verified Plugin Name**: `scarlett-cli install <plugin-id>` (requires `--verified` flag if ambiguous with a local path)
- **GitHub Repository**: `scarlett-cli install https://github.com/user/repo[@ref]`
- **Local Directory**: `scarlett-cli install ./path/to/plugin`
- **Packaged Plugin**: `scarlett-cli install ./plugin.splugin`

#### Flags:
- `--verified`: Specifies that the source is a verified plugin name from the index.
- `--proxy`: Routes the download through `proxychains4` (Linux/macOS only).
- `--skip-playwright`: Skips the installation of Playwright dependencies.

### Platform Instructions

#### Linux / macOS

1. Navigate to your Scarlett root directory.
2. Activate the virtual environment:
   ```bash
   source Scarlett_env/bin/activate
   ```
3. Run the CLI command:
   ```bash
   ./scarlett-cli install <source>
   ```

#### Windows

1. Open PowerShell as Administrator.
2. Navigate to your Scarlett root directory.
3. Activate the virtual environment:
   ```powershell
   .\Scarlett_env\Scripts\Activate.ps1
   ```
4. Run the CLI command:
   ```powershell
   .\scarlett-cli.cmd install <source>
   ```

## Getting Started

### Quick Install (recommended)

Scarlett ships with setup that checks for Python/Node/git, ask before installing anything missing, clone the repo if needed, create the virtual environment, install all backend and frontend dependencies, and set up your `.env` file. Nothing is installed silently

**Linux / macOS:**

```bash
curl -fsSL https://raw.githubusercontent.com/MahanBiabani/Scarlett/main/install.sh | bash
```

***install flags***:  

| Flag | Description |
|---|---|
| `--proxy` | Uses the proxy through `proxychains4`. |
| `--skip-playwright` | Skips Playwright installation. |


**Windows (PowerShell):**

At first press Win key on your keyboard then type "PowerShell", run it as Administrator and then paste the line blow and press Enter:

```powershell
irm https://raw.githubusercontent.com/MahanBiabani/Scarlett/main/install.ps1 | iex
```

Tip:  
```text
There is no proxy flag for windows
```


> As with any script you pipe into your shell, it's worth opening the file and reading it first if you want to know exactly what it does before running it.


### 4. Configure environment variables

Environment variables are set up in **two stages** — a starter file first, then the actual values through the app's UI:

2. Start Scarlett once (see [Run it](#5-run-it) below).
3. Click the **settings icon** in the toolbar → **Full Settings** → find the **.env** section.
4. Set the values with your own
> Only `GEMINI_API_KEY` is strictly required to get Scarlett talking. Everything else in the table above just unlocks the matching plugin (weather, email, music) — leave them blank and those plugins simply won't work until you fill them in.

### 5. Run it

first activate 'Scarlett_env' on the terminal

**Normal mode** — one command, starts everything:

```bash
npm run dev
```

This runs `vite` and `electron .` together (via `concurrently` + `wait-on`), so the Electron window opens automatically once the Vite dev server on port `5173` is ready. It also launches the backend.

**Developer mode** — two terminals, useful if you want backend logs separate from the frontend:

```bash
# terminal 1 — backend
python backend/server.py         # serves on http://127.0.0.1:8000

# terminal 2 — frontend + Electron shell
npm run dev
```

Other useful scripts:

```bash
npm run build   # production Vite build
npm start        # launch Electron against the production build
```

Once the window opens, hit the **mic button** to start talking.


## MQTT Broker (Smart Home)

The smart-home plugin talks to lights, doors and robots through an [MQTT](https://mosquitto.org) broker. You only need one if you use that plugin. Install [Mosquitto](https://mosquitto.org) once on the computer that runs Scarlett; it then starts with the system. Follow the section for your system, then finish with [Tell Scarlett about it](#3-tell-scarlett-about-it-all-platforms).

### Windows

1. Download and install the Windows installer from <https://mosquitto.org/download/>. It installs a service under `C:\Program Files\mosquitto`.
2. Open **Command Prompt as administrator** and create the user (pick your own password):
   ```
   cd "C:\Program Files\mosquitto"
   mosquitto_passwd -c -b passwd scarlett YOUR_PASSWORD
   ```
3. Open `mosquitto.conf` in that folder with Notepad (as administrator) and add at the end:
   ```
   listener 1883
   allow_anonymous false
   password_file C:\Program Files\mosquitto\passwd
   ```
4. Restart the service: `net stop mosquitto` then `net start mosquitto`.
5. Only if other devices on your network will connect, open the port:
   ```
   netsh advfirewall firewall add rule name="Mosquit0

### Ubuntu, Debian, Linux Mint

```bash
sudo apt install mosquitto mosquitto-clients
sudo mosquitto_passwd -c -b /etc/mosquitto/passwd scarlett 'YOUR_PASSWORD'
```

Add at the end of `/etc/mosquitto/mosquitto.conf`:
```text
listener 1883
allow_anonymous false
password_file /etc/mosquitto/passwd
```

Then restart the broker:
```bash
sudo systemctl restart mosquitto
```

### 3. Tell Scarlett about it (all platforms)

Open your settings in Scarlett and paste the broker details:
- **MQTT Broker Host**: `127.0.0.1` (or the IP of the computer running Mosquitto)
- **MQTT Port**: `1883`
- **MQTT Username**: `scarlett`
- **MQTT Password**: `YOUR_PASSWORD` (the one you set up above)

Click **Save & Connect**. Scarlett will confirm connection and discover your devices.

## Writing Your Own Plugin

Adding a new tool to Scarlett is as simple as creating a folder.

Create a new directory under `backend/plugins/` (let's say `backend/plugins/my_tool/`). Inside, create these three files:

1. **`plugin.json`**:
```json
{
  "$schema": "../../plugin_schema.json",
  "id": "my_tool",
  "name": "My Tool",
  "version": "0.1.0",
  "author": "Your Name",
  "description": "Does something amazing"
}
```
2. **`GUIDE.md`**:
A short markdown file explaining what your plugin does and how to use it.
3. **`__init__.py`**:
```python
from plugins.base import tool, lazy_singleton
import time

@tool(description="Does something amazing when asked", requires_confirmation=False)
def do_something(prompt: str) -> str:
    """The docstring is also shown to Gemini."""
    return f"I did something amazing with: {prompt}"
```

Now restart Scarlett (or just reload plugins in the UI) — `do_something` is automatically registered, and Gemini can now call it.

To share it, run `scarlett-cli package <plugin_id>` (or zip the folder as `my_tool.splugin`).

## Platform Support

Scarlett is designed and tested on **Linux** (especially Arch+Hyprland, where the windowless media-control plugin and system tray work best) and **Windows 11**.

There is no native macOS UI yet (the media-control plugin won't work), but the backend and CLI work fine.

## Troubleshooting

### "Gemini API key not found" or tool errors
Ensure your `.env` file in the root directory is correctly populated. Check the UI logs in the terminal or DevTools (Ctrl+Shift+I).

### Smart Home devices not discovered
Check if the Mosquitto service is running and the credentials in Scarlett's settings match your password file.

### Audio issues (no sound / mic not picking up)
Make sure you have the required audio libraries installed (on Linux, `pulseaudio` or `pipewire`).

### Port already in use
The backend defaults to port `8000`. If it fails to start, ensure no other process is using it.

## Contributing

Contributions are welcome! Please follow these guidelines:

- **Core changes**: Open an issue first to discuss major features.
- **Plugins**: Submit them to the [scarlett-plugins](https://github.com/MahanBiabani/scarlett-plugins) repository.
- **Code style**: Keep type hints and docstrings updated.

## Credits

- **Scarlett Core**: Built by Mahan Biabani.
- **AI Backend**: Powered by Google Gemini Live API.
- **Frontend**: Built with React, Vite, and Three.js.

## License

MIT
