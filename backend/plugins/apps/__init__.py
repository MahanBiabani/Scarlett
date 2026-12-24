import asyncio
import json

from plugins.base import tool
from . import geometry, input_injection, locate, window_control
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
        "Clicks at a point of the last screenshot. x and y are on a 0-1000 grid "
        "(0,0 top-left, 1000,1000 bottom-right), not pixels. For a button, icon or "
        "link prefer click_element."
    ),
    parameters=_params(
        ["x", "y"],
        x={"type": "NUMBER", "description": "Horizontal position, 0 (left) to 1000 (right)."},
        y={"type": "NUMBER", "description": "Vertical position, 0 (top) to 1000 (bottom)."},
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
        print(f"[click] model sent x={x} y={y}")
        x, y = geometry.to_screen(x, y)
        await input_injection.click(x, y, button, bool(fc.args.get("double")))
    except window_control.WindowError as e:
        return f"Error: {e}"
    return f"Clicked {button} at ({round(x)}, {round(y)}). Take a new screenshot to check the result."


@tool(
    name="click_element",
    description=(
        "Finds a button, icon, link or field on screen from a description and clicks "
        "it. Takes its own screenshot. Preferred over click_screen."
    ),
    parameters=_params(
        ["description"],
        description={"type": "STRING", "description": (
            "What to click, with visible text and location, e.g. 'blue Send button, "
            "bottom right of the Telegram window'.")},
        button={"type": "STRING", "enum": ["left", "right", "middle"]},
        double={"type": "BOOLEAN"},
    ),
)
async def click_element(ctx, fc):
    description = str(fc.args.get("description") or "").strip()
    button = str(fc.args.get("button") or "left")
    if not description or button not in ("left", "right", "middle"):
        return "Error: give a description and a valid button."
    try:
        from plugins.screenshot import _capture_and_show

        image, _ = await _capture_and_show(ctx)
        print(f"[locate] searching: {description!r}")
        points = await asyncio.wait_for(locate.locate(image, description), 60)
        print(f"[locate] result: {points}")
        if not points:
            return f"Not found: {description}. Nothing was clicked."
        if len(points) > 1:
            listed = "; ".join(f"x={round(x)}, y={round(y)}" for x, y in points[:5])
            return (f"Several matches ({listed}). Nothing was clicked. Describe it more "
                    "precisely, or call click_screen with one of these.")
        x, y = geometry.to_screen(*points[0])
        await input_injection.click(x, y, button, bool(fc.args.get("double")))
    except Exception as e:
        print(f"[locate] error: {type(e).__name__}: {e}")
        return f"Error: {e}"
    return f"Clicked {description} at ({round(x)}, {round(y)}). Take a screenshot to check the result."


@tool(
    name="scroll_screen",
    description=(
        "Scrolls the mouse wheel on the user's screen, optionally moving the cursor to a "
        "position first (x, y on the 0-1000 grid of the last screenshot). Use it to scroll "
        "pages, lists and maps in whatever window is under the cursor."
    ),
    parameters=_params(
        ["direction"],
        direction={"type": "STRING", "enum": ["up", "down", "left", "right"],
                   "description": "Which way to scroll."},
        amount={"type": "NUMBER", "description": "Wheel notches to scroll, default 3."},
        x={"type": "NUMBER", "description": "Optional cursor target, 0-1000."},
        y={"type": "NUMBER", "description": "Optional cursor target, 0-1000."},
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
            x, y = geometry.to_screen(float(fc.args["x"]), float(fc.args["y"]))
        except (TypeError, ValueError):
            return "Error: x and y must be numbers."
        except window_control.WindowError as e:
            return f"Error: {e}"
    try:
        await input_injection.scroll(x, y, dx, dy)
    except window_control.WindowError as e:
        return f"Error: {e}"
    where = f" at ({round(x)}, {round(y)})" if x is not None else ""
    return f"Scrolled {direction} {notches} notch{'es' if notches != 1 else ''}{where}."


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
