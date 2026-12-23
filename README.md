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
   netsh advfirewall firewall add rule name="Mosquitto" dir=in action=allow protocol=TCP localport=1883
   ```

### Ubuntu, Debian, Linux Mint

```bash
sudo apt install mosquitto mosquitto-clients
sudo mosquitto_passwd -c -b /etc/mosquitto/passwd scarlett 'YOUR_PASSWORD'
sudo chown mosquitto:mosquitto /etc/mosquitto/passwd && sudo chmod 640 /etc/mosquitto/passwd
printf 'listener 1883\nallow_anonymous false\npassword_file /etc/mosquitto/passwd\n' | sudo tee -a /etc/mosquitto/mosquitto.conf
sudo systemctl enable --now mosquitto && sudo systemctl restart mosquitto
```

With `ufw` enabled and external devices: `sudo ufw allow 1883/tcp`.

### Arch, Manjaro, EndeavourOS, Omarchy

Same commands as Ubuntu, but install with `sudo pacman -S mosquitto` (clients are included).

### Fedora, RHEL, Rocky, Alma

Install with `sudo dnf install mosquitto`, then the same commands as Ubuntu. With `firewalld` and external devices:

```bash
sudo firewall-cmd --permanent --add-port=1883/tcp && sudo firewall-cmd --reload
```

### openSUSE

Install with `sudo zypper install mosquitto`, then the same commands as Ubuntu.

### 3. Tell Scarlett about it (all platforms)

Add to `backend/.env`:

```
MQTT_HOST=localhost
MQTT_PORT=1883
MQTT_USER=scarlett
MQTT_PASSWORD=YOUR_PASSWORD
```

Test it (on Windows run it inside the mosquitto folder). It should wait without errors:

```
mosquitto_sub -h localhost -u scarlett -P 'YOUR_PASSWORD' -t 'scarlett/#' -v
```

Tips:
- If only Scarlett on this computer uses the broker, write `listener 1883 127.0.0.1` instead of `listener 1883` so nothing outside can reach it. Switch back when you add network devices.
- `Connection refused`: the service is not running. Check `systemctl status mosquitto` (Linux) or `services.msc` (Windows).
- Device firmware and the Raspberry Pi robot bridge live in `firmware/`.

## Installing Plugins From The Terminal

```bash
./scarlett-cli search                 # verified plugins (Windows: .\\scarlett-cli)
./scarlett-cli install github
./scarlett-cli install https://github.com/user/repo
./scarlett-cli list | update | remove <id>
```

A plugin repository holds one plugin, with `__init__.py`, `plugin.json` and `GUIDE.md` at its root.
Installed plugins go to `backend/user_plugins/`. Unreviewed plugins get full access to your computer.
Restart Scarlett after installing. Packages for AUR and Windows are in `packaging/`; after
`--set-path` they run the CLI of your project.

## Writing Your Own Plugin

Minimal example — `backend/plugins/hello/__init__.py`:

```python
from plugins.base import tool

@tool(
    name="say_hello",
    description="Says hello to someone by name.",
    parameters={
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    },
)
async def say_hello(ctx, fc):
    name = fc.args.get("name", "there")
    return f"Hello, {name}!"
```

Steps:

1. Create `backend/plugins/<your_plugin_id>/__init__.py` with your `@tool`-decorated functions.
2. Add a `plugin.json` manifest (copy the shape from any existing plugin folder that has one, e.g. `backend/plugins/cad/`).
3. If your plugin needs a UI window, add a `frontend` entry in `plugin.json` pointing to a new component, e.g. `src/components/YourPluginWindow.jsx`.
4. Restart the backend. `loader.py` picks the new plugin up automatically, `Scarlett.py` includes its schema in the Gemini `tools` list, and `ToolDispatcher` routes calls to it — no other code changes needed.

To share your plugin with others, package it:

```bash
python backend/plugin_tools/exporter.py <path/to/your/plugin-folder> --output <path/to/your/output-folder>
```

This produces a `.splugin` file, installable by anyone through **Settings → Full Settings → Plugin Manager**.

## Platform Support

Scarlett is currently **built and tested on Linux only** and its highly recommended to use linux but it might work on Windows or MacOS. Several plugins assume a Windows environment:

- Printer/smart-home discovery tools use Windows-oriented networking calls in places

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Electron window never opens | Confirm `electron/main.js`, `index.html`, `vite.config.js`, `tailwind.config.js` exist at the repo root — they're required but not always present in every checkout. |
| `npm run dev` hangs on "waiting for Vite" | Port `5173` may already be in use by another process — stop it or change the Vite port in `vite.config.js`. |
| Backend fails to start / import errors | Make sure your virtual environment is activated before `pip install -r requirements.txt`. |
| `playwright install` fails or browser doesn't launch | Re-run `playwright install` inside the activated venv; on Linux you may also need `playwright install-deps`. |
| No response after hitting the mic button | Check `GEMINI_API_KEY` is set in `backend/.env` (or via Full Settings) and that the key has Live API access. |
| Email plugin errors on first use | Confirm `credentials.json` is in `backend/plugins/email/` and you completed the [OAuth flow](#google-oauth-setup-gmail); delete `token.json` and retry if a previous auth attempt was interrupted. |
| Printer plugin finds no devices | It relies on local network discovery — make sure your machine and printer are on the same network/subnet. |
| Smart-home plugin finds no devices or says it cannot reach the broker | Install and start Mosquitto and set the `MQTT_*` variables: see [MQTT Broker](#mqtt-broker-smart-home). Devices must be on the same network and use the same username and password. |
| Face auth doesn't unlock | Confirm face-auth is enabled in Settings and a reference image exists (`reference.jpg`) — this feature is off by default. |
|Scarlett hears her own voice as mic input on ASUS devices|Set AUdio noise canceling on 'Single Presenter mode' via MyAsus|


## Note

1. DO NOT remove or change the pre-installed plugins' logic that may cause conflict in the other files
2. You can add plugins yourself

This project is not complete yet and is actively being worked on. Only tested on Linux so far — if you get another OS working, a PR or a heads-up is welcome.

Found a bug or need help? `mahanbiabani12@gmail.com`

## Contributing

Contributions are welcome!

1. **Fork** the repository.
2. **Create a branch:**
   ```bash
   git checkout -b feature/amazing-feature
   ```
3. **Commit your changes:**
   ```bash
   git commit -m "Add amazing feature"
   ```
4. **Push to the branch:**
   ```bash
   git push origin feature/amazing-feature
   ```
5. **Open a Pull Request** with a clear description.

## License

MIT — see [`LICENSE`](LICENSE). Note the license file carries two copyright lines: the original author's (required to be preserved under the MIT terms of the base project) and this fork's.
