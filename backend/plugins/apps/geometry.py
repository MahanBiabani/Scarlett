"""Where the last screenshot sits on the desktop, in input coordinates.

The model addresses a screenshot on a 0-1000 grid. Input APIs use the
desktop layout, which differs from image pixels on scaled (HiDPI) screens
and can have a negative origin with several monitors.
"""
import json
import os
import subprocess
import sys

GRID = 1000
_last = None  # (x, y, width, height) covered by the last screenshot


def union(rects):
    left = min(r[0] for r in rects)
    top = min(r[1] for r in rects)
    right = max(r[0] + r[2] for r in rects)
    bottom = max(r[1] + r[3] for r in rects)
    return left, top, right - left, bottom - top


def hyprland_rects(monitors):
    rects = []
    for m in monitors:
        if m.get("disabled"):
            continue
        w, h = m["width"] / m["scale"], m["height"] / m["scale"]
        if m.get("transform", 0) % 2:  # rotated by 90 or 270 degrees
            w, h = h, w
        rects.append((m["x"], m["y"], w, h))
    return rects


def mutter_rects(monitors, logical, properties):
    """Parse org.gnome.Mutter.DisplayConfig.GetCurrentState (variants are
    (signature, value) pairs in jeepney)."""
    sizes = {}
    for spec, modes, _ in monitors:
        for mode in modes:
            if "is-current" in mode[6] and mode[6]["is-current"][1]:
                sizes[spec[0]] = (mode[1], mode[2])
    physical = properties.get("layout-mode", ("u", 1))[1] == 2
    rects = []
    for x, y, scale, transform, _, members, _ in logical:
        w, h = sizes[members[0][0]]
        if transform % 2:
            w, h = h, w
        if not physical:
            w, h = w / scale, h / scale
        rects.append((x, y, w, h))
    return rects


def _gnome_rects():
    from jeepney import DBusAddress, new_method_call
    from jeepney.io.blocking import open_dbus_connection

    address = DBusAddress("/org/gnome/Mutter/DisplayConfig",
                          bus_name="org.gnome.Mutter.DisplayConfig",
                          interface="org.gnome.Mutter.DisplayConfig")
    with open_dbus_connection(bus="SESSION") as conn:
        body = conn.send_and_get_reply(new_method_call(address, "GetCurrentState"), timeout=5).body
    return mutter_rects(*body[1:])


def _kde_rects():
    out = subprocess.run(["kscreen-doctor", "-j"], capture_output=True, text=True, timeout=5).stdout
    rects = []
    for o in json.loads(out)["outputs"]:
        if not o.get("enabled"):
            continue
        w, h = o["size"]["width"], o["size"]["height"]
        if o.get("rotation") in (2, 8):
            w, h = h, w
        rects.append((o["pos"]["x"], o["pos"]["y"], w / o["scale"], h / o["scale"]))
    return rects


def _query(image_size):
    if sys.platform == "win32":
        import ctypes
        metric = ctypes.windll.user32.GetSystemMetrics
        return metric(76), metric(77), metric(78), metric(79)
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    wayland = bool(os.environ.get("WAYLAND_DISPLAY"))
    try:
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            out = subprocess.run(["hyprctl", "-j", "monitors"], capture_output=True,
                                 text=True, timeout=5).stdout
            return union(hyprland_rects(json.loads(out)))
        if wayland and "GNOME" in desktop:
            return union(_gnome_rects())
        if wayland and "KDE" in desktop:
            return union(_kde_rects())
    except Exception as exc:
        print(f"[geometry] monitor layout unavailable ({exc}); assuming 1:1 pixels")
    return 0, 0, *image_size


def remember(image_size):
    global _last
    _last = _query(image_size)
    print(f"[geometry] screenshot {image_size} covers {_last}")


def to_screen(x, y):
    """0-1000 grid on the last screenshot -> desktop input coordinates."""
    from .errors import WindowError
    if _last is None:
        raise WindowError("Take a screenshot first.")
    if not (0 <= x <= GRID and 0 <= y <= GRID):
        raise WindowError("x and y must be between 0 and 1000, not pixels.")
    left, top, width, height = _last
    return (left + min(x / GRID * width, width - 1),
            top + min(y / GRID * height, height - 1))
