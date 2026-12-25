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
- [Feature setup](#feature-setup)
- [Window Control on GNOME](#window-control-on-gnome)
- [MQTT broker](#mqtt-broker-smart-home)
- [Writing Your Own Plugin](#writing-your-own-plugin)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [License](#license)

---

## What it can do

Scarlett talks like a person (via Gemini's native-audio model), not a script: she interrupts, jokes, pushes back, and remembers things about you across the conversation. On top of that, she can:

- Real-time voice conversation: full-duplex audio in/out, live transcription of both sides, camera + screen-share vision so she can see what you see.
- Persistent memory: a real long-term memory built on SQLite, durable facts and preferences, habits inferred from repeated behaviour, and one-paragraph summaries of past sessions. It is recalled with hybrid semantic + full-text search, injected into every session, and consolidates conversations automatically in the background. There is also a Memory browser window to inspect, search, export and delete everything she knows.
- Timers & reminders: countdown timers and clock-time reminders that speak up when they fire, with an always-on system HUD at the top of the screen (presets, custom durations, smooth countdowns, live cancel).
- Weather: current conditions and a 5-day forecast via OpenWeatherMap (`OPENWEATHER_API_KEY`, optional default `WEATHER_CITY`).
- Sight on demand: captures the screen and shows it to the model, or reads on-screen text with Tesseract OCR (needs the `tesseract-ocr` system package).
- System control: volume, brightness, lock/suspend/shutdown, Wi-Fi, Bluetooth, media keys, and a CPU/RAM/disk/battery health summary.
- Calendar: reads, creates and deletes Google Calendar events through the same desktop OAuth flow as email.
- Computer control: keyboard/shortcut control, running terminal commands, reading/writing files inside project folders.
- Web agent: drives a real browser (Playwright) to complete multi-step tasks, streaming a live view of the page to the UI.
- CAD generation: generates and iterates parametric 3D models from natural language (via `build123d`) and shows them in an interactive viewer.
- Smart home: controls smart lights, door locks and robots over MQTT (see `firmware/`).
- Email: drafts and sends email in your voice/personality, from just a stated reason (no dictating subject/body).
- Games: full interactive chess matches against Scarlett, on-screen boards.
- Music: search/play/control a local music library with a synced player UI with navidrome music server.
- A real plugin system: every feature above is a self-contained plugin. Adding a new tool means adding a folder; nothing else in the app needs to change. Plugins can be packaged (`.splugin`), shared, and installed through a UI, similar to a tiny extension marketplace.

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

### Requirements

- Python 3.11 to 3.13
- Node.js 18 or newer, with npm
- Git
- A Gemini API key
- A microphone and speakers (a webcam is needed for vision and face unlock)
- PortAudio, VLC (libvlc) and FFmpeg

The install scripts set most of this up for you.

### Quick install

Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/MahanBiabani/Scarlett/main/install.sh | bash
```

Windows: open PowerShell as Administrator and run:

```powershell
irm https://raw.githubusercontent.com/MahanBiabani/Scarlett/main/install.ps1 | iex
```

Read a script before piping it into your shell. Useful `install.sh` options:

| Option | Description |
|---|---|
| `--proxy` | Run downloads through `proxychains4` (Linux only) |
| `--skip-system` | Do not install system packages |
| `--skip-playwright` | Do not download the Playwright browser |
| `--setup-ydotool` | Set up `ydotool` access to `/dev/uinput` (KDE Wayland) |

### Manual install

Install the system packages first. On Arch:

```bash
sudo pacman -S --needed base-devel python tk portaudio nss vlc vlc-plugins-all ffmpeg nodejs npm
```

On Debian or Ubuntu:

```bash
sudo apt install build-essential python3-venv python3-dev python3-tk portaudio19-dev libvlc-dev vlc libnss3 ffmpeg nodejs npm
```

Then:

```bash
git clone https://github.com/MahanBiabani/Scarlett
cd Scarlett
python -m venv Scarlett_env
source Scarlett_env/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
npm install
cp backend/.env.example backend/.env
```

On Windows, activate with `.\Scarlett_env\Scripts\Activate.ps1` and also run `pip install pycaw comtypes` (volume control).

Optional: `pip install pypdf` lets the Telegram bot read PDF files. `pip install imageio-ffmpeg` works if you cannot install FFmpeg system-wide.

### NixOS / Nix

`nix develop` opens a development shell. The flake does not include `build123d` or `mediapipe`, so CAD generation and face unlock are not available there.

### Configuration

Set `GEMINI_API_KEY` in `backend/.env`. It is the only required value. After the first start you can also edit this file under Settings, Full Settings, Environment Variables. Restart Scarlett after changing keys.

| Variable | Used for |
|---|---|
| `GEMINI_API_KEY` | Required |
| `USER_NAME`, `USER_KNOWN_AS` | How Scarlett knows and addresses you |
| `OS` | `Windows` or `Linux` |
| `OPENWEATHER_API_KEY`, `WEATHER_CITY` | Weather |
| `NAVIDROME_URL`, `NAVIDROME_USER`, `NAVIDROME_PASS` | Music |
| `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASSWORD` | Smart home |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS`, `TELEGRAM_APPROVAL_PASSWORD` | Telegram bot |
| `FFMPEG_PATH` | FFmpeg location, if it is not on PATH |
| `PROJECTS_FOLDER` | Where project files are stored |
| `SCREENSHOT_BACKEND` | Force a specific screenshot tool |

Memory and Telegram tuning options are documented in `backend/.env.example`.

### Run

Activate the virtual environment first (Electron starts the backend with the `python` found on PATH):

```bash
npm run dev
```

To see backend logs separately, start `python backend/server.py` in one terminal and `npm run dev` in another. For a production build use `npm run build`, then `npm start`.

## Feature setup

### Gmail and Google Calendar

1. In Google Cloud Console, create a project and enable the Gmail API and the Google Calendar API.
2. Configure the OAuth consent screen and add your account as a test user.
3. Create an OAuth client of type "Desktop app" and download its JSON file.
4. Save it as `backend/plugins/email/credentials.json`. The calendar plugin can use the same file.

A browser window asks for consent on first use, and a `token.json` is saved next to the plugin. Never commit either file.

### Music

Run a [Navidrome](https://www.navidrome.org/) server with your library and set the three `NAVIDROME_*` variables. The default URL is `http://localhost:4533`. VLC must be installed.

### Telegram bot

Create a bot with @BotFather and set `TELEGRAM_BOT_TOKEN`. Send the bot a message, copy your numeric id from the `[Telegram] Blocked ...` log line into `TELEGRAM_ALLOWED_USER_IDS`, then restart. Set `TELEGRAM_APPROVAL_PASSWORD` to approve sensitive tools from Telegram.

### Face unlock

Capture your reference photo (press `s` or Space), then enable face authentication in Settings:

```bash
python backend/capture_face.py
```

The photo is stored as `backend/reference.jpg`. The face model is downloaded automatically if it is missing.

### 3D printing

Install OrcaSlicer or PrusaSlicer for slicing. The printer must run OctoPrint, Moonraker or PrusaLink and be reachable on your network.

### Linux system tools

These are only needed for the matching features.

| Feature | Tools |
|---|---|
| Volume, brightness | `pactl`, `brightnessctl` |
| Wi-Fi, Bluetooth, media keys, lock | `nmcli`, `bluetoothctl`, `playerctl`, `loginctl` |
| Screenshots | `grim`, `gnome-screenshot`, `spectacle` or `scrot` |
| Reading text on screen | `tesseract` with English data |
| Mouse and keyboard on Hyprland | `wlrctl`, `wtype` |
| Mouse and keyboard on KDE Wayland | `ydotool` (with `ydotoold` running) or `dotool` |
| Mouse and keyboard on X11 | `xdotool` |

The Linux install script tries to install `brightnessctl` and the input tools that match your desktop (`dotool` is not included). For `ydotool`, run it with `--setup-ydotool` or follow the steps below.

#### ydotool setup

`ydotool` needs its daemon running and access to `/dev/uinput`. Use version 1.0 or newer. On Arch:

```bash
sudo pacman -S ydotool
echo 'KERNEL=="uinput", MODE="0660", GROUP="input"' | sudo tee /etc/udev/rules.d/80-uinput.rules
sudo usermod -aG input "$USER"
systemctl --user enable ydotool.service
```

Reboot, then test with `ydotool type hello`. Members of the `input` group can read all keyboard input, so only do this on your own machine. Other distributions may run the daemon as a system service; in that case your user needs access to its socket (`YDOTOOL_SOCKET`).

#### Clicking by description on Hyprland

Scarlett can find controls through the accessibility tree. This uses the system Python (`/usr/bin/python`), not the virtual environment:

```bash
sudo pacman -S python-gobject at-spi2-core
```

Without these, she falls back to locating targets from a screenshot.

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

## MQTT broker (smart home)

Smart devices talk to Scarlett through an MQTT broker such as Mosquitto. The installers do not set it up.

```bash
sudo pacman -S mosquitto        # or: sudo apt install mosquitto
sudo mosquitto_passwd -c /etc/mosquitto/passwd scarlett
sudo chown mosquitto: /etc/mosquitto/passwd
```

Add these lines to `/etc/mosquitto/mosquitto.conf` (on Debian and Ubuntu, use a new file such as `/etc/mosquitto/conf.d/scarlett.conf`):

```
listener 1883
allow_anonymous false
password_file /etc/mosquitto/passwd
```

```bash
sudo systemctl enable mosquitto
sudo systemctl restart mosquitto
```

Put the same user and password in `backend/.env`. Allow port 1883 from your local network only.

### Devices

- ESP8266 (NodeMCU): open `firmware/scarlett_node/scarlett_node.ino` in Arduino IDE, install PubSubClient and ArduinoJson 7, choose the mode (RGB, relay or door), fill in Wi-Fi and MQTT details, and upload. `MQTT_HOST` must be the LAN IP of the broker, not `127.0.0.1`.
- Robot on a Raspberry Pi: `firmware/robot_bridge.py` forwards MQTT commands to a robot server on port 5000, which is not part of this repository. It needs `paho-mqtt`, `requests`, and the `MQTT_HOST`, `MQTT_USER` and `MQTT_PASSWORD` environment variables.

## Writing your own plugin

Create `backend/plugins/hello/` with a `plugin.json` (see an existing plugin for the fields) and an `__init__.py`:

```python
from plugins.base import tool

@tool(
    name="say_hello",
    description="Greets someone by name.",
    parameters={
        "type": "OBJECT",
        "properties": {"name": {"type": "STRING"}},
        "required": ["name"],
    },
)
async def say_hello(ctx, fc):
    return f"Hello, {fc.args['name']}"
```

Restart Scarlett to load it. Set `requires_confirmation=True` for anything destructive. An optional `GUIDE.md` in the same folder gives the model usage details.

## Troubleshooting

- The window opens but the backend does not start: activate `Scarlett_env` before `npm run dev`, or run `python backend/server.py` to see the error.
- Smart devices do not appear: check that Mosquitto is running and that the credentials match.
- Email or calendar fails: check `credentials.json` and that your account is a test user.
- The web agent cannot start a browser: run `python -m playwright install chromium`.

## Contributing

Issues and pull requests are welcome. Questions can go to the [Discord server](https://discord.gg/eha6uj52h).

## License

[MIT](LICENSE)