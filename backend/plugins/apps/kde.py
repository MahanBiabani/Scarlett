"""Window control on KDE Plasma 5 and 6, through short-lived KWin scripts.

Each request loads a script into KWin over D-Bus. The script does the work
and sends its result back to this process with callDBus.
"""
import json
import os
import tempfile
import time
import uuid

from .errors import WindowError

INTERFACE = "org.scarlett.WindowControl"
TIMEOUT = 5

# `request` is prepended as a JSON literal, so no value is ever read as code.
SCRIPT = """
(function () {
    function reply(data) {
        data.token = request.token;
        callDBus(request.service, "/", request.iface, "reply", JSON.stringify(data));
    }
    try {
        var plasma6 = typeof workspace.windowList === "function";
        var windows = (plasma6 ? workspace.windowList() : workspace.clientList())
            .filter(function (w) { return (w.normalWindow || w.dialog) && !w.skipTaskbar; });

        if (request.action === "list") {
            reply({windows: windows.map(function (w) {
                var desktop = plasma6
                    ? (w.desktops.length ? w.desktops[0].x11DesktopNumber : "all")
                    : (w.onAllDesktops ? "all" : w.desktop);
                return {id: String(w.internalId), app: String(w.resourceClass),
                        title: String(w.caption), workspace: String(desktop)};
            })});
            return;
        }

        var w = windows.filter(function (c) { return String(c.internalId) === request.id; })[0];
        if (!w) throw new Error("The window is gone. Call list_windows again.");

        if (request.action === "focus") {
            w.minimized = false;
            if (plasma6) workspace.activeWindow = w; else workspace.activeClient = w;
        } else if (request.action === "fullscreen") {
            if (!w.fullScreenable) throw new Error("This window cannot be fullscreened.");
            w.fullScreen = !w.fullScreen;
        } else if (request.action === "minimize") {
            if (!w.minimizable) throw new Error("This window cannot be minimized.");
            w.minimized = true;
        } else if (request.action === "close") {
            w.closeWindow();
        } else if (request.action === "move_to_workspace") {
            var n = Number(request.workspace);
            var count = plasma6 ? workspace.desktops.length : workspace.desktops;
            if (!(n >= 1 && n <= count && Math.floor(n) === n))
                throw new Error("There is no desktop " + request.workspace + ".");
            if (plasma6) w.desktops = [workspace.desktops[n - 1]]; else w.desktop = n;
        }
        reply({});
    } catch (e) {
        reply({error: e.message});
    }
})();
"""


def _run_script(action_name, **extra):
    try:
        from jeepney import DBusAddress, HeaderFields, MessageType, new_method_call, new_method_return
        from jeepney.io.blocking import open_dbus_connection
    except ImportError as e:
        raise WindowError("Window control on KDE needs the Python package 'jeepney'.") from e

    scripting = DBusAddress("/Scripting", bus_name="org.kde.KWin",
                            interface="org.kde.kwin.Scripting")
    token = uuid.uuid4().hex
    plugin = f"scarlett-{token}"

    with open_dbus_connection(bus="SESSION") as conn:
        def call(method, signature, *body):
            reply = conn.send_and_get_reply(
                new_method_call(scripting, method, signature, body), timeout=TIMEOUT)
            if reply.header.message_type == MessageType.error:
                raise WindowError(f"KWin refused {method}: {reply.body[0] if reply.body else ''}")
            return reply.body

        request = {"token": token, "service": conn.unique_name, "iface": INTERFACE,
                   "action": action_name, **extra}
        fd, path = tempfile.mkstemp(suffix=".js", dir=os.environ.get("XDG_RUNTIME_DIR"))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f"var request = {json.dumps(request)};\n{SCRIPT}")
            if call("loadScript", "ss", path, plugin)[0] < 0:
                raise WindowError("KWin could not load the script.")
            try:
                # Not waiting for the reply here: the script's own call may
                # arrive first and would be dropped.
                conn.send(new_method_call(scripting, "start"))
                deadline = time.monotonic() + TIMEOUT
                while True:
                    message = conn.receive(timeout=max(0, deadline - time.monotonic()))
                    fields = message.header.fields
                    if (message.header.message_type != MessageType.method_call
                            or fields.get(HeaderFields.interface) != INTERFACE):
                        continue
                    data = json.loads(message.body[0])
                    if data.get("token") != token:
                        continue
                    conn.send(new_method_return(message))
                    break
            except TimeoutError as e:
                raise WindowError("KWin did not answer in time.") from e
            finally:
                call("unloadScript", "s", plugin)
        finally:
            os.unlink(path)

    if "error" in data:
        raise WindowError(data["error"])
    return data


def list_windows():
    return _run_script("list")["windows"]


def action(window_id, name, workspace):
    _run_script(name, id=window_id, workspace=workspace)
