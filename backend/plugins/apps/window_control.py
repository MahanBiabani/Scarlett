"""List and control open windows on Windows, Hyprland, GNOME and KDE Plasma."""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys

from . import gnome, kde
from .errors import WindowError

IS_WINDOWS = sys.platform == "win32"
WORKSPACE_RE = re.compile(r"[A-Za-z0-9_:+\-]+")


# ---------------------------------------------------------------- Hyprland

def _hyprctl(*args):
    if not shutil.which("hyprctl"):
        raise WindowError("hyprctl was not found.")
    result = subprocess.run(["hyprctl", *args], capture_output=True, text=True, timeout=5)
    return result.stdout.strip()


def _hypr_list():
    return [
        {
            "id": c["address"],
            "app": c.get("class", ""),
            "title": c.get("title", ""),
            "workspace": c.get("workspace", {}).get("name", ""),
        }
        for c in json.loads(_hyprctl("-j", "clients"))
        if c.get("mapped", True) and (c.get("class") or c.get("title"))
    ]


def _dispatch(*args):
    reply = _hyprctl("dispatch", *args)
    if reply != "ok":
        raise WindowError(f"Hyprland refused the command: {reply}")


def _hypr_action(window_id, action, workspace):
    window = f'window = "address:{window_id}"'
    # Hyprland with a Lua config reads `dispatch` as Lua; older setups do not.
    if _hyprctl("dispatch", "hl.dsp.no_op()") == "ok":
        calls = {
            "focus": [f"hl.dsp.focus({{ {window} }})"],
            "fullscreen": [f'hl.dsp.window.fullscreen({{ mode = "fullscreen", {window} }})'],
            "close": [f"hl.dsp.window.close({{ {window} }})"],
            "move_to_workspace": [
                f'hl.dsp.window.move({{ workspace = "{workspace}", follow = false, {window} }})'
            ],
        }[action]
        for call in calls:
            _dispatch(call)
        return
    target = f"address:{window_id}"
    calls = {
        "focus": [("focuswindow", target)],
        # the legacy dispatcher only works on the focused window
        "fullscreen": [("focuswindow", target), ("fullscreen", "0")],
        "close": [("closewindow", target)],
        "move_to_workspace": [("movetoworkspacesilent", f"{workspace},{target}")],
    }[action]
    for call in calls:
        _dispatch(*call)


# ---------------------------------------------------------------- Windows

def _user32():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    for name in ("IsWindowVisible", "IsIconic", "IsZoomed", "SetForegroundWindow",
                 "GetWindowTextLengthW"):
        getattr(user32, name).argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    return user32, ctypes, wintypes


def _process_name(user32, ctypes, wintypes, hwnd):
    import psutil

    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name()
    except psutil.Error:
        return ""


def _win_list():
    user32, ctypes, wintypes = _user32()
    dwmapi = ctypes.WinDLL("dwmapi")
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def collect(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        tool_window = user32.GetWindowLongW(hwnd, -20) & 0x80  # WS_EX_TOOLWINDOW
        cloaked = wintypes.DWORD()  # hidden Store apps and other desktops
        dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if user32.IsWindowVisible(hwnd) and length and not tool_window and not cloaked.value:
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            if title.value != "Program Manager":
                windows.append({
                    "id": str(hwnd),
                    "app": _process_name(user32, ctypes, wintypes, hwnd),
                    "title": title.value,
                })
        return True

    user32.EnumWindows(callback_type(collect), 0)
    return windows


def _win_action(window_id, action, workspace):
    if action == "move_to_workspace":
        raise WindowError("Moving windows between virtual desktops is not supported on Windows.")
    user32 = _user32()[0]
    hwnd = int(window_id)
    if action == "close":
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: the app may ask to save
        return
    if action == "minimize":
        user32.ShowWindow(hwnd, 6)
        return
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # restore
    if action == "fullscreen":  # toggles maximized
        user32.ShowWindow(hwnd, 9 if user32.IsZoomed(hwnd) else 3)
    # Windows blocks focus stealing; a synthetic Alt press lifts the block.
    user32.keybd_event(0x12, 0, 0, 0)
    ok = user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)
    if not ok:
        raise WindowError("Windows did not allow the window to be focused.")


# ---------------------------------------------------------------- public API

def _backend():
    """Which window system this session runs: windows, hyprland, gnome or kde."""
    if IS_WINDOWS:
        return "windows"
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")
    if "GNOME" in desktops:
        return "gnome"
    if "KDE" in desktops:
        return "kde"
    raise WindowError(
        "Window control is only supported on Windows, Hyprland, GNOME and KDE Plasma.")


def _list():
    backend = _backend()
    if backend == "gnome":
        return gnome.list_windows()
    if backend == "kde":
        return kde.list_windows()
    return _win_list() if backend == "windows" else _hypr_list()


def _find(window_id):
    for window in _list():
        if window["id"] == window_id:
            return window
    raise WindowError("No open window has that id. Call list_windows again.")


def _control(window_id, action, workspace=""):
    if action == "move_to_workspace" and not WORKSPACE_RE.fullmatch(workspace):
        raise WindowError("Give a valid workspace, e.g. '3'.")
    backend = _backend()
    if action == "minimize" and backend == "hyprland":
        raise WindowError("Hyprland has no minimize.")
    window = _find(window_id)
    handler = {"windows": _win_action, "hyprland": _hypr_action,
               "gnome": gnome.action, "kde": kde.action}[backend]
    handler(window_id, action, workspace)
    return window


async def _run(func, *args):
    try:
        return await asyncio.to_thread(func, *args)
    except WindowError:
        raise
    except (OSError, KeyError, subprocess.SubprocessError, ValueError) as e:
        raise WindowError(str(e)) from e


async def list_windows():
    return await _run(_list)


async def find_window(window_id):
    return await _run(_find, window_id)


async def control(window_id, action, workspace=""):
    return await _run(_control, window_id, action, workspace)
