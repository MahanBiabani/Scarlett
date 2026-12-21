from dotenv import load_dotenv
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
import ipaddress
import socket
import sys
import copy
import asyncio

# Fix for asyncio subprocess support on Windows
# MUST BE SET BEFORE OTHER IMPORTS
if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

import aiohttp
import requests
import socketio
import uvicorn
from fastapi import FastAPI, UploadFile, File
import asyncio
import threading
import sys
import os
import json
import shutil
from datetime import datetime
from pathlib import Path



# Ensure we can import Scarlett
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import Scarlett
from authenticator import FaceAuthenticator
from plugins.smarthome import get_kasa_agent, get_smart_agent
from plugins.cmd import get_agent as get_cmd_agent
from plugins.printer import get_agent as get_printer_agent

from core.event_dispatcher import EventDispatcher

from integrations.telegram_bot.bot import TelegramBot
from integrations.telegram_bot.events import register_telegram_events

# Create a Socket.IO server
sio = socketio.AsyncServer(async_mode='asgi', cors_allowed_origins='*')
app = FastAPI()

# The renderer runs on http://localhost:5173 (Vite) while this server is on
# :8000, so its REST calls (settings, plugin manager, memory browser) are
# cross-origin. Socket.IO already allows any origin; mirror that for HTTP.
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app_socketio = socketio.ASGIApp(sio, app)

from plugins.base import ui_registry

@sio.on("plugin_action")
async def handle_plugin_action(sid, data):
    """
    Generic event router for all plugin UI actions.
    data = { "plugin": "chess", "action": "chess_user_move", "payload": {...} }
    """
    action_name = data.get("action")
    payload = data.get("payload", {})

    # Find the handler registered by @ui_action
    handler = ui_registry.all().get(action_name)

    if handler:
        print(f"[SERVER] Routing UI action '{action_name}' to plugin")
        # Pass the current socket info and payload to the plugin
        await handler(sio=sio, sid=sid, data=payload)
    else:
        print(f"[SERVER] No UI handler found for action: {action_name}")

import signal

# --- SHUTDOWN HANDLER ---
def signal_handler(sig, frame):
    print(f"\n[SERVER] Caught signal {sig}. Exiting gracefully...")
    # Clean up audio loop
    if audio_loop:
        try:
            print("[SERVER] Stopping Audio Loop...")
            audio_loop.stop()
        except:
            pass
    # Force kill
    print("[SERVER] Force exiting...")
    os._exit(0)

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)

# Global state
audio_loop = None
loop_task = None
authenticator = None

event_dispatcher = None
telegram_bot = None
# kasa_agent is built once below, after settings are loaded (it needs
# known_devices from SETTINGS). smart_agent/cmd_agent/music_agent are
# each other plugin's one canonical instance - imported above, not
# constructed here.
smart_agent = get_smart_agent()
cmd_agent = get_cmd_agent()
SETTINGS_FILE = Path(__file__).parent / "settings.json"
DEFAULT_SETTINGS = {
    "face_auth_enabled": False, # Default OFF as requested
    "tool_permissions": {
        "generate_cad": True,
        "run_web_agent": True,
        "write_file": True,
        "read_directory": True,
        "read_file": True,
        "create_project": True,
        "switch_project": True,
        "list_projects": True
    },
    "printers": [], # List of {host, port, name, type}
    "kasa_devices": [], # List of {ip, alias, model}
    "door_devices": [], # List of {ip, alias, model}
    "camera_flipped": False, # Invert cursor horizontal direction
    "cursor_sensitivity": 2.0,
    "selected_mic": "",
    "selected_speaker": "",
    "selected_webcam": ""

}

SETTINGS = copy.deepcopy(DEFAULT_SETTINGS)

def load_settings():
    global SETTINGS
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, 'r') as f:
                loaded = json.load(f)
                # Merge with defaults to ensure new keys exist
                # Deep merge for tool_permissions would be better but shallow merge of top keys + tool_permissions check is okay for now
                for k, v in loaded.items():
                    if k == "tool_permissions" and isinstance(v, dict):
                         SETTINGS["tool_permissions"].update(v)
                    else:
                        SETTINGS[k] = v
            print(f"Loaded settings: {SETTINGS}")
        except Exception as e:
            print(f"Error loading settings: {e}")

def save_settings():
    try:
        with open(SETTINGS_FILE, 'w') as f:
            json.dump(SETTINGS, f, indent=4)
        print("Settings saved.")
    except Exception as e:
        print(f"Error saving settings: {e}")

# Load on startup
load_settings()

authenticator = None
kasa_agent = get_kasa_agent(known_devices=SETTINGS.get("kasa_devices"))
# tool_permissions is now SETTINGS["tool_permissions"]

@app.on_event("startup")
async def startup_event():
    import sys
    print(f"[SERVER DEBUG] Startup Event Triggered")
    print(f"[SERVER DEBUG] Python Version: {sys.version}")
    try:
        loop = asyncio.get_running_loop()
        print(f"[SERVER DEBUG] Running Loop: {type(loop)}")
        policy = asyncio.get_event_loop_policy()
        print(f"[SERVER DEBUG] Current Policy: {type(policy)}")
    except Exception as e:
        print(f"[SERVER DEBUG] Error checking loop: {e}")

    print("[SERVER] Startup: Initializing Kasa Agent...")
    await kasa_agent.initialize()
    # Initialize Event System
    global event_dispatcher, telegram_bot

    event_dispatcher = EventDispatcher()

    register_telegram_events(
        event_dispatcher=event_dispatcher,
        get_audio_loop=lambda: audio_loop,
        get_telegram_bot=lambda: telegram_bot,
        start_audio_loop=_start_audio_loop,
        stop_audio_loop=_stop_audio_loop,
    )

    # Start Telegram Integration
    try:
        telegram_bot = TelegramBot(event_dispatcher)
        await telegram_bot.start()

        print("[SERVER] Telegram integration initialized.")

    except Exception as exc:
        telegram_bot = None
        print(f"[SERVER] Telegram integration failed: {exc}")

    # Routines: let the scheduler reach Telegram for proactive delivery when
    # no Scarlett session is live, then start it. Safe to start even if
    # Telegram failed above — _deliver() just falls back to logging.
    try:
        from plugins.routines import bind_telegram as bind_routines_telegram, start_scheduler as start_routines_scheduler
        owner_chat_id = next(iter(telegram_bot.config.allowed_user_ids), None) if telegram_bot else None
        bind_routines_telegram(telegram_bot.sender if telegram_bot else None, owner_chat_id)
        start_routines_scheduler()
        print("[SERVER] Routines scheduler started.")
    except Exception as exc:
        print(f"[SERVER] Could not start routines scheduler: {exc}")

@app.get("/status")
async def status():
    return {"status": "running", "service": "Scarlett Backend"}

@sio.event
async def connect(sid, environ):
    print(f"Client connected: {sid}")
    await sio.emit('status', {'msg': 'Connected to Scarlett Backend'}, room=sid)

    if audio_loop:
        audio_loop.client_sid = sid

    global authenticator

    # Callback for Auth Status
    async def on_auth_status(is_auth):
        print(f"[SERVER] Auth status change: {is_auth}")
        await sio.emit('auth_status', {'authenticated': is_auth})

    # Callback for Auth Camera Frames
    async def on_auth_frame(frame_b64):
        await sio.emit('auth_frame', {'image': frame_b64})

    # Initialize Authenticator if not already done
    if authenticator is None and SETTINGS.get("face_auth_enabled", False):
        authenticator = FaceAuthenticator(
            reference_image_path="reference.jpg",
            on_status_change=on_auth_status,
            on_frame=on_auth_frame
        )

    # Check if already authenticated or needs to start
    if authenticator and authenticator.authenticated:
        await sio.emit('auth_status', {'authenticated': True})
    else:
        # Check Settings for Auth
        if SETTINGS.get("face_auth_enabled", False):
            await sio.emit('auth_status', {'authenticated': False})
            # Start the auth loop in background
            asyncio.create_task(authenticator.start_authentication_loop())
        else:
            # Bypass Auth
            print("Face Auth Disabled. Auto-authenticating.")
            # We don't change authenticator state to true to avoid confusion if re-enabled?
            # Or we should just tell client it's auth'd.
            await sio.emit('auth_status', {'authenticated': True})

@sio.event
async def disconnect(sid):
    print(f"Client disconnected: {sid}")

@sio.event
async def start_audio(sid, data=None):
    await _start_audio_loop(sid, data)


_start_lock = asyncio.Lock()


async def _start_audio_loop(sid=None, data=None):
    """Starts Scarlett's voice session.  Used by the UI's `start_audio` event
    (sid = that client) and by the Telegram bridge (sid=None: headless, UI
    attaches later via the `connect` handler).  Returns (ok, reason)."""
    async with _start_lock:
        return await _start_audio_loop_unlocked(sid, data)


async def _start_audio_loop_unlocked(sid=None, data=None):
    global audio_loop, loop_task

    # Optional: Block if not authenticated
    # Only block if auth is ENABLED and not authenticated
    if SETTINGS.get("face_auth_enabled", False):
        if authenticator and not authenticator.authenticated:
            print("Blocked start_audio: Not authenticated.")
            await sio.emit('error', {'msg': 'Authentication Required'})
            return False, "face authentication is enabled and the laptop is locked"

    print("Starting Audio Loop...")

    device_index = None
    device_name = None
    if data:
        if 'device_index' in data:
            device_index = data['device_index']
        if 'device_name' in data:
            device_name = data['device_name']

    print(f"Using input device: Name='{device_name}', Index={device_index}")

    if audio_loop:
        if loop_task and (loop_task.done() or loop_task.cancelled()):
             print("Audio loop task appeared finished/cancelled. Clearing and restarting...")
             audio_loop = None
             loop_task = None
        else:
             print("Audio loop already running. Re-connecting client to session.")
             # A session started from Telegram is headless and muted. When the UI
             # attaches, its own mute state decides whether the mic is streamed.
             if sid is not None:
                 audio_loop.set_paused(bool(data and data.get('muted', False)))
             await sio.emit('status', {'msg': 'Scarlett Already Running'})
             return True, "already running"


    # Initialize Scarlett
    try:
        print(f"Initializing AudioLoop with device_index={device_index}")
        audio_loop = Scarlett.AudioLoop(
            video_mode="none",

            input_device_index=device_index,
            input_device_name=device_name,

            sio=sio,
            client_sid=sid
        )
        print("AudioLoop initialized successfully.")

        # Let the timer plugin reach this session, so UI-created timers are
        # announced aloud and its window knows the assistant is running.
        try:
            from plugins.timer import bind_context as bind_timer_context
            bind_timer_context(audio_loop)
        except Exception as exc:
            print(f"[SERVER] Could not bind timer context: {exc}")

        # Let the routines plugin reach this session, so a routine that
        # fires while this session is live gets reported by Scarlett
        # herself (via notify_model) instead of only going to Telegram.
        try:
            from plugins.routines import bind_context as bind_routines_context
            bind_routines_context(audio_loop)
        except Exception as exc:
            print(f"[SERVER] Could not bind routines context: {exc}")

        # Apply current permissions
        audio_loop.update_permissions(SETTINGS["tool_permissions"])

        # Check initial mute state
        if data and data.get('muted', False):
            print("Starting with Audio Paused")
            audio_loop.set_paused(True)

        print("Creating asyncio task for AudioLoop.run()")
        loop_task = asyncio.create_task(audio_loop.run())

        # Add a done callback to catch silent failures in the loop
        def handle_loop_exit(task):
            try:
                task.result()
            except asyncio.CancelledError:
                print("Audio Loop Cancelled")
            except Exception as e:
                print(f"Audio Loop Crashed: {e}")
                # You could emit 'error' here if you have context

        loop_task.add_done_callback(handle_loop_exit)

        print("Emitting 'Scarlett Started'")
        await sio.emit('status', {'msg': 'Scarlett Started'})

        # Load saved printers
        saved_printers = SETTINGS.get("printers", [])
        if saved_printers:
            print(f"[SERVER] Loading {len(saved_printers)} saved printers...")
            for p in saved_printers:
                get_printer_agent().add_printer_manually(
                    name=p.get("name", p["host"]),
                    host=p["host"],
                    port=p.get("port", 80),
                    printer_type=p.get("type", "moonraker"),
                    camera_url=p.get("camera_url")
                )

        # Start Printer Monitor
        asyncio.create_task(monitor_printers_loop())
        return True, ""

    except Exception as e:
        print(f"CRITICAL ERROR STARTING Scarlett: {e}")
        import traceback
        traceback.print_exc()
        await sio.emit('error', {'msg': f"Failed to start: {str(e)}"})
        audio_loop = None # Ensure we can try again
        return False, str(e)


async def monitor_printers_loop():
    """Background task to query printer status periodically."""
    print("[SERVER] Starting Printer Monitor Loop")
    while audio_loop:
        try:
            agent = get_printer_agent()
            if not agent.printers:
                await asyncio.sleep(5)
                continue

            tasks = []
            for host, printer in agent.printers.items():
                if printer.printer_type.value != "unknown":
                    tasks.append(agent.get_print_status(host))

            if tasks:
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for res in results:
                    if isinstance(res, Exception):
                        pass # Ignore errors for now
                    elif res:
                        # res is PrintStatus object
                        await sio.emit('print_status_update', res.to_dict())

        except asyncio.CancelledError:
            print("[SERVER] Printer Monitor Cancelled")
            break
        except Exception as e:
            print(f"[SERVER] Monitor Loop Error: {e}")

        await asyncio.sleep(2) # Update every 2 seconds for responsiveness

async def _stop_audio_loop():
    """Stops Scarlett's voice session.  Used by the UI's `stop_audio` event and
    by Telegram's /stop.  Returns (ok, reason)."""
    global audio_loop
    if not audio_loop:
        return False, "not running"
    # Consolidate whatever conversation is still buffered in the
    # background - the process stays alive, so this can use the LLM.
    try:
        from plugins.memory.engine import get_memory_engine
        asyncio.create_task(get_memory_engine().consolidate_pending())
    except Exception as exc:
        print(f"[SERVER] Could not flush memory buffer: {exc}")
    audio_loop.stop()
    try:
        from plugins.timer import bind_context as bind_timer_context
        bind_timer_context(None)
    except Exception:
        pass
    try:
        from plugins.routines import bind_context as bind_routines_context
        bind_routines_context(None)
    except Exception:
        pass
    print("Stopping Audio Loop")
    audio_loop = None
    await sio.emit('status', {'msg': 'Scarlett Stopped'})
    return True, ""


@sio.event
async def stop_audio(sid):
    await _stop_audio_loop()

@sio.event
async def pause_audio(sid):
    global audio_loop
    if audio_loop:
        audio_loop.set_paused(True)
        print("Pausing Audio")
        await sio.emit('status', {'msg': 'Audio Paused'})

@sio.event
async def resume_audio(sid):
    global audio_loop
    if audio_loop:
        audio_loop.set_paused(False)
        print("Resuming Audio")
        await sio.emit('status', {'msg': 'Audio Resumed'})

@sio.event
async def confirm_tool(sid, data):
    # data: { "id": "...", "confirmed": True/False }
    request_id = data.get('id')
    confirmed = data.get('confirmed', False)

    print(f"[SERVER DEBUG] Received confirmation response for {request_id}: {confirmed}")

    if audio_loop:
        audio_loop.resolve_tool_confirmation(request_id, confirmed)
    else:
        print("Audio loop not active, cannot resolve confirmation.")

@sio.event
async def shutdown(sid, data=None):
    """Gracefully shutdown the server when the application closes."""
    global audio_loop, loop_task, authenticator

    print("[SERVER] ========================================")
    print("[SERVER] SHUTDOWN SIGNAL RECEIVED FROM FRONTEND")
    print("[SERVER] ========================================")

    # Last-chance memory flush. Heuristics only, so it works offline and
    # finishes before the process dies; anything already consolidated was
    # handled in the background.
    try:
        from plugins.memory.engine import get_memory_engine
        await asyncio.wait_for(get_memory_engine().consolidate_pending(fast=True), timeout=3)
    except Exception as exc:
        print(f"[SERVER] Memory flush on shutdown skipped: {exc}")

    # Stop audio loop
    if audio_loop:
        print("[SERVER] Stopping Audio Loop...")
        audio_loop.stop()
        try:
            from plugins.timer import bind_context as bind_timer_context
            bind_timer_context(None)
        except Exception:
            pass
        try:
            from plugins.routines import bind_context as bind_routines_context
            bind_routines_context(None)
        except Exception:
            pass
        audio_loop = None

    # Cancel the loop task if running
    if loop_task and not loop_task.done():
        print("[SERVER] Cancelling loop task...")
        loop_task.cancel()
        loop_task = None

    # Stop authenticator if running
    if authenticator:
        print("[SERVER] Stopping Authenticator...")
        authenticator.stop()

    print("[SERVER] Graceful shutdown complete. Terminating process...")

    # Force exit immediately - os._exit bypasses cleanup but ensures termination
    os._exit(0)

@sio.event
async def user_input(sid, data):
    text = data.get('text')
    print(f"[SERVER DEBUG] User input received: '{text}'")

    if not audio_loop:
        print("[SERVER DEBUG] [Error] Audio loop is None. Cannot send text.")
        return

    if not audio_loop.session:
        print("[SERVER DEBUG] [Error] Session is None. Cannot send text.")
        return

    if text:
        print(f"[SERVER DEBUG] Sending message to model: '{text}'")

        # Log User Input to Project History
        if audio_loop and audio_loop.project_manager:
            audio_loop.project_manager.log_chat("User", text)

        # Use the same 'send' method that worked for audio, as 'send_realtime_input' and 'send_client_content' seem unstable in this env
        # INJECT VIDEO FRAME IF AVAILABLE (VAD-style logic for Text Input)
        if audio_loop and audio_loop._latest_image_payload:
            print(f"[SERVER DEBUG] Piggybacking video frame with text input.")
            try:
                # Send frame first
                await audio_loop.session.send(input=audio_loop._latest_image_payload, end_of_turn=False)
            except Exception as e:
                print(f"[SERVER DEBUG] Failed to send piggyback frame: {e}")

        await audio_loop.session.send(input=text, end_of_turn=True)
        print(f"[SERVER DEBUG] Message sent to model successfully.")

import json
from datetime import datetime
from pathlib import Path

# ... (imports)

@sio.event
async def video_frame(sid, data):
    # data should contain 'image' which is binary (blob) or base64 encoded
    image_data = data.get('image')
    if image_data and audio_loop:
        # We don't await this because we don't want to block the socket handler
        # But send_frame is async, so we create a task
        asyncio.create_task(audio_loop.send_frame(image_data))

@sio.event
async def save_memory(sid, data):
    try:
        messages = data.get('messages', [])
        if not messages:
            print("No messages to save.")
            return

        # Ensure directory exists
        memory_dir = Path("long_term_memory")
        memory_dir.mkdir(exist_ok=True)

        # Generate filename
        # Use provided filename if available, else timestamp
        provided_name = data.get('filename')

        if provided_name:
            # Simple sanitization
            if not provided_name.endswith('.txt'):
                provided_name += '.txt'
            # Prevent directory traversal
            filename = memory_dir / Path(provided_name).name
        else:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = memory_dir / f"memory_{timestamp}.txt"

        # Write to file
        with open(filename, 'w', encoding='utf-8') as f:
            for msg in messages:
                sender = msg.get('sender', 'Unknown')
                text = msg.get('text', '')
        print(f"Conversation saved to {filename}")
        await sio.emit('status', {'msg': 'Memory Saved Successfully'})

    except Exception as e:
        print(f"Error saving memory: {e}")
        await sio.emit('error', {'msg': f"Failed to save memory: {str(e)}"})

@sio.event
async def upload_memory(sid, data):
    print(f"Received memory upload request")
    try:
        memory_text = data.get('memory', '')
        if not memory_text:
            print("No memory data provided.")
            return

        if not audio_loop:
             print("[SERVER DEBUG] [Error] Audio loop is None. Cannot load memory.")
             await sio.emit('error', {'msg': "System not ready (Audio Loop inactive)"})
             return

        if not audio_loop.session:
             print("[SERVER DEBUG] [Error] Session is None. Cannot load memory.")
             await sio.emit('error', {'msg': "System not ready (No active session)"})
             return

        # Send to model
        print("Sending memory context to model...")
        context_msg = f"System Notification: The user has uploaded a long-term memory file. Please load the following context into your understanding. The format is a text log of previous conversations:\n\n{memory_text}"

        await audio_loop.session.send(input=context_msg, end_of_turn=True)
        print("Memory context sent successfully.")
        await sio.emit('status', {'msg': 'Memory Loaded into Context'})

    except Exception as e:
        print(f"Error uploading memory: {e}")
        await sio.emit('error', {'msg': f"Failed to upload memory: {str(e)}"})

@sio.event
async def discover_kasa(sid):
    print(f"Received discover_kasa request")
    try:
        devices = await smart_agent.discover_devices()
        devices = smart_agent.get_device_by_type(devices=devices, target_type="light")
        await sio.emit(
            'plugin_update',
            {
                'plugin': 'kasa',
                'data': {
                    'devices': devices
                }
            },
            room=sid
        )
        await sio.emit('status', {'msg': f"Found {len(devices)} light devices"})

        # Save to settings
        saved_devices = []
        for d in devices:
            saved_devices.append({
                "ip": d["ip"],
                "alias": d["alias"],
                "model": d["model"]
            })

        SETTINGS["kasa_devices"] = saved_devices
        save_settings()
        print(f"[SERVER] Saved {len(saved_devices)} light devices to settings.")

    except Exception as e:
        print(f"Error discovering lights: {e}")
        await sio.emit('error', {'msg': f"Light Discovery Failed: {str(e)}"})

@sio.event
async def discover_door(sid):
    print(f"Received discover_door request")
    try:
        devices = await smart_agent.discover_devices()
        devices = smart_agent.get_device_by_type(devices=devices, target_type="door")
        await sio.emit('door_devices', devices)
        await sio.emit('status', {'msg': f"Found {len(devices)} door devices"})

        # Save to settings
        saved_devices = []
        for d in devices:
            saved_devices.append({
                "ip": d["ip"],
                "alias": d["alias"],
                "model": d["model"]
            })

        SETTINGS["door_devices"] = saved_devices
        save_settings()
        print(f"[SERVER] Saved {len(saved_devices)} door devices to settings.")

    except Exception as e:
        print(f"Error discovering lights: {e}")
        await sio.emit('error', {'msg': f"Door Discovery Failed: {str(e)}"})


@sio.event
async def iterate_cad(sid, data):
    # data: { prompt: "make it bigger" }
    prompt = data.get('prompt')
    print(f"Received iterate_cad request: '{prompt}'")

    if not audio_loop or not audio_loop.cad_agent:
        await sio.emit('error', {'msg': "CAD Agent not available"})
        return

    try:
        # Notify user work has started
        await sio.emit('status', {'msg': 'Iterating design...'})
        await sio.emit('cad_status', {'status': 'generating'})

        # Call the agent with project path
        cad_output_dir = str(audio_loop.project_manager.get_current_project_path() / "cad")
        result = await audio_loop.cad_agent.iterate_prototype(prompt, output_dir=cad_output_dir)

        if result:
            info = f"{len(result.get('data', ''))} bytes (STL)"
            print(f"Sending updated CAD data: {info}")
            await sio.emit('cad_data', result)
            # Save to Project
            if 'file_path' in result:
                saved_path = audio_loop.project_manager.save_cad_artifact(result['file_path'], prompt)
                if saved_path:
                    print(f"[SERVER] Saved iterated CAD to {saved_path}")

            await sio.emit('status', {'msg': 'Design updated'})
        else:
            await sio.emit('error', {'msg': 'Failed to update design'})

    except Exception as e:
        print(f"Error iterating CAD: {e}")
        await sio.emit('error', {'msg': f"Iteration Error: {str(e)}"})

@sio.event
async def generate_cad(sid, data):
    # data: { prompt: "make a cube" }
    prompt = data.get('prompt')
    print(f"Received generate_cad request: '{prompt}'")

    if not audio_loop or not audio_loop.cad_agent:
        await sio.emit('error', {'msg': "CAD Agent not available"})
        return

    try:
        await sio.emit('status', {'msg': 'Generating new design...'})
        await sio.emit('cad_status', {'status': 'generating'})

        # Use generate_prototype based on prompt with project path
        cad_output_dir = str(audio_loop.project_manager.get_current_project_path() / "cad")
        result = await audio_loop.cad_agent.generate_prototype(prompt, output_dir=cad_output_dir)

        if result:
            info = f"{len(result.get('data', ''))} bytes (STL)"
            print(f"Sending newly generated CAD data: {info}")
            await sio.emit('cad_data', result)


            # Save to Project
            if 'file_path' in result:
                saved_path = audio_loop.project_manager.save_cad_artifact(result['file_path'], prompt)
                if saved_path:
                    print(f"[SERVER] Saved generated CAD to {saved_path}")

            await sio.emit('status', {'msg': 'Design generated'})
        else:
            await sio.emit('error', {'msg': 'Failed to generate design'})

    except Exception as e:
        print(f"Error generating CAD: {e}")
        await sio.emit('error', {'msg': f"Generation Error: {str(e)}"})

@sio.event
async def prompt_web_agent(sid, data):
    prompt = ((data or {}).get('prompt') or '').strip()
    if not prompt:
        return
    if not audio_loop:
        await sio.emit('error', {'msg': "Start Scarlett first - the Web Agent needs an active session."})
        return
    from plugins.web import _run_web_task
    await sio.emit('status', {'msg': 'Web Agent running...'})
    asyncio.create_task(_run_web_task(audio_loop, prompt))

@sio.event
async def discover_printers(sid):
    print("Received discover_printers request")

    # If audio_loop isn't ready yet, return saved printers from settings
    if not audio_loop:
        saved_printers = SETTINGS.get("printers", [])
        if saved_printers:
            # Convert saved printers to the expected format
            printer_list = []
            for p in saved_printers:
                printer_list.append({
                    "name": p.get("name", p["host"]),
                    "host": p["host"],
                    "port": p.get("port", 80),
                    "printer_type": p.get("type", "unknown"),
                    "camera_url": p.get("camera_url")
                })
            print(f"[SERVER] Returning {len(printer_list)} saved printers (audio_loop not ready)")
            await sio.emit('printer_list', printer_list)
            return
        else:
            await sio.emit('printer_list', [])
            await sio.emit('status', {'msg': "Connect to Scarlett to enable printer discovery"})
            return

    try:
        printers = await get_printer_agent().discover_printers()
        await sio.emit('printer_list', printers)
        await sio.emit('status', {'msg': f"Found {len(printers)} printers"})
    except Exception as e:
        print(f"Error discovering printers: {e}")
        await sio.emit('error', {'msg': f"Printer Discovery Failed: {str(e)}"})

@sio.event
async def add_printer(sid, data):
    # data: { host: "192.168.1.50", name: "My Printer", type: "moonraker" }
    raw_host = data.get('host')
    name = data.get('name') or raw_host
    ptype = data.get('type', "moonraker")

    # Parse port if present
    if ":" in raw_host:
        host, port_str = raw_host.split(":")
        port = int(port_str)
    else:
        host = raw_host
        port = 80

    print(f"Received add_printer request: {host}:{port} ({ptype})")

    if not audio_loop:
        await sio.emit('error', {'msg': "Printer Agent not available"})
        return

    try:
        # Add manually
        camera_url = data.get('camera_url')
        printer = get_printer_agent().add_printer_manually(name, host, port=port, printer_type=ptype, camera_url=camera_url)

        # Save to settings
        new_printer_config = {
            "name": name,
            "host": host,
            "port": port,
            "type": ptype,
            "camera_url": camera_url
        }

        # Check if already exists to avoid duplicates
        exists = False
        for p in SETTINGS.get("printers", []):
            if p["host"] == host and p["port"] == port:
                exists = True
                break

        if not exists:
            if "printers" not in SETTINGS:
                SETTINGS["printers"] = []
            SETTINGS["printers"].append(new_printer_config)
            save_settings()
            print(f"[SERVER] Saved printer {name} to settings.")

        # Probe to confirm/correct type
        print(f"Probing {host} to confirm type...")
        # Try port 7125 (Moonraker) and 4408 (Fluidd/K1)
        ports_to_try = [80, 7125, 4408]

        actual_type = "unknown"
        for port in ports_to_try:
             found_type = await get_printer_agent()._probe_printer_type(host, port)
             if found_type.value != "unknown":
                 actual_type = found_type
                 # Update port if different
                 if port != 80:
                     printer.port = port
                 break

        if actual_type != "unknown" and actual_type != printer.printer_type:
             printer.printer_type = actual_type
             print(f"Corrected type to {actual_type.value} on port {printer.port}")

        # Refresh list for everyone
        printers = [p.to_dict() for p in get_printer_agent().printers.values()]
        await sio.emit('printer_list', printers)
        await sio.emit('status', {'msg': f"Added printer: {name}"})

    except Exception as e:
        print(f"Error adding printer: {e}")
        await sio.emit('error', {'msg': f"Failed to add printer: {str(e)}"})

@sio.event
async def print_stl(sid, data):
    print(f"Received print_stl request: {data}")
    # data: { stl_path: "path/to.stl" | "current", printer: "name_or_ip", profile: "optional" }

    if not audio_loop:
        await sio.emit('error', {'msg': "Printer Agent not available"})
        return

    try:
        stl_path = data.get('stl_path', 'current')
        printer_name = data.get('printer')
        profile = data.get('profile')

        if not printer_name:
             await sio.emit('error', {'msg': "No printer specified"})
             return

        await sio.emit('status', {'msg': f"Preparing print for {printer_name}..."})

        # Get current project path for resolution
        current_project_path = None
        if audio_loop and audio_loop.project_manager:
            current_project_path = str(audio_loop.project_manager.get_current_project_path())
            print(f"[SERVER DEBUG] Using project path: {current_project_path}")

        # Resolve STL path before slicing so we can preview it
        resolved_stl = get_printer_agent()._resolve_file_path(stl_path, current_project_path)

        if resolved_stl and os.path.exists(resolved_stl):
            # Open the STL in the CAD module for preview
            try:
                import base64
                with open(resolved_stl, 'rb') as f:
                    stl_data = f.read()
                stl_b64 = base64.b64encode(stl_data).decode('utf-8')
                stl_filename = os.path.basename(resolved_stl)

                print(f"[SERVER] Opening STL in CAD module: {stl_filename}")
                await sio.emit('cad_data', {
                    'format': 'stl',
                    'data': stl_b64,
                    'filename': stl_filename
                })
            except Exception as e:
                print(f"[SERVER] Warning: Could not preview STL: {e}")

        # Progress Callback
        async def on_slicing_progress(percent, message):
            await sio.emit('slicing_progress', {
                'printer': printer_name,
                'percent': percent,
                'message': message
            })
            if percent < 100:
                 await sio.emit('status', {'msg': f"Slicing: {percent}%"})

        result = await get_printer_agent().print_stl(
            stl_path,
            printer_name,
            profile,
            progress_callback=on_slicing_progress,
            root_path=current_project_path
        )

        await sio.emit('print_result', result)
        await sio.emit('status', {'msg': f"Print Job: {result.get('status', 'unknown')}"})

    except Exception as e:
        print(f"Error printing STL: {e}")
        await sio.emit('error', {'msg': f"Print Failed: {str(e)}"})

@sio.event
async def get_slicer_profiles(sid):
    """Get available OrcaSlicer profiles for manual selection."""
    print("Received get_slicer_profiles request")
    if not audio_loop:
        await sio.emit('error', {'msg': "Printer Agent not available"})
        return

    try:
        profiles = get_printer_agent().get_available_profiles()
        await sio.emit('slicer_profiles', profiles)
    except Exception as e:
        print(f"Error getting slicer profiles: {e}")
        await sio.emit('error', {'msg': f"Failed to get profiles: {str(e)}"})

@sio.event
async def control_kasa(sid, data):
    ip = data.get('ip')
    action = data.get('action')
    print(f"Light Control: {ip} -> {action}")

    try:
        success = False

        if action == "on":
            r = requests.post(f"http://{ip}/led/on", timeout=5)
            success = r.status_code == 200

        elif action == "off":
            r = requests.post(f"http://{ip}/led/off", timeout=5)
            success = r.status_code == 200

        elif action == "brightness":
            val = data.get('value')
            r = requests.post(f"http://{ip}/command", data=f"brightness:{val}", timeout=5)
            success = r.status_code == 200

        elif action == "color":
            h = data.get('value', {}).get('h', 0)
            r = requests.post(f"http://{ip}/command", data=f"color:{h}", timeout=5)
            success = r.status_code == 200

        if success:
            await sio.emit('kasa_update', {
                'ip': ip,
                'is_on': True if action == "on" else (False if action == "off" else None),
                'brightness': data.get('value') if action == "brightness" else None,
            })
        else:
            await sio.emit('error', {'msg': f"Failed to control device {ip}"})

    except Exception as e:
        print(f"Error controlling light: {e}")
        await sio.emit('error', {'msg': f"Light Control Error: {str(e)}"})
@sio.event
async def control_door(sid, data):
    ip = data.get('ip')
    action = data.get('action')
    print(f"Door Control: {ip} -> {action}")

    try:
        success = False

        if action == "on":
            r = requests.post(f"http://{ip}/relay/on", timeout=5)
            success = r.status_code == 200

        elif action == "off":
            r = requests.post(f"http://{ip}/relay/off", timeout=5)
            success = r.status_code == 200

        if success:
            await sio.emit('door_update', {
                'ip': ip,
                'is_on': True if action == "on" else (False if action == "off" else None),
            })
        else:
            await sio.emit('error', {'msg': f"Failed to control device {ip}"})

    except Exception as e:
        print(f"Error controlling light: {e}")
        await sio.emit('error', {'msg': f"Light Control Error: {str(e)}"})
@sio.event
async def get_settings(sid):
    await sio.emit('settings', SETTINGS)

@sio.event
async def update_settings(sid, data):
    # Generic update
    print(f"Updating settings: {data}")

    # Handle specific keys if needed
    if "tool_permissions" in data:
        SETTINGS["tool_permissions"].update(data["tool_permissions"])
        if audio_loop:
            audio_loop.update_permissions(SETTINGS["tool_permissions"])

    if "face_auth_enabled" in data:
        SETTINGS["face_auth_enabled"] = data["face_auth_enabled"]
        # If turned OFF, maybe emit auth status true?
        if not data["face_auth_enabled"]:
             await sio.emit('auth_status', {'authenticated': True})
             # Stop auth loop if running?
             if authenticator:
                 authenticator.stop()

    if "camera_flipped" in data:
        SETTINGS["camera_flipped"] = data["camera_flipped"]
        print(f"[SERVER] Camera flip set to: {data['camera_flipped']}")

    save_settings()
    # Broadcast new full settings
    await sio.emit('settings', SETTINGS)


# Deprecated/Mapped for compatibility if frontend still uses specific events
@sio.event
async def get_tool_permissions(sid):
    await sio.emit('tool_permissions', SETTINGS["tool_permissions"])

@sio.event
async def update_tool_permissions(sid, data):
    print(f"Updating permissions (legacy event): {data}")
    SETTINGS["tool_permissions"].update(data)
    save_settings()

    if audio_loop:
        audio_loop.update_permissions(SETTINGS["tool_permissions"])
    # Broadcast update to all
    await sio.emit('tool_permissions', SETTINGS["tool_permissions"])

# ============================================
# CMD EVENT HANDLERS
# ============================================

@sio.event
async def execute_cmd(sid, data):
    command = data.get('command', '')
    print(f"[CMD] Executing: {command}")

    try:
        result = await cmd_agent.execute_command(command)

        if result.get('clear'):
            await sio.emit('cmd_clear', room=sid)
        elif 'error' in result:
            await sio.emit('cmd_error', {'error': result['error']}, room=sid)
        else:
            await sio.emit('cmd_output', {
                'output': result['output'],
                'current_dir': result.get('current_dir'),
                'from_ai': result.get('from_ai', False)
            }, room=sid)

    except Exception as e:
        print(f"[CMD] Error: {e}")
        await sio.emit('cmd_error', {'error': str(e)}, room=sid)

@sio.event
async def get_cmd_status(sid):
    display_dir = cmd_agent.current_dir.replace(os.path.expanduser('~'), '~')
    await sio.emit('cmd_output', {
        'output': 'Terminal ready. Type "help" for available commands.',
        'current_dir': display_dir
    }, room=sid)

@sio.event
async def autocomplete_cmd(sid, data):
    partial = data.get('partial', '')
    matches = cmd_agent.get_autocomplete(partial)

    if matches:
        await sio.emit('cmd_autocomplete', {'matches': matches}, room=sid)



# ====================== FULL SETTINGS WEB UI ======================

ENV_FILE_PATH = Path(__file__).parent / ".env"

@app.get("/full-settings", response_class=HTMLResponse)
async def get_full_settings_page():
    html_file_path = Path(__file__).parent / "web" / "full_settings.html"
    if html_file_path.exists():
        return HTMLResponse(content=html_file_path.read_text(encoding="utf-8"))
    return HTMLResponse(content="<h1>Settings file not found!</h1>", status_code=404)

# --- General Settings API ---

@app.get("/api/tools/list")
async def get_tools_list():
    """Every tool currently registered by the plugin system (built-in and
    installed plugins alike) - so any settings UI can list them without a
    hardcoded name list that goes stale as plugins are added/removed."""
    declarations = next(
        (entry["function_declarations"] for entry in Scarlett.tools if "function_declarations" in entry),
        [],
    )
    return [{"name": d["name"], "description": d.get("description", "")} for d in declarations]


# ====================== MEMORY API ======================
# Read/delete/export endpoints used by the Memory browser window. All heavy
# work is pushed to a thread so the voice loop never stalls.

def _memory_engine():
    from plugins.memory.engine import get_memory_engine
    return get_memory_engine()


def _memory_public(row: dict) -> dict:
    return {key: value for key, value in (row or {}).items() if key not in ("vec", "vec_model")}


@app.get("/api/memory/stats")
async def api_memory_stats():
    return await asyncio.to_thread(_memory_engine().stats)


@app.get("/api/memory/list")
async def api_memory_list(kind: str = None, limit: int = 100, offset: int = 0):
    engine = _memory_engine()
    rows = await asyncio.to_thread(engine.store.list_memories, kind, limit, offset)
    return {"memories": [_memory_public(row) for row in rows]}


@app.get("/api/memory/search")
async def api_memory_search(q: str = "", limit: int = 8):
    query = (q or "").strip()
    if not query:
        return JSONResponse(status_code=400, content={"error": "q is required"})
    results = await _memory_engine().recall(query, limit=limit)
    return {"results": results}


@app.get("/api/memory/habits")
async def api_memory_habits():
    habits = await asyncio.to_thread(_memory_engine().store.list_habits, 0.0, 3650, 200)
    return {"habits": habits}


@app.get("/api/memory/episodes")
async def api_memory_episodes(limit: int = 20):
    episodes = await asyncio.to_thread(_memory_engine().store.recent_episodes, limit)
    return {"episodes": episodes}


@app.get("/api/memory/export")
async def api_memory_export():
    return await asyncio.to_thread(_memory_engine().export)


@app.post("/api/memory/delete")
async def api_memory_delete(data: dict):
    raw_id = data.get("id")
    if raw_id is None:
        return JSONResponse(status_code=400, content={"error": "id is required"})
    try:
        memory_id = int(raw_id)
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"error": "id must be a number"})

    deleted = await asyncio.to_thread(_memory_engine().forget, memory_id)
    return {"status": "success", "deleted": deleted}


@app.post("/api/memory/habits/delete")
async def api_memory_habit_delete(data: dict):
    raw_id = data.get("id")
    if raw_id is None:
        return JSONResponse(status_code=400, content={"error": "id is required"})
    try:
        habit_id = int(raw_id)
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"error": "id must be a number"})
    deleted = await asyncio.to_thread(_memory_engine().store.delete_habit, habit_id)
    return {"status": "success", "deleted": deleted}


@app.post("/api/memory/episodes/delete")
async def api_memory_episode_delete(data: dict):
    raw_id = data.get("id")
    if raw_id is None:
        return JSONResponse(status_code=400, content={"error": "id is required"})
    try:
        episode_id = int(raw_id)
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"error": "id must be a number"})
    deleted = await asyncio.to_thread(_memory_engine().store.delete_episode, episode_id)
    return {"status": "success", "deleted": deleted}


@app.post("/api/memory/wipe")
async def api_memory_wipe(data: dict):
    """Destructive: requires the explicit confirm token so a stray POST can't
    erase everything."""
    if data.get("confirm") != "WIPE":
        return JSONResponse(status_code=400, content={"error": "Send {'confirm': 'WIPE'} to wipe memory."})
    kind = data.get("kind")
    removed = await asyncio.to_thread(_memory_engine().wipe, kind)
    return {"status": "success", "removed": removed}


# --- Plugin Manager (import/export) ---
import tempfile
import uuid
from plugin_tools.importer import inspect_plugin, install_plugin, uninstall_plugin, PluginImportError

_staged_plugin_uploads = {}  # token -> Path, cleared once installed or rejected


@app.post("/api/plugins/inspect")
async def inspect_uploaded_plugin(file: UploadFile = File(...)):
    """Step 1: stage the uploaded .splugin and return its manifest info
    (dependencies, permissions, already-installed) WITHOUT installing
    anything. The frontend shows this to the user before they confirm."""
    staged_path = Path(tempfile.gettempdir()) / f"staged_{uuid.uuid4().hex}.splugin"
    with open(staged_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        info = await asyncio.to_thread(inspect_plugin, staged_path)
    except PluginImportError as e:
        staged_path.unlink(missing_ok=True)
        return JSONResponse(status_code=400, content={"error": str(e)})

    token = staged_path.stem
    _staged_plugin_uploads[token] = staged_path
    return {"token": token, **info}


@app.post("/api/plugins/install")
async def install_staged_plugin(data: dict):
    """Step 2: only called after the user has seen the inspect info and
    explicitly confirmed. Installs deps via pip/npm, which can take a
    while - run off the event loop so it doesn't freeze the whole server."""
    token = data.get("token")
    overwrite = bool(data.get("overwrite", False))

    staged_path = _staged_plugin_uploads.get(token)
    if not staged_path or not staged_path.exists():
        return JSONResponse(status_code=400, content={"error": "Upload expired or not found. Please re-upload the file."})

    try:
        result = await asyncio.to_thread(
            install_plugin, staged_path, confirmed=True, overwrite=overwrite, install_deps=True
        )
    except PluginImportError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})
    finally:
        staged_path.unlink(missing_ok=True)
        _staged_plugin_uploads.pop(token, None)

    return {
        "status": "success",
        "plugin_id": result["plugin_id"],
        "name": result["manifest"]["name"],
        "version": result["manifest"]["version"],
    }

@app.post("/api/plugins/uninstall")
async def uninstall_installed_plugin(data: dict):
    """Removes a manifest-based plugin entirely (files + tools + UI entry).
    Requires a backend restart afterwards for the tool registry (which is
    built once at import time) to actually forget the plugin's tools."""
    plugin_id = data.get("plugin_id")
    remove_dependencies = False

    if not plugin_id:
        return JSONResponse(status_code=400, content={"error": "plugin_id is required."})

    try:
        result = await asyncio.to_thread(uninstall_plugin, plugin_id, remove_dependencies=remove_dependencies)
    except PluginImportError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})

    return {
        "status": "success",
        "plugin_id": result["plugin_id"],
        "name": result["manifest"]["name"],
        "removed_dependencies": result["removed_dependencies"],
    }

@app.get("/api/plugins/list")
async def list_installed_plugins():
    """Every plugin currently installed under backend/plugins/ that has a
    plugin.json (built-in plugins that predate the manifest format just
    won't show up here, which is fine - this is for the Plugin Manager UI)."""
    plugins_dir = Path(__file__).parent / "plugins"
    results = []
    for entry in sorted(plugins_dir.iterdir()):
        manifest_path = entry / "plugin.json"
        if manifest_path.exists():
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
                results.append({
                    "id": manifest.get("id", entry.name),
                    "name": manifest.get("name", entry.name),
                    "version": manifest.get("version", "?"),
                    "description": manifest.get("description", ""),
                })
            except Exception:
                continue
    return results


@app.get("/api/settings/data")
async def get_settings_data():
    return SETTINGS

@app.post("/api/settings/data")
async def update_settings_data(data: dict):
    if "face_auth_enabled" in data:
        SETTINGS["face_auth_enabled"] = data["face_auth_enabled"]
    if "camera_flipped" in data:
        SETTINGS["camera_flipped"] = data["camera_flipped"]
    if "tool_permissions" in data:
        SETTINGS["tool_permissions"].update(data["tool_permissions"])

    # Add these lines for devices and cursor
    if "cursor_sensitivity" in data:
        SETTINGS["cursor_sensitivity"] = data["cursor_sensitivity"]
    if "selected_mic" in data:
        SETTINGS["selected_mic"] = data["selected_mic"]
    if "selected_speaker" in data:
        SETTINGS["selected_speaker"] = data["selected_speaker"]
    if "selected_webcam" in data:
        SETTINGS["selected_webcam"] = data["selected_webcam"]

    save_settings()

    if audio_loop:
        audio_loop.update_permissions(SETTINGS["tool_permissions"])

    # Notify frontend to update devices live
    if sio:
        await sio.emit('settings', SETTINGS)

    return JSONResponse(status_code=200, content={"status": "success"})

# --- Environment Variables API ---

@app.get("/api/env/data")
async def get_env_data():
    vars_list = []
    if ENV_FILE_PATH.exists():
        lines = ENV_FILE_PATH.read_text(encoding="utf-8").splitlines()
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip()

                if len(value) >= 2 and ((value[0] == '"' and value[-1] == '"') or (value[0] == "'" and value[-1] == "'")):
                    value = value[1:-1]

                vars_list.append({"key": key, "value": value})
    return {"vars": vars_list}

@app.post("/api/env/data")
async def update_env_data(data: dict):
    vars_list = data.get("vars", [])
    lines = []
    for item in vars_list:
        key = item.get("key", "").strip()
        value = item.get("value", "").strip()
        if key:
            if " " in value or "#" in value:
                if not (value.startswith('"') and value.endswith('"')) and not (value.startswith("'") and value.endswith("'")):
                    value = f'"{value}"'
            lines.append(f"{key}={value}")

    try:
        ENV_FILE_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
        load_dotenv(ENV_FILE_PATH, override=True)
        return JSONResponse(status_code=200, content={"status": "success", "message": ".env updated."})
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})

@app.on_event("shutdown")
async def shutdown_event():
    global telegram_bot

    print("[SERVER] Shutting down integrations...")

    if telegram_bot:
        await telegram_bot.stop()
        telegram_bot = None

    try:
        from plugins.routines import stop_scheduler as stop_routines_scheduler
        stop_routines_scheduler()
    except Exception as exc:
        print(f"[SERVER] Could not stop routines scheduler cleanly: {exc}")

    print("[SERVER] Integrations stopped.")

if __name__ == "__main__":
    uvicorn.run(
        "server:app_socketio",
        host="127.0.0.1",
        port=8000,
        reload=False, # Reload enabled causes spawn of worker which might miss the event loop policy patch
        loop="asyncio",
        reload_excludes=["temp_cad_gen.py", "output.stl", "*.stl"]
    )
