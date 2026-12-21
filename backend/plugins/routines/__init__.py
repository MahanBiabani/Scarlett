"""
Routines plugin — scheduled chains of other tools, executed automatically
and delivered as a spoken summary (if a session is live) or a Telegram
message (if not). Routines can be created, listed, toggled and deleted by
the model itself (create_routine / list_routines / set_routine_enabled /
delete_routine) as well as run on demand (run_routine_now) — there's no
Settings UI for them yet, voice/chat is the only way in for now.

DESIGN NOTES
------------
- Module-level state, same shape as plugins/timer: it has to survive
  independently of whether an AudioLoop session happens to be running,
  because a routine must still fire (and still have somewhere to go) at
  3am when nobody is at the laptop.
- `bind_context` / `bind_telegram` are called from server.py exactly like
  plugins/timer's bind_context — see the three call sites there (session
  start, session stop, shutdown) for the pattern this follows.
- Each step is run through `ctx.tool_dispatcher.dispatch(...)`, not the
  plugin's handler directly, so a routine step gets the exact same
  enable/disable gate, confirmation flow, and habit-recording as a tool
  called live by the model. See core/tool_dispatcher.py.
- A step failing does not stop the rest of the chain: partial results
  beat no results, and the summary says plainly what didn't work.
"""

import asyncio
import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from plugins.base import tool

# A routine step can't target one of this plugin's own tools — avoids a
# routine editing/recreating/deleting routines (including itself) mid-run,
# and avoids a routine triggering another routine that triggers it back.
_RESERVED_TOOL_NAMES = {
    "create_routine",
    "delete_routine",
    "set_routine_enabled",
    "list_routines",
    "run_routine_now",
}

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_STORE_PATH = Path(
    os.getenv("ROUTINES_STORE_PATH") or (_BACKEND_DIR / "routines_store" / "routines.json")
)

# How often the scheduler wakes up to check for due routines. Routines are
# a "roughly this time" mechanism, not a precise cron — 30s is plenty for
# a daily briefing and keeps this from being a busy-loop.
_CHECK_INTERVAL_SECONDS = 30


# ─────────────────────────────────────────────────────────────
# Module-level state (bound in from server.py)
# ─────────────────────────────────────────────────────────────

_CTX = None            # latest AudioLoop, or None if no session is live
_TG_SENDER = None      # TelegramSender, bound once at server startup
_TG_CHAT_ID = None     # the owner's Telegram user id to push proactive messages to
_SCHEDULER_TASK: Optional[asyncio.Task] = None


def bind_context(ctx):
    """Called by server.py whenever the audio session starts/stops (same
    pattern as plugins/timer.bind_context). Lets a routine step reach the
    live ToolDispatcher, and lets a finished routine be reported by Scarlett
    herself instead of only going to Telegram."""
    global _CTX
    _CTX = ctx


def bind_telegram(sender, chat_id):
    """Called once from server.py's startup_event after the Telegram bot is
    up, so a routine that fires while no session is live still reaches
    someone. `sender` is a TelegramSender; `chat_id` is the owner's id
    (first entry of TELEGRAM_ALLOWED_USER_IDS) or None if Telegram isn't
    configured."""
    global _TG_SENDER, _TG_CHAT_ID
    _TG_SENDER = sender
    _TG_CHAT_ID = chat_id


# ─────────────────────────────────────────────────────────────
# Storage — plain JSON, hand-edited for now (see GUIDE.md)
# ─────────────────────────────────────────────────────────────

def _load() -> Dict[str, Any]:
    if not _STORE_PATH.exists():
        return {"routines": []}
    try:
        data = json.loads(_STORE_PATH.read_text(encoding="utf-8"))
        data.setdefault("routines", [])
        return data
    except Exception as exc:
        print(f"[routines] Could not read {_STORE_PATH}: {exc} — treating as empty.")
        return {"routines": []}


def _save(data: Dict[str, Any]):
    _STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _STORE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(_STORE_PATH)  # atomic rename on POSIX — no half-written file on crash


def _find(data: Dict[str, Any], routine_id: str) -> Optional[Dict[str, Any]]:
    return next((r for r in data.get("routines", []) if r.get("id") == routine_id), None)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "routine"


def _unique_id(name: str, existing_ids) -> str:
    base = _slugify(name)
    if base not in existing_ids:
        return base
    i = 2
    while f"{base}-{i}" in existing_ids:
        i += 1
    return f"{base}-{i}"


# ─────────────────────────────────────────────────────────────
# Scheduling
# ─────────────────────────────────────────────────────────────

def _parse_hhmm(value: str):
    try:
        hour_str, minute_str = str(value).split(":")
        hour, minute = int(hour_str), int(minute_str)
        if 0 <= hour < 24 and 0 <= minute < 60:
            return hour, minute
    except Exception:
        pass
    return None


def _is_due(routine: Dict[str, Any], now_local: datetime) -> bool:
    if not routine.get("enabled", True):
        return False

    schedule = routine.get("schedule") or {}
    # Only "daily@HH:MM" is supported in this cut. Anything else (weekly,
    # cron expressions, ...) is simply never due — add it here later rather
    # than failing loudly, since a typo shouldn't crash the scheduler tick.
    if schedule.get("type") != "daily":
        return False

    parsed = _parse_hhmm(schedule.get("at", ""))
    if parsed is None:
        return False
    hour, minute = parsed
    if (now_local.hour, now_local.minute) != (hour, minute):
        return False

    last_run_at = routine.get("last_run_at")
    if last_run_at:
        last_run_local = datetime.fromtimestamp(last_run_at).astimezone()
        if last_run_local.date() == now_local.date():
            return False  # already ran today, don't fire again every tick for the rest of the minute

    return True


async def _scheduler_loop():
    print(f"[routines] Scheduler started (checking every {_CHECK_INTERVAL_SECONDS}s, "
          f"store: {_STORE_PATH}).")
    while True:
        try:
            data = _load()
            now_local = datetime.now().astimezone()
            due_ids = [r["id"] for r in data.get("routines", []) if _is_due(r, now_local)]
            for routine_id in due_ids:
                asyncio.create_task(_run_and_record(routine_id))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # A bad tick must never kill the loop — next tick tries again.
            print(f"[routines] Scheduler tick failed: {exc}")
        await asyncio.sleep(_CHECK_INTERVAL_SECONDS)


def start_scheduler():
    """Call once from server.py's startup_event. Idempotent."""
    global _SCHEDULER_TASK
    if _SCHEDULER_TASK is None or _SCHEDULER_TASK.done():
        _SCHEDULER_TASK = asyncio.create_task(_scheduler_loop())


def stop_scheduler():
    """Call once from server.py's shutdown_event."""
    global _SCHEDULER_TASK
    if _SCHEDULER_TASK is not None:
        _SCHEDULER_TASK.cancel()
        _SCHEDULER_TASK = None


# ─────────────────────────────────────────────────────────────
# Execution — runs each step through the real ToolDispatcher
# ─────────────────────────────────────────────────────────────

@dataclass
class _FakeCall:
    """Minimal stand-in for a Gemini FunctionCall, just enough of one for
    ToolDispatcher.dispatch(): a routine step goes through the exact same
    enable/disable + confirmation + habit-recording path as a tool the
    model calls live, instead of bypassing it by calling the handler
    directly."""
    name: str
    args: dict
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


async def _run_step(step: Dict[str, Any]) -> str:
    name = step.get("tool", "")
    args = step.get("args") or {}

    if not name:
        return "[step] skipped — no 'tool' name given."

    if _CTX is None or not hasattr(_CTX, "tool_dispatcher"):
        return f"[{name}] skipped — no active Scarlett session to run tools in."

    fc = _FakeCall(name=name, args=args)
    try:
        response = await _CTX.tool_dispatcher.dispatch(fc)
    except Exception as exc:
        return f"[{name}] failed: {exc}"

    if response is None:
        # The tool is async (e.g. run_cmd, generate_cad): it reports back
        # to the model on its own later. Nothing more to show here.
        return f"[{name}] started (result will follow separately)."

    result = (response.response or {}).get("result", "")
    return f"[{name}] {result}"


async def run_routine(routine: Dict[str, Any]) -> str:
    """Runs every step in order and returns one combined summary. A failed
    or skipped step does not stop the rest of the chain."""
    steps = routine.get("steps") or []
    if not steps:
        return "(this routine has no steps configured)"
    lines = [await _run_step(step) for step in steps]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
# Delivery — speak it if someone's listening, else Telegram, else log
# ─────────────────────────────────────────────────────────────

async def _deliver(routine: Dict[str, Any], summary: str):
    name = routine.get("name") or routine.get("id", "routine")

    # A live session (laptop, or a session Telegram started headlessly):
    # let Scarlett report it herself, in her own words — never read the
    # raw tool output verbatim.
    if _CTX is not None:
        try:
            await _CTX.notify_model(
                f"Scheduled routine '{name}' just finished running. Tell the user the "
                f"result now, briefly, in your own voice — summarise it, don't read it "
                f"verbatim:\n\n{summary}"
            )
            return
        except Exception as exc:
            print(f"[routines] Could not notify the model for '{name}': {exc}")

    # No live session: fall back to Telegram, if it's configured.
    if _TG_SENDER is not None and _TG_CHAT_ID is not None:
        try:
            await _TG_SENDER.send_text(_TG_CHAT_ID, f"⏰ {name}\n\n{summary}")
            return
        except Exception as exc:
            print(f"[routines] Could not deliver '{name}' to Telegram: {exc}")

    # Neither available: don't lose the result, but nobody gets told live.
    print(f"[routines] '{name}' ran but there's nowhere to deliver it right now "
          f"(no live session, no Telegram configured). Result:\n{summary}")


async def _run_and_record(routine_id: str):
    data = _load()
    routine = _find(data, routine_id)
    if routine is None:
        print(f"[routines] Tried to run unknown routine id '{routine_id}'.")
        return

    print(f"[routines] Running '{routine.get('name', routine_id)}'...")
    summary = await run_routine(routine)
    await _deliver(routine, summary)

    # Re-read + patch just this routine's run bookkeeping, rather than
    # saving the whole snapshot taken before the routine ran — avoids
    # clobbering a concurrent hand-edit of a different routine's fields.
    data = _load()
    routine = _find(data, routine_id)
    if routine is not None:
        routine["last_run_at"] = time.time()
        routine["last_result_summary"] = summary[:2000]
        _save(data)


# ─────────────────────────────────────────────────────────────
# Tools — read-only / manual-trigger only in this cut.
# Authoring tools (create_routine, delete_routine, ...) come later.
# ─────────────────────────────────────────────────────────────

@tool(
    name="list_routines",
    description=(
        "Lists configured automatic routines — scheduled chains of other tools that run "
        "on their own and get reported back. Shows each one's id, schedule, whether it's "
        "enabled, and when it last ran."
    ),
    parameters={"type": "OBJECT", "properties": {}},
)
async def list_routines(ctx, fc):
    data = _load()
    routines = data.get("routines", [])
    if not routines:
        return "No routines are configured."

    lines = []
    for r in routines:
        status = "enabled" if r.get("enabled", True) else "disabled"
        schedule = r.get("schedule") or {}
        when = f"{schedule.get('type', '?')} at {schedule.get('at', '?')}"
        last_run_at = r.get("last_run_at")
        last = (
            time.strftime("%Y-%m-%d %H:%M", time.localtime(last_run_at))
            if last_run_at else "never"
        )
        lines.append(f"- '{r.get('name', r.get('id'))}' ({r.get('id')}, {status}): {when}, last ran {last}")
    return "\n".join(lines)


@tool(
    name="run_routine_now",
    description=(
        "Runs one configured routine immediately, outside its normal schedule, and "
        "reports back what happened. Use list_routines first to find a valid routine id."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "routine_id": {
                "type": "STRING",
                "description": "The routine's id, as shown by list_routines.",
            }
        },
        "required": ["routine_id"],
    },
)
async def run_routine_now(ctx, fc):
    routine_id = str(fc.args.get("routine_id") or "").strip()
    data = _load()
    routine = _find(data, routine_id)
    if routine is None:
        return f"No routine with id '{routine_id}'. Use list_routines to see what's configured."

    # Fire-and-report: the routine may take a while (several tool calls),
    # so don't block this response on it — same pattern as run_cmd/generate_cad.
    asyncio.create_task(_run_and_record(routine_id))
    return f"Running '{routine.get('name', routine_id)}' now — I'll report back shortly."


@tool(
    name="create_routine",
    description=(
        "Creates a new automatic routine: a named list of tool calls that runs on its own "
        "every day at a given time, and reports the result back. Each step names an "
        "existing tool (the exact registered name — e.g. get_weather, list_calendar_events) "
        "plus that tool's own arguments as a JSON object string (use '{}' if it takes none). "
        "Only use tool names you're sure are real and currently available — check the plugin "
        "catalog or ask the user rather than guessing. Returns the new routine's id, which "
        "run_routine_now / set_routine_enabled / delete_routine then use."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "name": {
                "type": "STRING",
                "description": "A short human-readable name, e.g. 'Morning briefing'.",
            },
            "schedule_at": {
                "type": "STRING",
                "description": "24-hour local time it should run every day, as 'HH:MM', e.g. '07:00'.",
            },
            "steps": {
                "type": "ARRAY",
                "description": "One or more steps, run in order.",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "tool": {
                            "type": "STRING",
                            "description": "The exact registered name of an existing tool.",
                        },
                        "args_json": {
                            "type": "STRING",
                            "description": (
                                "That tool's arguments, as a JSON object string. "
                                "Use '{}' for a tool that takes no arguments."
                            ),
                        },
                    },
                    "required": ["tool"],
                },
            },
            "enabled": {
                "type": "BOOLEAN",
                "description": "Whether it should start out active. Defaults to true.",
            },
        },
        "required": ["name", "schedule_at", "steps"],
    },
)
async def create_routine(ctx, fc):
    name = str(fc.args.get("name") or "").strip()
    if not name:
        return "I need a name for the routine."

    schedule_at = str(fc.args.get("schedule_at") or "").strip()
    if _parse_hhmm(schedule_at) is None:
        return f"'{schedule_at}' isn't a valid 24h time — use 'HH:MM', e.g. '07:00'."

    raw_steps = fc.args.get("steps") or []
    if not isinstance(raw_steps, list) or not raw_steps:
        return "A routine needs at least one step."

    registry = getattr(ctx.tool_dispatcher, "registry", None)
    steps = []
    for i, raw in enumerate(raw_steps, start=1):
        tool_name = str((raw or {}).get("tool") or "").strip()
        if not tool_name:
            return f"Step {i} is missing a tool name."
        if tool_name in _RESERVED_TOOL_NAMES:
            return f"Step {i}: '{tool_name}' manages routines themselves and can't be used inside one."
        if registry is not None and registry.get(tool_name) is None:
            return f"Step {i}: unknown tool '{tool_name}'. Check the exact name and try again."

        args_json = (raw or {}).get("args_json") or "{}"
        try:
            args = json.loads(args_json)
        except Exception:
            return f"Step {i}: args_json for '{tool_name}' isn't valid JSON: {args_json!r}"
        if not isinstance(args, dict):
            return f"Step {i}: args_json for '{tool_name}' must be a JSON object, not {type(args).__name__}."

        steps.append({"tool": tool_name, "args": args})

    enabled = fc.args.get("enabled", True)
    if not isinstance(enabled, bool):
        enabled = True

    data = _load()
    existing_ids = {r.get("id") for r in data["routines"]}
    routine_id = _unique_id(name, existing_ids)

    data["routines"].append({
        "id": routine_id,
        "name": name,
        "enabled": enabled,
        "schedule": {"type": "daily", "at": schedule_at},
        "steps": steps,
        "last_run_at": None,
        "last_result_summary": None,
    })
    _save(data)

    state = "enabled" if enabled else "created but disabled"
    return (f"Created routine '{name}' (id '{routine_id}'), {state}, runs daily at "
            f"{schedule_at} with {len(steps)} step(s).")


@tool(
    name="set_routine_enabled",
    description="Enables or disables an existing routine without deleting it.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "routine_id": {"type": "STRING", "description": "The routine's id, from list_routines."},
            "enabled": {"type": "BOOLEAN", "description": "true to enable, false to pause it."},
        },
        "required": ["routine_id", "enabled"],
    },
)
async def set_routine_enabled(ctx, fc):
    routine_id = str(fc.args.get("routine_id") or "").strip()
    enabled = fc.args.get("enabled")
    if not isinstance(enabled, bool):
        return "enabled must be true or false."

    data = _load()
    routine = _find(data, routine_id)
    if routine is None:
        return f"No routine with id '{routine_id}'. Use list_routines to see what's configured."

    routine["enabled"] = enabled
    _save(data)
    return f"{'Enabled' if enabled else 'Disabled'} routine '{routine.get('name', routine_id)}'."


@tool(
    name="delete_routine",
    description="Permanently deletes a routine. This can't be undone — confirm with the user first.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "routine_id": {"type": "STRING", "description": "The routine's id, from list_routines."},
        },
        "required": ["routine_id"],
    },
    requires_confirmation=True,
)
async def delete_routine(ctx, fc):
    routine_id = str(fc.args.get("routine_id") or "").strip()
    data = _load()
    routine = _find(data, routine_id)
    if routine is None:
        return f"No routine with id '{routine_id}'. Use list_routines to see what's configured."

    data["routines"] = [r for r in data["routines"] if r.get("id") != routine_id]
    _save(data)
    return f"Deleted routine '{routine.get('name', routine_id)}'."
