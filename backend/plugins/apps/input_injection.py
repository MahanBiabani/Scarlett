import asyncio
import json
import os
import shutil
import struct
import subprocess
import sys

from . import gnome, keys, window_control
from .errors import WindowError

IS_WINDOWS = sys.platform == "win32"

MAX_WHEEL_NOTCHES = 10

WIN_BUTTON_FLAGS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010),
                    "middle": (0x0020, 0x0040)}
WIN_MOUSEEVENTF_ABSOLUTE = 0x8000
WIN_MOUSEEVENTF_WHEEL = 0x0800
WIN_MOUSEEVENTF_HWHEEL = 0x1000
WIN_KEYEVENTF_UNICODE = 0x0004
WIN_KEYEVENTF_KEYUP = 0x0002

YDOTOOL_CLICK = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}
X11_BUTTON = {"left": 1, "middle": 2, "right": 3}

MOVE_HINTS = ("On Wayland install ydotool (with ydotoold running) or dotool; "
              "on Hyprland hyprctl is used automatically and on X11 pyautogui/xdotool.")
CLICK_HINTS = ("On Wayland install wlrctl (Hyprland and other wlroots compositors), "
               "ydotool (with ydotoold running) or dotool; on X11 pyautogui/xdotool.")
SCROLL_HINTS = ("On Wayland install wlrctl (Hyprland and other wlroots compositors) or "
                "dotool - ydotool 1.0 cannot scroll; on X11 pyautogui/xdotool.")
TYPE_HINTS = ("On Wayland install wtype or wlrctl, or ydotool (with ydotoold running); "
              "on X11 pyautogui/xdotool.")


def utf16_units(ch):
    raw = ch.encode("utf-16-le")
    return list(struct.unpack(f"<{len(raw) // 2}H", raw))


def win_abs(x, y, geometry):
    ox, oy, width, height = geometry

    def clamp(value):
        return max(0, min(65535, value))

    return (clamp(round((x - ox) * 65536 / max(1, width))),
            clamp(round((y - oy) * 65536 / max(1, height))))


def direction_to_deltas(direction, notches):
    return {"up": (0, -notches), "down": (0, notches),
            "left": (-notches, 0), "right": (notches, 0)}[direction]


def needs_clipboard(text):
    return any(ord(ch) > 0xFF for ch in text)


def aggregate(action, errors, hints):
    tried = "; ".join(dict.fromkeys(errors))
    return f"Could not {action}. Tried: {tried}. {hints}"


_WIN_API = None


def _win_api():
    global _WIN_API
    if _WIN_API is None:
        import ctypes
        from ctypes import wintypes

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

        class INPUTUNION(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("union",)
            _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        _WIN_API = (ctypes, wintypes, INPUT, MOUSEINPUT, KEYBDINPUT, user32)
    return _WIN_API


def _win_geometry():
    ctypes, wintypes, _, _, _, user32 = _win_api()
    return tuple(user32.GetSystemMetrics(index) for index in (76, 77, 78, 79))


def _win_send(events):
    ctypes, _, INPUT, _, _, user32 = _win_api()
    array = (INPUT * len(events))(*events)
    if user32.SendInput(len(events), array, ctypes.sizeof(INPUT)) != len(events):
        raise WindowError("Windows rejected the synthetic input (SendInput failed).")


def _win_mouse_event(flags, dx=0, dy=0, data=0):
    _, _, INPUT, MOUSEINPUT, _, _ = _win_api()
    event = INPUT()
    event.type = 0
    event.mi = MOUSEINPUT(int(dx), int(dy), int(data) & 0xFFFFFFFF, flags, 0, None)
    return event


def _win_key_event(vk=0, scan=0, flags=0):
    _, _, INPUT, _, KEYBDINPUT, _ = _win_api()
    event = INPUT()
    event.type = 1
    event.ki = KEYBDINPUT(int(vk), int(scan) & 0xFFFF, flags, 0, None)
    return event


def _win_click(x, y, button, double):
    down, up = WIN_BUTTON_FLAGS[button]
    dx, dy = win_abs(x, y, _win_geometry())
    events = [_win_mouse_event(0x0001 | WIN_MOUSEEVENTF_ABSOLUTE, dx, dy)]
    for _ in range(2 if double else 1):
        events.append(_win_mouse_event(down))
        events.append(_win_mouse_event(up))
    _win_send(events)


def _win_scroll(x, y, dx, dy):
    events = []
    if x is not None:
        ax, ay = win_abs(x, y, _win_geometry())
        events.append(_win_mouse_event(0x0001 | WIN_MOUSEEVENTF_ABSOLUTE, ax, ay))
    if dy:
        events.append(_win_mouse_event(WIN_MOUSEEVENTF_WHEEL, data=dy * 120))
    if dx:
        events.append(_win_mouse_event(WIN_MOUSEEVENTF_HWHEEL, data=dx * 120))
    if events:
        _win_send(events)


def _win_type(text):
    events = []
    for ch in text:
        if ch in ("\n", "\r"):
            events.append(_win_key_event(vk=0x0D))
            events.append(_win_key_event(vk=0x0D, flags=WIN_KEYEVENTF_KEYUP))
        elif ch == "\t":
            events.append(_win_key_event(vk=0x09))
            events.append(_win_key_event(vk=0x09, flags=WIN_KEYEVENTF_KEYUP))
        else:
            for unit in utf16_units(ch):
                events.append(_win_key_event(scan=unit, flags=WIN_KEYEVENTF_UNICODE))
                events.append(_win_key_event(scan=unit, flags=WIN_KEYEVENTF_UNICODE | WIN_KEYEVENTF_KEYUP))
    _win_send(events)


def _run(argv, stdin=None):
    try:
        result = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    lines = (result.stderr or result.stdout or "").strip().splitlines()
    detail = lines[0][:200] if lines else f"exit code {result.returncode}"
    return result.returncode == 0, detail


def _is_wayland():
    return bool(os.environ.get("WAYLAND_DISPLAY")) or \
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"


def _is_x11():
    return not IS_WINDOWS and not _is_wayland() and bool(os.environ.get("DISPLAY"))


def _safe_backend():
    try:
        return window_control._backend()
    except WindowError:
        return ""


def _try_extension(op, x, y, extra):
    try:
        gnome.input_op(op, x, y, json.dumps(extra))
        return None
    except WindowError as e:
        return str(e)


def _hypr_movecursor(x, y):
    try:
        if window_control._hyprctl("dispatch", "hl.dsp.no_op()") == "ok":
            call = (f"hl.dsp.cursor.move({{ x = {int(x)}, y = {int(y)} }})",)
        else:
            call = ("movecursor", str(int(x)), str(int(y)))
        reply = window_control._hyprctl("dispatch", *call)
    except WindowError as e:
        return False, str(e)
    if reply != "ok":
        return False, f"Hyprland refused to move the cursor: {reply}"
    if shutil.which("wlrctl"):
        _run(["wlrctl", "pointer", "move", "1", "0"])
        _run(["wlrctl", "pointer", "move", "-1", "0"])
    return True, ""


def _pyautogui(action, *args):
    try:
        import pyautogui
        getattr(pyautogui, action)(*args)
        return True, ""
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def _first_working(attempts):
    errors = []
    for label, attempt in attempts:
        try:
            ok, detail = attempt()
        except WindowError as e:
            ok, detail = False, str(e)
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        if ok:
            return []
        errors.append(f"{label} ({detail})" if detail else label)
    return errors


def _move_attempts(x, y):
    attempts = []
    if _is_x11():
        attempts.append(("pyautogui.moveTo", lambda: _pyautogui("moveTo", int(x), int(y))))
        if shutil.which("xdotool"):
            attempts.append(("xdotool mousemove",
                             lambda: _run(["xdotool", "mousemove", str(int(x)), str(int(y))])))
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        attempts.append(("hyprctl dispatch movecursor", lambda: _hypr_movecursor(x, y)))
    if shutil.which("ydotool"):
        attempts.append(("ydotool mousemove -a",
                         lambda: _run(["ydotool", "mousemove", "-a", str(int(x)), str(int(y))])))
        attempts.append(("ydotool mousemove --absolute",
                         lambda: _run(["ydotool", "mousemove", "--absolute",
                                       "-x", str(int(x)), "-y", str(int(y))])))
    if shutil.which("dotool"):
        attempts.append(("dotool mousemoveabs",
                         lambda: _run(["dotool"], stdin=f"mousemoveabs {int(x)} {int(y)}\n")))
    return attempts


def _click_attempts(button):
    attempts = []
    if _is_x11():
        attempts.append(("pyautogui.click",
                         lambda: _pyautogui("click", button=button)))
        if shutil.which("xdotool"):
            attempts.append(("xdotool click",
                             lambda: _run(["xdotool", "click", str(X11_BUTTON[button])])))
    if shutil.which("wlrctl"):
        attempts.append(("wlrctl pointer click",
                         lambda: _run(["wlrctl", "pointer", "click", button])))
    if shutil.which("ydotool"):
        attempts.append(("ydotool click",
                         lambda: _run(["ydotool", "click", YDOTOOL_CLICK[button]])))
    if shutil.which("dotool"):
        attempts.append(("dotool mouseclick",
                         lambda: _run(["dotool"], stdin=f"mouseclick {X11_BUTTON[button]}\n")))
    return attempts


def _scroll_attempts(dx, dy):
    attempts = []
    if _is_x11():
        if dy:
            attempts.append(("pyautogui.scroll", lambda: _pyautogui("scroll", -dy)))
        if dx:
            attempts.append(("pyautogui.hscroll", lambda: _pyautogui("hscroll", dx)))
        if shutil.which("xdotool"):
            def xdotool_wheel(axis, amount):
                code = {(-1, 0): 4, (1, 0): 5, (0, -1): 6, (0, 1): 7}[(axis, amount)]
                return _run(["xdotool", "click", "--repeat", str(abs(amount)), str(code)])
            if dy:
                attempts.append(("xdotool wheel", lambda: xdotool_wheel(0, dy)))
            if dx:
                attempts.append(("xdotool wheel", lambda: xdotool_wheel(1, dx)))
    if shutil.which("wlrctl"):
        attempts.append(("wlrctl pointer scroll",
                         lambda: _run(["wlrctl", "pointer", "scroll", str(dy), str(dx)])))
    if shutil.which("dotool"):
        attempts.append(("dotool wheel",
                         lambda: _run(["dotool"], stdin=f"wheel {dy} {dx}\n")))
    return attempts


def _type_attempts(text):
    attempts = []
    if _is_x11():
        if shutil.which("xdotool"):
            attempts.append(("xdotool type",
                             lambda: _run(["xdotool", "type", "--delay", "12", "--", text])))
        attempts.append(("pyautogui.write", lambda: _pyautogui("write", text, interval=0.01)))
    if shutil.which("wtype"):
        attempts.append(("wtype", lambda: _run(["wtype", "-s", "500", text])))
    if shutil.which("wlrctl"):
        attempts.append(("wlrctl keyboard type",
                         lambda: _run(["wlrctl", "keyboard", "type", text])))
    if shutil.which("ydotool"):
        attempts.append(("ydotool type", lambda: _run(["ydotool", "type", text])))
    if shutil.which("dotool"):
        attempts.append(("dotool type", lambda: _run(["dotool"], stdin=f"type {text}\n")))
    return attempts


def wtype_command(names):
    argv = ["wtype", "-s", "100"]
    held = [name for name in names if name in keys.MODIFIERS]
    for name in held:
        argv += ["-M", keys.KEYS[name][0]]
    for name in names:
        if name not in keys.MODIFIERS:
            argv += ["-k", keys.KEYS[name][0]]
    for name in reversed(held):
        argv += ["-m", keys.KEYS[name][0]]
    return argv


def ydotool_command(names):
    codes = [keys.KEYS[name][1] for name in names]
    return (["ydotool", "key"] + [f"{code}:1" for code in codes]
            + [f"{code}:0" for code in reversed(codes)])


def _press_attempts(names):
    attempts = []
    if _is_x11():
        if shutil.which("xdotool"):
            combo = "+".join("super" if n == "super" else keys.KEYS[n][0] for n in names)
            attempts.append(("xdotool key", lambda: _run(["xdotool", "key", combo])))
        attempts.append(("pyautogui.hotkey", lambda: _pyautogui(
            "hotkey", *("win" if n == "super" else n for n in names))))
    wayland = []
    if shutil.which("wtype"):
        wayland.append(("wtype", lambda: _run(wtype_command(names))))
    raw = []
    if shutil.which("ydotool"):
        raw.append(("ydotool key", lambda: _run(ydotool_command(names))))
    if shutil.which("dotool"):
        chord = "+".join(f"k:{keys.KEYS[n][1]}" for n in names)
        raw.append(("dotool key", lambda: _run(["dotool"], stdin=f"key {chord}\n")))
    return attempts + (raw + wayland if "super" in names else wayland + raw)


def _press_sync(names):
    if IS_WINDOWS:
        codes = [keys.KEYS[name][2] for name in names]
        _win_send([_win_key_event(vk=code) for code in codes]
                  + [_win_key_event(vk=code, flags=WIN_KEYEVENTF_KEYUP) for code in reversed(codes)])
        return

    errors = []
    if _safe_backend() == "gnome":
        error = _try_extension("keys", -1, -1, {"keysyms": [keys.KEYS[n][3] for n in names]})
        if error is None:
            return
        errors.append(f"GNOME extension: {error}")

    press_errors = _first_working(_press_attempts(names))
    if press_errors:
        raise WindowError(aggregate("press the keys", errors + press_errors, TYPE_HINTS))


def _click_sync(x, y, button, double):
    if IS_WINDOWS:
        _win_click(x, y, button, double)
        return

    errors = []
    if _safe_backend() == "gnome":
        error = _try_extension("click", x, y, {"button": button, "clicks": 2 if double else 1})
        if error is None:
            return
        errors.append(f"GNOME extension: {error}")

    move_errors = errors + _first_working(_move_attempts(x, y))
    if move_errors:
        raise WindowError(aggregate(f"move the cursor to ({int(x)}, {int(y)})", move_errors, MOVE_HINTS))
    click_errors = _first_working(_click_attempts(button))
    if click_errors:
        raise WindowError(aggregate("click", click_errors, CLICK_HINTS))


def _scroll_sync(x, y, dx, dy):
    if IS_WINDOWS:
        _win_scroll(x, y, dx, dy)
        return

    errors = []
    if _safe_backend() == "gnome":
        error = _try_extension("scroll", -1 if x is None else x, -1 if y is None else y,
                               {"dx": dx, "dy": dy})
        if error is None:
            return
        errors.append(f"GNOME extension: {error}")

    if x is not None:
        move_errors = errors + _first_working(_move_attempts(x, y))
        if move_errors:
            raise WindowError(aggregate(f"move the cursor to ({int(x)}, {int(y)})", move_errors, MOVE_HINTS))
    scroll_errors = _first_working(_scroll_attempts(dx, dy))
    if scroll_errors:
        raise WindowError(aggregate("scroll", errors + scroll_errors, SCROLL_HINTS))


def _type_sync(text):
    if IS_WINDOWS:
        _win_type(text)
        return ""

    errors = []
    if _safe_backend() == "gnome":
        error = _try_extension("type", -1, -1, {"text": text})
        if error is None:
            if needs_clipboard(text):
                return (" Text was typed by copying it to the clipboard and pasting; "
                        "the previous clipboard content is gone.")
            return ""
        errors.append(f"GNOME extension: {error}")

    type_errors = _first_working(_type_attempts(text))
    if type_errors:
        raise WindowError(aggregate("type", errors + type_errors, TYPE_HINTS))
    return ""


async def click(x, y, button="left", double=False):
    await asyncio.to_thread(_click_sync, x, y, button, double)


async def scroll(x, y, dx, dy):
    await asyncio.to_thread(_scroll_sync, x, y, dx, dy)


async def type_text(text):
    return await asyncio.to_thread(_type_sync, text)


async def press(names):
    await asyncio.to_thread(_press_sync, names)
