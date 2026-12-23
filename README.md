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
- [Window Control on GNOME](#window-control-on-gnome)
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
npm start       # production Electron start
```

## Window Control on GNOME

Scarlett can list, focus, fullscreen, minimize, move and close windows, and also click, scroll and type on screen, on Windows, Hyprland, KDE Plasma and GNOME. GNOME (45–51) is the only one that needs setup: it gives outside programs neither a window API nor a Wayland input protocol, so a small bundled Shell extension provides both from inside GNOME Shell. Do this once, from the Scarlett folder:

1. Copy the extension into your user extensions folder:

   ```bash
   mkdir -p ~/.local/share/gnome-shell/extensions
   cp -r backend/plugins/apps/gnome-extension/scarlett-windows@scarlett ~/.local/share/gnome-shell/extensions/
   ```

2. Log out and log in again so GNOME Shell finds it.
3. Enable it:

   ```bash
   gnome-extensions enable scarlett-windows@scarlett
   ```

4. Check that it responds. This should print a list of your open windows:

   ```bash
   gdbus call --session --dest org.gnome.Shell --object-path /org/scarlett/WindowControl --method org.scarlett.WindowControl.List
   ```

If `gnome-extensions info scarlett-windows@scarlett` reports an error or "out of date", your GNOME version may not be supported yet. After updating Scarlett, copy the extension again and log out and in.

> While the extension is enabled, any program on your session bus can read window titles, control windows, and inject mouse and keyboard input. To turn it off: `gnome-extensions disable scarlett-windows@scarlett`
