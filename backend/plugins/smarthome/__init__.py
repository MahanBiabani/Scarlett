import asyncio

from plugins.base import tool
from .bus import bus

HUES = {"red": 0, "orange": 30, "yellow": 60, "green": 120, "cyan": 180,
        "blue": 240, "purple": 280, "pink": 320}


def _schema(required, **props):
    return {"type": "OBJECT", "required": required,
            "properties": {k: {"type": t, "description": d} for k, (t, d) in props.items()}}


@tool(name="list_smart_devices", description="Lists smart lights, doors and robots.",
      parameters={"type": "OBJECT", "properties": {}})
async def list_smart_devices(ctx, fc):
    bus.start()
    await asyncio.sleep(1)  # let retained messages arrive on first use
    if bus.error and not bus.devices:
        return bus.error
    lines = [f"{d['alias']} (id: {d['id']}, type: {d['type']}, "
             f"{'online' if d['online'] else 'offline'}, {'on/open' if d['is_on'] else 'off/closed'})"
             for d in bus.list()]
    return "\n".join(lines) or "No devices found."


@tool(name="control_light", description="Controls a smart light.",
      parameters=_schema(["target", "action"],
                         target=("STRING", "Device id from list_smart_devices."),
                         action=("STRING", "'turn_on', 'turn_off' or 'set'."),
                         brightness=("INTEGER", "0-100"),
                         color=("STRING", "red, orange, yellow, green, cyan, blue, purple, pink or white")))
async def control_light(ctx, fc):
    a = fc.args
    cmd = {}
    if a["action"] in ("turn_on", "turn_off"):
        cmd["on"] = a["action"] == "turn_on"
    elif a["action"] != "set":
        return f"Unknown action '{a['action']}'."
    dev = bus.devices.get(a["target"], {})
    if a.get("brightness") is not None:
        if not dev.get("has_brightness"):
            return "This light has no brightness control. Nothing was changed."
        cmd["brightness"] = max(0, min(100, int(a["brightness"])))
    if a.get("color"):
        color = a["color"].lower()
        if not dev.get("has_color") or color not in [*HUES, "white"]:
            return f"Colour '{color}' is not supported here. Nothing was changed."
        cmd["hue"], cmd["sat"] = HUES.get(color, 0), 0 if color == "white" else 100
    if not cmd:
        return "Nothing to change."
    ok, msg = await bus.command(a["target"], "light", cmd)
    return f"{'Done' if ok else 'Failed'}: {msg}"


@tool(name="control_door", description="Opens or closes a smart door lock.",
      parameters=_schema(["target", "action"],
                         target=("STRING", "Device id from list_smart_devices."),
                         action=("STRING", "'open_door' or 'close_door'.")),
      requires_confirmation=True)
async def control_door(ctx, fc):
    action = fc.args["action"]
    if action not in ("open_door", "close_door"):
        return f"Unknown action '{action}'."
    ok, msg = await bus.command(fc.args["target"], "door", {"on": action == "open_door"})
    return f"{'Done' if ok else 'Failed'}: {msg}"


@tool(name="move_robot", description="Moves a robot.",
      parameters=_schema(["robot", "direction", "duration"],
                         robot=("STRING", "Robot id from list_smart_devices."),
                         direction=("STRING", "forward, backward, left, right or stop"),
                         duration=("NUMBER", "Seconds (0 for stop).")))
async def move_robot(ctx, fc):
    a = fc.args
    if a["direction"] not in ("forward", "backward", "left", "right", "stop"):
        return "Invalid direction."
    ok, msg = await bus.command(a["robot"], "robot",
                                {"direction": a["direction"], "duration": float(a["duration"])})
    return f"{'Done' if ok else 'Failed'}: {msg}"
