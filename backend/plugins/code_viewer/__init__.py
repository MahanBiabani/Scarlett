from plugins.base import tool, lazy_singleton, ui_action
from .plugin import CodeViewerAgent

# DO NOT pass sio into the singleton constructor to avoid caching old sockets
get_agent = lazy_singleton(lambda: CodeViewerAgent())

# ================= UI Actions (Frontend requests) =================

@ui_action("code_viewer_state_request")
async def ui_code_viewer_state_request(sio, sid, data):
    """Lets the frontend (re)fetch whatever is currently shown, e.g. after the
    window is reopened or the page reloads."""
    agent = get_agent()
    await sio.emit("plugin_update", {
        "plugin": "code_viewer",
        "data": agent.get_state()
    }, room=sid)

# ================= Tools (Model-callable) =================

@tool(
    name="show_code",
    description=(
        "Displays one or more code files/snippets to the user in a syntax-highlighted, "
        "VS Code-style code viewer window. Use this whenever you want to show the user "
        "code you wrote, generated, fixed, or are explaining, instead of (or in addition "
        "to) putting it in the chat. You must identify the language of each file yourself "
        "(e.g. python, javascript, typescript, html, css, json, java, c, cpp, csharp, go, "
        "rust, php, ruby, sql, bash, yaml, markdown, jsx, tsx). Pass raw code only, with no "
        "markdown code fences - the viewer already renders it as a highlighted block. To "
        "show several related files together (e.g. index.html + style.css + script.js), "
        "pass multiple entries in 'files'; they show up as tabs. Calling this again replaces "
        "whatever is currently displayed, so it's also how you push an updated/fixed version."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "files": {
                "type": "ARRAY",
                "description": "One or more files/snippets to display. Use a single-item list for a single snippet.",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "filename": {
                            "type": "STRING",
                            "description": "Display name for this file, e.g. 'main.py' or 'index.html'. If there isn't a natural name, make up something descriptive like 'snippet.py'."
                        },
                        "language": {
                            "type": "STRING",
                            "description": "The language of this code, e.g. 'python', 'javascript', 'typescript', 'html', 'css', 'json', 'java', 'c', 'cpp', 'csharp', 'go', 'rust', 'php', 'ruby', 'sql', 'bash', 'yaml', 'markdown', 'jsx', 'tsx'. Always provide your best guess."
                        },
                        "code": {
                            "type": "STRING",
                            "description": "The raw code/text content of this file. No markdown triple-backtick fences."
                        }
                    },
                    "required": ["filename", "language", "code"]
                }
            },
            "title": {
                "type": "STRING",
                "description": "Optional short title for the viewer window, e.g. 'Fibonacci function' or 'Login form'."
            },
            "note": {
                "type": "STRING",
                "description": "Optional 1-2 sentence note shown under the title, e.g. what the code does."
            }
        },
        "required": ["files"],
    },
)
async def show_code(ctx, fc):
    print(f"[TOOL] CodeViewer call: '{fc.name}' args={fc.args}")

    # Open/focus the window on the frontend
    ctx.emit("open_plugin", {"plugin": "code_viewer"})

    agent = get_agent()
    # Dynamically inject the current context so the agent can emit to the correct client
    agent.ctx = ctx

    result = await agent.handle_function_call(fc)
    await agent.emit_state()

    return result
