"""Window control on GNOME, through the bundled Shell extension.

Mutter gives outside processes no window API, so the extension in
gnome-extension/ runs inside GNOME Shell and exposes one over D-Bus.
"""
import json

from .errors import WindowError

EXTENSION_UUID = "scarlett-windows@scarlett"
PATH = "/org/scarlett/WindowControl"
INTERFACE = "org.scarlett.WindowControl"


def _call(method, signature="", body=()):
    try:
        from jeepney import DBusAddress, MessageType, new_method_call
        from jeepney.io.blocking import open_dbus_connection
    except ImportError as e:
        raise WindowError("Window control on GNOME needs the Python package 'jeepney'.") from e

    address = DBusAddress(PATH, bus_name="org.gnome.Shell", interface=INTERFACE)
    with open_dbus_connection(bus="SESSION") as conn:
        reply = conn.send_and_get_reply(
            new_method_call(address, method, signature or None, body), timeout=5)
    if reply.header.message_type == MessageType.error:
        detail = reply.body[0] if reply.body else "unknown error"
        raise WindowError(
            f"GNOME Shell did not answer ({detail}). Install and enable the "
            f"'{EXTENSION_UUID}' extension, then log out and in again.")
    return reply.body[0]


def list_windows():
    return json.loads(_call("List"))


def action(window_id, name, workspace):
    error = _call("Action", "sss", (window_id, name, workspace))
    if error:
        raise WindowError(error)


def input_op(op, x, y, extra):
    """Click, scroll or type through the extension's virtual input devices.

    `extra` is a JSON blob (button/clicks, dx/dy or text) so one method
    serves all input ops. Raises WindowError with the extension's message
    on failure.
    """
    error = _call("Input", "sddss", (op, float(x), float(y), extra))
    if error:
        raise WindowError(error)
