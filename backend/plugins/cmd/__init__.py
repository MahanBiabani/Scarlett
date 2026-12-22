import asyncio
import os
from google.genai import types
from plugins.base import tool, lazy_singleton
from .plugin import CmdAgent, IS_WINDOWS

# The model and the UI terminal each get their own agent, so a `cd` in one
# never moves the other.
get_agent = lazy_singleton(lambda: CmdAgent())
get_ui_agent = lazy_singleton(lambda: CmdAgent())

SHELL = "Windows CMD" if IS_WINDOWS else "bash"
MAX_RESULT = 3000
_tasks = set()  # strong references, so running tasks are not garbage collected


def format_result(result):
    if "error" in result:
        text = f"Error: {result['error']}"
    else:
        text = result.get("output", "(no output)")
        if result.get("exit_code"):
            text = f"Command failed with exit code {result['exit_code']}.\n{text}"
    if len(text) > MAX_RESULT:  # errors are usually at the end, so keep both ends
        text = f"{text[:1000]}\n... (output truncated) ...\n{text[-2000:]}"
    return text


@tool(
    name="run_cmd",
    description=(
        f"Executes a {SHELL} command on the host machine and returns the output. Use this to "
        "run scripts, check files, install packages, query system info, or perform any terminal operation."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "command": {
                "type": "STRING",
                "description": f"The {SHELL} command to execute.",
            },
            "working_dir": {
                "type": "STRING",
                "description": "Optional working directory. Defaults to the last `cd`, else the current project directory.",
            },
        },
        "required": ["command"],
    },
    requires_confirmation=True,
)
async def run_cmd(ctx, fc):
    command = fc.args["command"]
    working_dir = fc.args.get("working_dir")
    print(f"[TOOL] run_cmd command='{command}' working_dir={working_dir!r}")

    agent = get_agent()
    base = agent.current_dir
    if not agent.changed_dir and getattr(ctx, "project_manager", None):
        project = str(ctx.project_manager.get_current_project_path())
        if os.path.isdir(project):
            base = project
    cwd = agent.resolve_dir(working_dir, base) if working_dir else base

    # Sends its own function response when the command finishes.
    session_ref = ctx.session
    fc_id, fc_name = fc.id, fc.name

    async def _run_and_respond():
        try:
            result = await agent.execute_command(command, cwd=cwd)
            if result.get("clear"):
                ctx.emit("cmd_clear")
                result_str = "Terminal cleared."
            else:
                if "error" in result:
                    ctx.emit("cmd_error", {"error": result["error"]})
                else:
                    ctx.emit("cmd_output", {"output": result["output"], "from_ai": True})
                result_str = format_result(result)
        except Exception as e:
            result_str = f"run_cmd failed: {e}"
            print(f"[TOOL] run_cmd error: {e}")

        try:
            await session_ref.send_tool_response(
                function_responses=[types.FunctionResponse(id=fc_id, name=fc_name, response={"result": result_str})]
            )
        except Exception as e:
            print(f"[TOOL] run_cmd tool response failed: {e}")

    task = asyncio.create_task(_run_and_respond())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return None
