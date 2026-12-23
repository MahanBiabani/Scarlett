import json

from plugins.base import tool

from . import input_injection, window_control
from .plugin import open_app


@tool(
    name="open_application",
    description=(
        "Opens an installed desktop application on the host machine by name, "
        "e.g. 'firefox', 'zen' or 'calculator'."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "app_name": {"type": "STRING", "description": "Name of the application."}
        },
        "required": ["app_name"],
    },
)
async def open_application(ctx, fc):
    query = str(fc.args.get("app_name") or "").strip()
    if not query:
        return "Tell me which application to open."
    return await open_app(query)


def _params(required=(), **properties):
    return {"type": "OBJECT", "properties": properties, "required": list(required)}


_ID = {"type": "STRING", "description": "Window id from list_windows."}


@tool(
    name="list_windows",
    description="Lists the open windows with their id, app and title.",
    parameters=_params(),
)
async def list_windows(ctx, fc):
    try:
        return json.dumps(await window_control.list_windows(), ensure_ascii=False)
    except window_control.WindowError as e:
        return f"Error: {e}"


@tool(
    name="control_window",
    description="Focuses, fullscreens, minimizes or moves an open window.",
    parameters=_params(
        ["window_id", "action"],
        window_id=_ID,
        action={"type": "STRING", "enum": ["focus", "fullscreen", "minimize", "move_to_workspace"]},
        workspace={"type": "STRING", "description": "Only for move_to_workspace, e.g. '3'."},
    ),
)
async def control_window(ctx, fc):
    action = str(fc.args.get("action") or "")
    if action not in ("focus", "fullscreen", "minimize", "move_to_workspace"):
        return "Error: unknown action."
    try:
        window = await window_control.control(
            str(fc.args.get("window_id") or ""), action, str(fc.args.get("workspace") or ""))
    except window_control.WindowError as e:
        return f"Error: {e}"
    return f"Done: {action} on {window['title']}."


@tool(
    name="close_window",
    description="Closes one open window. The user is asked to approve first.",
    parameters=_params(["window_id"], window_id=_ID),
)
async def close_window(ctx, fc):
    window_id = str(fc.args.get("window_id") or "")
    try:
        # Ask with the real title, so the user knows what is being closed.
        window = await window_control.find_window(window_id)
        if not await ctx.tool_dispatcher.confirm(
                fc.name, {"app": window["app"], "title": window["title"]}):
            return "User denied the request. Do not retry it."
        await window_control.control(window_id, "close")
    except window_control.WindowError as e:
        return f"Error: {e}"
    return f"Asked {window['title']} to close."


@tool(
    name="click_screen",
    description=(
        "Clicks the mouse at a position on the user's screen. Take a screenshot first "
        "and give x, y in pixels of that image (downscaled screenshots are compensated "
        "for automatically). Focus the target window first if it may not be in front."
    ),
    parameters=_params(
        ["x", "y"],
        x={"type": "NUMBER", "description": "Horizontal pixel position in the last screenshot image."},
        y={"type": "NUMBER", "description": "Vertical pixel position in the last screenshot image."},
        button={"type": "STRING", "enum": ["left", "right", "middle"],
                "description": "Mouse button, default left."},
        double={"type": "BOOLEAN", "description": "True for a double-click."},
    ),
)
async def click_screen(ctx, fc):
    try:
        x, y = float(fc.args.get("x")), float(fc.args.get("y"))
    except (TypeError, ValueError):
        return "Error: give numeric x and y."
    button = str(fc.args.get("button") or "left")
    if button not in ("left", "right", "middle"):
        return "Error: button must be left, right or middle."
    try:
        x, y, note = await input_injection.resolve_point(ctx, x, y)
        await input_injection.click(x, y, button, bool(fc.args.get("double")))
    except window_control.WindowError as e:
        return f"Error: {e}"
    return f"Clicked {button} at ({round(x)}, {round(y)}).{note} Take a new screenshot to check the result."


@tool(
    name="scroll_screen",
    description=(
        "Scrolls the mouse wheel on the user's screen, optionally moving the cursor to a "
        "position first (x, y are pixels of the last take_screenshot image). Use it to scroll "
        "pages, lists and maps in whatever window is under the cursor."
    ),
    parameters=_params(
        ["direction"],
        direction={"type": "STRING", "enum": ["up", "down", "left", "right"],
                   "description": "Which way to scroll."},
        amount={"type": "NUMBER", "description": "Wheel notches to scroll, default 3."},
        x={"type": "NUMBER", "description": "Optional cursor target before scrolling (last screenshot)."},
        y={"type": "NUMBER", "description": "Optional cursor target before scrolling (last screenshot)."},
    ),
)
async def scroll_screen(ctx, fc):
    direction = str(fc.args.get("direction") or "").strip().lower()
    if direction not in ("up", "down", "left", "right"):
        return "Error: direction must be up, down, left or right."
    try:
        notches = int(float(fc.args.get("amount") or 3))
    except (TypeError, ValueError):
        notches = 3
    notches = max(1, min(input_injection.MAX_WHEEL_NOTCHES, notches or 3))
    dx, dy = input_injection.direction_to_deltas(direction, notches)

    x = y = None
    if fc.args.get("x") is not None and fc.args.get("y") is not None:
        try:
            x, y = float(fc.args["x"]), float(fc.args["y"])
        except (TypeError, ValueError):
            return "Error: x and y must be numbers."
        try:
            x, y, note = await input_injection.resolve_point(ctx, x, y)
        except Exception:
            x, y, note = float(fc.args["x"]), float(fc.args["y"]), ""
    try:
        await input_injection.scroll(x, y, dx, dy)
    except window_control.WindowError as e:
        return f"Error: {e}"
    where = f" at ({round(x)}, {round(y)})" if x is not None else ""
    return f"Scrolled {direction} {notches} notch{'es' if notches != 1 else ''}{where}.{note}"


@tool(
    name="type_text",
    description=(
        "Types text into the window that currently has keyboard focus, on any desktop "
        "including Wayland sessions. Focus the target window first (control_window with "
        "action 'focus'). Handles Persian and other non-Latin text. Use press_key_on_keyboard "
        "for shortcuts."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {"text": {"type": "STRING", "description": "The text to type."}},
        "required": ["text"],
    },
)
async def type_text(ctx, fc):
    text = str(fc.args.get("text") or "")
    if not text:
        return "Tell me what to type."
    try:
        note = await input_injection.type_text(text)
    except window_control.WindowError as e:
        return f"Error: {e}"
    return f"Typed {len(text)} characters into the focused window.{note}"
