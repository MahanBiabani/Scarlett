import json

from plugins.base import tool

from .. import window_control
from .schema import params

_ID = {"type": "STRING", "description": "Window id from list_windows."}


@tool(
    name="list_windows",
    description="Lists the open windows with their id, app and title.",
    parameters=params(),
)
async def list_windows(ctx, fc):
    try:
        return json.dumps(await window_control.list_windows(), ensure_ascii=False)
    except window_control.WindowError as e:
        return f"Error: {e}"


@tool(
    name="control_window",
    description="Focuses, fullscreens, minimizes or moves an open window.",
    parameters=params(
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
    parameters=params(["window_id"], window_id=_ID),
)
async def close_window(ctx, fc):
    window_id = str(fc.args.get("window_id") or "")
    try:
        window = await window_control.find_window(window_id)
        if not await ctx.tool_dispatcher.confirm(
                fc.name, {"app": window["app"], "title": window["title"]}):
            return "User denied the request. Do not retry it."
        await window_control.control(window_id, "close")
    except window_control.WindowError as e:
        return f"Error: {e}"
    return f"Asked {window['title']} to close."
