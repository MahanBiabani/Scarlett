"""
web/__init__.py  —  Scarlett Web Plugin entry point
====================================================
Wires WebAgent into Scarlett's audio_loop context.

server.py calls:  _run_web_task(audio_loop, prompt)
                  _run_web_task is what @sio.event prompt_web_agent imports.

audio_loop exposes:
  - audio_loop.sio          : the socketio server
  - audio_loop.client_sid   : current client session id
"""

import asyncio
from plugins.base import tool
from .plugin import WebAgent


# ---------------------------------------------------------------------------
# Helpers — emit to frontend & notify the LLM
# ---------------------------------------------------------------------------

def _sio_emit(audio_loop, event: str, data: dict):
    """Fire-and-forget emit via the running event loop."""
    sid = getattr(audio_loop, "client_sid", None)
    sio = getattr(audio_loop, "sio", None)
    if sio is None:
        return
    coro = sio.emit(event, data, room=sid) if sid else sio.emit(event, data)
    asyncio.create_task(coro)


async def _notify_model(audio_loop, text: str):
    """
    Push a text message back into the Scarlett LLM session so it can
    react to what the web agent found.
    """
    session = getattr(audio_loop, "session", None)
    if session:
        try:
            await session.send(input=text, end_of_turn=True)
        except Exception as e:
            print(f"[WEB] notify_model failed: {e}")


# ---------------------------------------------------------------------------
# Agent lifecycle (one agent reused across tasks)
# ---------------------------------------------------------------------------

def _get_agent(audio_loop) -> WebAgent:
    if not hasattr(audio_loop, "_web_agent") or audio_loop._web_agent is None:
        audio_loop._web_agent = WebAgent()
    return audio_loop._web_agent


# ---------------------------------------------------------------------------
# Core task runner  — imported directly by server.py
# ---------------------------------------------------------------------------

async def _run_web_task(audio_loop, prompt: str) -> None:
    """
    Entry point called by server.py's prompt_web_agent socket event and by
    the run_web_agent tool.

    Signature must stay:  _run_web_task(audio_loop, prompt)
    """
    # Simple mutex: one browser task at a time
    if not hasattr(audio_loop, "_web_lock"):
        audio_loop._web_lock = asyncio.Lock()

    if audio_loop._web_lock.locked():
        await _notify_model(audio_loop, "The Web Agent is already busy with another task.")
        return

    async with audio_loop._web_lock:
        print(f"[scarlett DEBUG] [WEB] Task started: {prompt!r}")
        try:
            agent = _get_agent(audio_loop)
        except Exception as exc:
            print(f"[scarlett DEBUG] [WEB] Agent init failed: {exc}")
            _sio_emit(audio_loop, "browser_frame", {"image": None, "log": f"Agent init failed: {exc}"})
            await _notify_model(audio_loop, f"Web Agent failed to start: {exc}")
            return

        # --- Callbacks -------------------------------------------------------

        async def update_frontend(image_b64: str | None, log_text: str) -> None:
            """Stream screenshots + log lines to BrowserWindow.jsx."""
            _sio_emit(audio_loop, "browser_frame", {
                "image": image_b64,
                "log": log_text,
            })

        async def hitl_callback(message: str) -> None:
            """
            Agent hit a sensitive action — pause and ask the user.
            Emits hitl:True so BrowserWindow.jsx can show Approve/Cancel.
            Also notifies the LLM so it can speak the question aloud.
            """
            _sio_emit(audio_loop, "browser_frame", {
                "image": None,
                "log": message,
                "hitl": True,
            })
            await _notify_model(
                audio_loop,
                f"Web Agent is paused and needs your confirmation:\n{message}\n\n"
                "Tell the user what the agent wants to do and ask them to say "
                "'approve' to continue or 'cancel' to stop."
            )

        # --- Run -------------------------------------------------------------

        try:
            result = await agent.run_task(
                prompt=prompt,
                update_callback=update_frontend,
                hitl_callback=hitl_callback,
            )
        except Exception as exc:
            print(f"[scarlett DEBUG] [WEB] Task failed: {exc}")
            _sio_emit(audio_loop, "browser_frame", {"image": None, "log": f"Error: {exc}"})
            result = f"The task failed: {exc}"

        print(f"[scarlett DEBUG] [WEB] Task finished: {result}")
        await _notify_model(audio_loop, f"Web Agent has finished.\nResult: {result}")


# ---------------------------------------------------------------------------
# Scarlett tools  (registered via @tool decorator)
# ---------------------------------------------------------------------------

@tool(
    name="run_web_agent",
    description=(
        "Opens a web browser and performs a task on the web. "
        "Use for searching, navigating websites, filling forms, placing orders, "
        "or any task that requires a real browser. "
        "Streams a live view to the UI while working."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "prompt": {
                "type": "STRING",
                "description": (
                    "Detailed instructions for the web agent. "
                    "Include: target site, what to find, and the final goal."
                ),
            }
        },
        "required": ["prompt"],
    },
    behavior="NON_BLOCKING",
)
async def run_web_agent(ctx, fc):
    prompt = fc.args.get("prompt", "")
    print(f"[TOOL] run_web_agent prompt={prompt!r}")
    # ctx here is audio_loop (Scarlett's context object)
    asyncio.create_task(_run_web_task(ctx, prompt))
    return "Web navigation started. Do not reply to this message."


@tool(
    name="approve_web_action",
    description=(
        "Approve a pending web agent action. Call this when the user says "
        "'approve', 'yes', 'go ahead', 'confirm', or similar after the "
        "web agent has paused for confirmation."
    ),
    parameters={"type": "OBJECT", "properties": {}, "required": []},
    behavior="BLOCKING",
)
async def approve_web_action(ctx, fc):
    agent = getattr(ctx, "_web_agent", None)
    if agent is None:
        return "No web agent is running."
    agent.resume_hitl(approved=True)
    _sio_emit(ctx, "browser_frame", {"image": None, "log": "✅ Action approved. Continuing..."})
    return "Action approved. The web agent will continue."


@tool(
    name="cancel_web_action",
    description=(
        "Cancel a pending web agent action. Call this when the user says "
        "'cancel', 'no', 'stop', or 'abort' after the web agent "
        "has paused for confirmation."
    ),
    parameters={"type": "OBJECT", "properties": {}, "required": []},
    behavior="BLOCKING",
)
async def cancel_web_action(ctx, fc):
    agent = getattr(ctx, "_web_agent", None)
    if agent is None:
        return "No web agent is running."
    agent.resume_hitl(approved=False)
    _sio_emit(ctx, "browser_frame", {"image": None, "log": "❌ Action cancelled by user."})
    return "Action cancelled. The web agent has stopped."