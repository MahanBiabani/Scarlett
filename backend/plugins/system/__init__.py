"""
System control plugin: volume, brightness, power actions, radios, media keys
and a quick system health summary.

Linux is the best-supported path (pactl/amixer, brightnessctl, nmcli,
bluetoothctl, playerctl, loginctl). Windows and macOS get the subset their
built-in tools allow. Every backend is detected at call time so a missing
tool produces a clear message instead of breaking the plugin import.
"""

import asyncio
import platform
import shutil
import subprocess
import time

import psutil

from plugins.base import tool

SYSTEM = platform.system()


async def _run(command, timeout=20):
    """Runs a command without blocking the event loop."""
    def _inner():
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout)

    return await asyncio.to_thread(_inner)


def _need(command: str) -> bool:
    return shutil.which(command) is not None


@tool(
    name="get_system_status",
    description=(
        "Reports the machine's health: CPU load, memory, disk, battery, uptime and hostname. "
        "Use for 'how's my PC doing?', 'is the CPU busy?', 'how much disk space is left?'."
    ),
    parameters={"type": "OBJECT", "properties": {}},
)
async def get_system_status(ctx, fc):
    cpu = psutil.cpu_percent(interval=0.4)
    memory = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\" if SYSTEM == "Windows" else "/")
    uptime = time.time() - psutil.boot_time()

    days, remainder = divmod(int(uptime), 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60

    lines = [
        f"Host: {platform.node()} ({SYSTEM} {platform.release()})",
        f"CPU: {cpu:.0f}% across {psutil.cpu_count()} cores",
        f"Memory: {memory.percent:.0f}% used ({memory.used / 1024 ** 3:.1f} GB of {memory.total / 1024 ** 3:.1f} GB)",
        f"Disk: {disk.percent:.0f}% used ({disk.free / 1024 ** 3:.1f} GB free of {disk.total / 1024 ** 3:.1f} GB)",
        f"Uptime: {days}d {hours}h {minutes}m",
    ]

    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if battery is not None:
        state = "charging" if battery.power_plugged else "on battery"
        lines.append(f"Battery: {battery.percent:.0f}% ({state})")

    return "\n".join(lines)


async def _volume_level(level: int) -> str:
    if _need("pactl"):
        result = await _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"])
        if result.returncode == 0:
            return f"Volume set to {level}%."
        return f"pactl failed: {(result.stderr or '').strip()[:200]}"

    if _need("amixer"):
        result = await _run(["amixer", "sset", "Master", f"{level}%"])
        if result.returncode == 0:
            return f"Volume set to {level}%."
        return f"amixer failed: {(result.stderr or '').strip()[:200]}"

    if SYSTEM == "Darwin":
        result = await _run(["osascript", "-e", f"set volume output volume {level}"])
        if result.returncode == 0:
            return f"Volume set to {level}%."
        return f"osascript failed: {(result.stderr or '').strip()[:200]}"

    if SYSTEM == "Windows":
        try:
            from ctypes import cast, POINTER

            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        except ImportError:
            return "Volume control on Windows needs the optional 'pycaw' package (pip install pycaw)."

        def _set():
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMasterVolumeLevelScalar(level / 100, None)

        await asyncio.to_thread(_set)
        return f"Volume set to {level}%."

    return "No supported volume backend was found on this system."


@tool(
    name="set_volume",
    description="Sets the system output volume to a percentage between 0 and 100.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "level": {
                "type": "INTEGER",
                "description": "Target volume, 0-100.",
            }
        },
        "required": ["level"],
    },
)
async def set_volume(ctx, fc):
    try:
        level = int(fc.args.get("level"))
    except (TypeError, ValueError):
        return "Give me a volume level between 0 and 100."
    level = max(0, min(100, level))
    return await _volume_level(level)


@tool(
    name="set_brightness",
    description="Sets the screen brightness to a percentage between 0 and 100.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "level": {
                "type": "INTEGER",
                "description": "Target brightness, 0-100.",
            }
        },
        "required": ["level"],
    },
)
async def set_brightness(ctx, fc):
    try:
        level = int(fc.args.get("level"))
    except (TypeError, ValueError):
        return "Give me a brightness level between 0 and 100."
    level = max(0, min(100, level))

    if _need("brightnessctl"):
        result = await _run(["brightnessctl", "set", f"{level}%"])
        if result.returncode == 0:
            return f"Brightness set to {level}%."
        return f"brightnessctl failed: {(result.stderr or '').strip()[:200]}"

    if SYSTEM == "Windows":
        script = (
            "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
            f".WmiSetBrightness(1,{level})"
        )
        result = await _run(["powershell", "-NoProfile", "-Command", script])
        if result.returncode == 0:
            return f"Brightness set to {level}%."
        return f"Brightness change failed: {(result.stderr or '').strip()[:200]}"

    return "No supported brightness backend was found (install brightnessctl on Linux)."


@tool(
    name="power_action",
    description=(
        "Performs a system power action: lock the screen, suspend, reboot or shut down. "
        "Reboot and shutdown are destructive - only use them when the user explicitly asks."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "One of: 'lock', 'suspend', 'reboot', 'shutdown'.",
                "enum": ["lock", "suspend", "reboot", "shutdown"],
            }
        },
        "required": ["action"],
    },
    requires_confirmation=True,
)
async def power_action(ctx, fc):
    action = (fc.args.get("action") or "").strip().lower()

    if action == "lock":
        if SYSTEM == "Windows":
            result = await _run(["rundll32.exe", "user32.dll,LockWorkStation"])
        elif SYSTEM == "Darwin":
            result = await _run(["pmset", "displaysleepnow"])
        elif _need("loginctl"):
            result = await _run(["loginctl", "lock-session"])
        else:
            result = await _run(["xdg-screensaver", "lock"])
        return "Screen locked." if result.returncode == 0 else f"Couldn't lock the screen: {(result.stderr or '').strip()[:200]}"

    if action == "suspend":
        if SYSTEM == "Windows":
            result = await _run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        elif SYSTEM == "Darwin":
            result = await _run(["pmset", "sleepnow"])
        else:
            result = await _run(["systemctl", "suspend"])
        return "Suspending." if result.returncode == 0 else f"Couldn't suspend: {(result.stderr or '').strip()[:200]}"

    if action in ("reboot", "shutdown"):
        if SYSTEM == "Windows":
            flag = "/r" if action == "reboot" else "/s"
            result = await _run(["shutdown", flag, "/t", "5"])
        elif SYSTEM == "Darwin":
            verb = "restart" if action == "reboot" else "shut down"
            result = await _run(["osascript", "-e", f'tell app "System Events" to {verb}'])
        else:
            result = await _run(["systemctl", "reboot" if action == "reboot" else "poweroff"])
        return f"{action.capitalize()} requested." if result.returncode == 0 else f"Couldn't {action}: {(result.stderr or '').strip()[:200]}"

    return "Unknown power action. Use lock, suspend, reboot or shutdown."


@tool(
    name="toggle_wifi",
    description="Turns the Wi-Fi radio on or off.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "state": {
                "type": "STRING",
                "description": "'on' or 'off'.",
                "enum": ["on", "off"],
            }
        },
        "required": ["state"],
    },
    requires_confirmation=True,
)
async def toggle_wifi(ctx, fc):
    state = (fc.args.get("state") or "").strip().lower()
    if state not in ("on", "off"):
        return "Say whether Wi-Fi should be 'on' or 'off'."

    if _need("nmcli"):
        result = await _run(["nmcli", "radio", "wifi", state])
    elif SYSTEM == "Windows":
        result = await _run(
            ["netsh", "interface", "set", "interface", "Wi-Fi", f"admin={'enabled' if state == 'on' else 'disabled'}"]
        )
    elif SYSTEM == "Darwin" and _need("networksetup"):
        result = await _run(["networksetup", "-setairportpower", "en0", state])
    else:
        return "No supported Wi-Fi backend was found."

    return f"Wi-Fi turned {state}." if result.returncode == 0 else f"Couldn't change Wi-Fi: {(result.stderr or '').strip()[:200]}"


@tool(
    name="toggle_bluetooth",
    description="Turns the Bluetooth radio on or off.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "state": {
                "type": "STRING",
                "description": "'on' or 'off'.",
                "enum": ["on", "off"],
            }
        },
        "required": ["state"],
    },
    requires_confirmation=True,
)
async def toggle_bluetooth(ctx, fc):
    state = (fc.args.get("state") or "").strip().lower()
    if state not in ("on", "off"):
        return "Say whether Bluetooth should be 'on' or 'off'."

    if _need("bluetoothctl"):
        result = await _run(["bluetoothctl", "power", state])
    elif SYSTEM == "Darwin" and _need("blueutil"):
        result = await _run(["blueutil", "--power", "1" if state == "on" else "0"])
    else:
        return "No supported Bluetooth backend was found."

    return f"Bluetooth turned {state}." if result.returncode == 0 else f"Couldn't change Bluetooth: {(result.stderr or '').strip()[:200]}"


@tool(
    name="media_control",
    description="Controls media playback globally: play/pause, next track, previous track, or stop.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "One of: 'play_pause', 'next', 'previous', 'stop'.",
                "enum": ["play_pause", "next", "previous", "stop"],
            }
        },
        "required": ["action"],
    },
)
async def media_control(ctx, fc):
    action = (fc.args.get("action") or "").strip().lower()
    commands = {
        "play_pause": "play-pause",
        "next": "next",
        "previous": "previous",
        "stop": "stop",
    }
    if action not in commands:
        return "Use play_pause, next, previous or stop."

    if _need("playerctl"):
        result = await _run(["playerctl", commands[action]])
        if result.returncode == 0:
            return f"Media: {action.replace('_', ' ')}."
        return f"No active media player responded ({(result.stderr or '').strip()[:150]})."

    keys = {"play_pause": "playpause", "next": "nexttrack", "previous": "prevtrack", "stop": "stop"}
    try:
        import pyautogui
    except Exception as exc:
        return f"Global media control isn't available here: {exc}"

    def _press():
        pyautogui.press(keys[action])

    await asyncio.to_thread(_press)
    return f"Media: {action.replace('_', ' ')}."
