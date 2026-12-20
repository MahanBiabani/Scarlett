"""
Replaces the old ~500-line if/elif chain in Scarlett.py.

ToolDispatcher loads every plugin once, exposes the combined function
declarations for the Gemini `tools` config, and routes each incoming
FunctionCall to the right plugin handler — including the confirmation
flow, which used to be duplicated by hand inside every branch.
"""

import asyncio
import json
import os
import uuid
from typing import Optional

from google.genai import types

from core.reply_router import CURRENT_ORIGIN
from plugins.loader import load_plugins

# Seconds to wait for a human to approve a tool before it is denied.
# (There used to be no timeout: a prompt nobody answered froze the whole
# receive loop forever.)
try:
    CONFIRM_TIMEOUT = float(os.getenv("TOOL_CONFIRM_TIMEOUT", "300"))
except ValueError:
    CONFIRM_TIMEOUT = 300.0


class ToolDispatcher:
    def __init__(self, ctx):
        """
        ctx: the AudioLoop instance. Plugin handlers receive it as their
        first argument so they can reach ctx.project_manager, ctx.session,
        ctx.sio, etc. without every agent needing to be re-plumbed here.
        """
        self.ctx = ctx
        self.registry = load_plugins()

    def function_declarations(self):
        return self.registry.function_declarations()

    def _router(self):
        return getattr(self.ctx, "router", None)

    async def dispatch(self, fc) -> Optional["types.FunctionResponse"]:
        # Tell the reply router a tool is running, so a slow tool (or a
        # pending approval) is not mistaken for a stuck turn.
        router = self._router()
        # Remember on whose behalf this tool runs.  asyncio copies the context
        # into every task the handler creates, so a background task that talks
        # to the model minutes later (timer, run_cmd, web agent, CAD) still
        # carries the origin, and its message is answered on that channel.
        # For a tool started by voice at the laptop this is None.
        origin = router.active_origin() if router is not None else None
        token = CURRENT_ORIGIN.set(origin)
        if router is not None:
            router.tool_started()
        try:
            return await self._dispatch(fc)
        finally:
            if router is not None:
                router.tool_finished()
            CURRENT_ORIGIN.reset(token)

    async def _dispatch(self, fc) -> Optional["types.FunctionResponse"]:
        spec = self.registry.get(fc.name)

        if spec is None:
            print(f"[TOOL] Unknown tool requested: '{fc.name}'")
            return types.FunctionResponse(
                id=fc.id, name=fc.name, response={"result": f"Unknown tool '{fc.name}'."}
            )

        # `ctx.permissions` (from settings.json / the Settings UI) is an
        # enable/disable gate - True (or unset) means the tool is allowed to
        # run at all, False means it's fully blocked. This is a separate
        # concept from `spec.requires_confirmation`, which is a per-tool
        # decision made by the plugin author about whether an *allowed* tool
        # should still pop up an "are you sure?" prompt before running (e.g.
        # for destructive actions). These two used to be the same flag,
        # which meant toggling a tool "off" in Settings actually made it
        # skip confirmation and run silently - the opposite of what the
        # toggle implied.
        enabled = self.ctx.permissions.get(fc.name, True)
        if not enabled:
            print(f"[TOOL] '{fc.name}' is disabled in settings.")
            return types.FunctionResponse(
                id=fc.id, name=fc.name,
                response={"result": f"The '{fc.name}' tool is currently disabled in settings."},
            )

        if spec.requires_confirmation:
            confirmed = await self._request_confirmation(fc.name, fc.args)
            if not confirmed:
                print(f"[TOOL] '{fc.name}' denied by user.")
                return types.FunctionResponse(
                    id=fc.id, name=fc.name,
                    response={"result": "User denied the request to use this tool (or did not answer in time). Do not retry it."},
                )

        try:
            result = await spec.handler(self.ctx, fc)
        except Exception as e:
            print(f"[TOOL] Error running '{fc.name}': {e}")
            result = f"Error running '{fc.name}': {e}"

        # Passive habit signal: record what tools get used and when. The
        # memory plugin turns repeated patterns into habits; it ignores its
        # own tools and never blocks on this.
        try:
            from plugins.memory.engine import get_memory_engine
            get_memory_engine().record_tool(
                fc.name,
                fc.args,
                getattr(getattr(self.ctx, "project_manager", None), "current_project", ""),
            )
        except Exception as exc:
            print(f"[TOOL] Could not record tool event: {exc}")

        if result is None:
            # Handler either needs no reply (e.g. generate_cad) or is sending
            # its own FunctionResponse asynchronously later (e.g. run_cmd).
            # Either way the model will speak again later: if this call came
            # from Telegram, that later reply must go back to Telegram too.
            router = self._router()
            if router is not None:
                router.note_async_tool()
            return None

        return types.FunctionResponse(id=fc.id, name=fc.name, response={"result": result})

    async def confirm(self, tool_name, args) -> bool:
        """Ask the human to approve `tool_name` (on Telegram if the request came
        from there, otherwise in the UI).  For tools that must validate their
        input first and only then ask, instead of using requires_confirmation."""
        return await self._request_confirmation(tool_name, args)

    async def _request_confirmation(self, tool_name, args) -> bool:
        origin = CURRENT_ORIGIN.get()
        print(f"[TOOL] Confirmation for '{tool_name}' goes to: "
              f"{origin.channel if origin is not None else 'the laptop UI'}")

        # --- Request came from a remote channel (Telegram): ask THERE. ---
        if origin is not None:
            if origin.ask_confirmation is None:
                print(f"[TOOL] '{tool_name}' needs approval but channel '{origin.channel}' cannot ask. Denying.")
                return False
            return await self._confirm(
                tool_name, args,
                ask=lambda rid: origin.ask_confirmation(rid, tool_name, dict(args or {})),
                on_timeout=lambda: origin.send_text(
                    f"⏱ No answer for '{tool_name}' - it was denied."
                ),
            )

        # --- Request came from the laptop: ask the frontend. ---
        if not self.ctx.sio:
            # No frontend connected to ask - behave like the original code
            # did when no confirmation UI was wired up (proceed without asking).
            return True

        return await self._confirm(
            tool_name, args,
            ask=lambda rid: self._ask_frontend(rid, tool_name, args),
        )

    async def _ask_frontend(self, request_id, tool_name, args):
        self.ctx.emit("tool_confirmation_request", {"id": request_id, "tool": tool_name, "args": args})

    async def _confirm(self, tool_name, args, ask, on_timeout=None) -> bool:
        request_id = str(uuid.uuid4())
        future = asyncio.get_running_loop().create_future()
        self.ctx._pending_confirmations[request_id] = future

        print(f"[TOOL] Requesting confirmation for '{tool_name}' (ID: {request_id})")
        try:
            try:
                await ask(request_id)
            except Exception as exc:
                # If we could not even show the question, the answer is no.
                print(f"[TOOL] Could not deliver confirmation prompt for '{tool_name}': {exc}")
                return False

            try:
                confirmed = await asyncio.wait_for(future, CONFIRM_TIMEOUT)
            except asyncio.TimeoutError:
                print(f"[TOOL] Confirmation {request_id} timed out after {CONFIRM_TIMEOUT:.0f}s - denying.")
                if on_timeout is not None:
                    try:
                        await on_timeout()
                    except Exception:
                        pass
                return False
        finally:
            self.ctx._pending_confirmations.pop(request_id, None)

        print(f"[TOOL] Confirmation {request_id} resolved: {confirmed}")
        return bool(confirmed)
