"""
Timer / reminder plugin, with a live UI.

Timers live at module level (not in the AudioLoop session) so the Timer
HUD can list, create and cancel them even while the assistant is
stopped, and so stopping/starting Scarlett doesn't silently lose them.
They are still in-memory only: a backend restart clears them.

The HUD talks to this plugin through the generic `plugin_action`
envelope:
    timer_state_request  -> emits `timer_state`   {timers, active}
    timer_create         -> {seconds|duration, label}
    timer_cancel         -> {id}
State changes are broadcast as `timer_update`; firing emits
`timer_finished` (and a normal `status` line plus a model notification).
"""

import asyncio
import re
import time
from datetime import datetime, timedelta

from plugins.base import tool, ui_action

_DURATION_PART = re.compile(
    r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)?",
    re.IGNORECASE,
)

_UNIT_SECONDS = {
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
}

MAX_SECONDS = 24 * 3600


# ─────────────────────────────────────────────────────────────
# Module-level state
# ─────────────────────────────────────────────────────────────

_TIMERS = {}
_SEQ = 0
_CTX = None          # latest AudioLoop, for notifications/emits
_SIO = None          # latest socket server, used when no AudioLoop exists
_SID = None


def bind_context(ctx):
    """Called by server.py when the audio session starts/stops. Keeping the
    current AudioLoop lets UI-created timers be announced aloud and lets the
    HUD knows whether the assistant is actually running."""
    global _CTX
    _CTX = ctx


def _bind_sio(sio, sid):
    global _SIO, _SID
    _SIO = sio
    _SID = sid


def _emit(event, data=None):
    """Best-effort emit: through the AudioLoop when available, otherwise
    through the last socket that talked to this plugin."""
    if _CTX is not None:
        try:
            _CTX.emit(event, data)
            return
        except Exception as exc:
            print(f"[timer] emit via ctx failed: {exc}")
    if _SIO is not None:
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(_SIO.emit(event, data or {}, room=_SID))
        except RuntimeError:
            pass


def _timers() -> dict:
    return _TIMERS


def _next_id() -> str:
    global _SEQ
    _SEQ += 1
    return str(_SEQ)


def _snapshot() -> list:
    now = time.time()
    items = []
    for entry in _timers().values():
        remaining = max(0, entry["ends_at"] - now)
        items.append({
            "id": entry["id"],
            "label": entry["label"],
            "reminder": entry["reminder"],
            "ends_at": entry["ends_at"],
            "started_at": entry.get("started_at", now),
            "duration": entry.get("duration", 0),
            "remaining": round(remaining, 1),
        })
    items.sort(key=lambda item: item["ends_at"])
    return items


def _state_payload() -> dict:
    # 'active' means an audio session exists (bound by server.py), not that
    # Gemini has finished connecting - that distinction is irrelevant to timers.
    return {"timers": _snapshot(), "active": _CTX is not None}


def _broadcast_state():
    _emit("timer_update", {"timers": _snapshot()})


# ─────────────────────────────────────────────────────────────
# Duration / time parsing
# ─────────────────────────────────────────────────────────────

def _parse_duration(raw) -> int:
    """Turns '10m', '1h 30m', '90s', '1:30' or a bare number (minutes) into seconds."""
    if raw is None:
        return 0
    if isinstance(raw, (int, float)):
        return max(0, int(raw * 60))  # bare number = minutes

    text = str(raw).strip().lower()
    if not text:
        return 0

    clock = re.fullmatch(r"(\d+):(\d{2})(?::(\d{2}))?", text)
    if clock:
        first, second, third = int(clock.group(1)), int(clock.group(2)), clock.group(3)
        if third is not None:
            return first * 3600 + second * 60 + int(third)
        return first * 60 + second

    total = 0.0
    matched = False
    for value, unit in _DURATION_PART.findall(text):
        matched = True
        multiplier = _UNIT_SECONDS.get((unit or "").lower(), 60 if unit == "" else 0)
        total += float(value) * multiplier
    if not matched:
        return 0
    return max(0, int(round(total)))


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if secs or not parts:
        parts.append(f"{secs} second{'s' if secs != 1 else ''}")
    return " ".join(parts)


def _parse_when(raw: str):
    """Parses an ISO-ish datetime or a bare HH:MM (today, or tomorrow if past)."""
    text = str(raw).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return parsed
    except ValueError:
        pass

    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            clock = datetime.strptime(text, fmt)
        except ValueError:
            continue
        now = datetime.now().astimezone()
        candidate = now.replace(hour=clock.hour, minute=clock.minute, second=clock.second, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate
    return None


# ─────────────────────────────────────────────────────────────
# Core timer lifecycle
# ─────────────────────────────────────────────────────────────

async def _fire(timer_id: str, label: str, seconds: float, reminder: bool):
    try:
        await asyncio.sleep(seconds)
    except asyncio.CancelledError:
        return

    entry = _timers().pop(timer_id, None)
    if entry is None:
        return

    message = label if reminder else f"Timer '{label}' has finished"
    _broadcast_state()
    _emit("timer_finished", {"id": timer_id, "label": label, "reminder": reminder})
    _emit("status", {"msg": message})

    ctx = _CTX
    if ctx is not None:
        try:
            await ctx.notify_model(
                f"{message}. Tell the user now, in one short natural sentence"
                + (f" - the reminder was: {label}" if reminder else "")
                + "."
            )
        except Exception as exc:
            print(f"[timer] Could not notify the model: {exc}")


def _register(label: str, seconds: int, reminder: bool) -> str:
    timer_id = _next_id()
    now = time.time()
    task = asyncio.create_task(_fire(timer_id, label, seconds, reminder))
    _timers()[timer_id] = {
        "id": timer_id,
        "label": label,
        "ends_at": now + seconds,
        "started_at": now,
        "duration": seconds,
        "task": task,
        "reminder": reminder,
    }
    _broadcast_state()
    return timer_id


def _cancel(timer_id: str) -> bool:
    entry = _timers().pop(timer_id, None)
    if entry is None:
        return False
    entry["task"].cancel()
    _broadcast_state()
    return True


# ─────────────────────────────────────────────────────────────
# Tools
# ─────────────────────────────────────────────────────────────

@tool(
    name="set_timer",
    description=(
        "Sets a countdown timer. When it finishes, Scarlett is notified and tells the user. "
        "Use for 'set a timer for 10 minutes', 'remind me in 90 seconds', cooking timers, etc. "
        "The timer HUD at the top of the screen updates live."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "duration": {
                "type": "STRING",
                "description": "How long: '10m', '1h 30m', '90s', '1:30' (mm:ss), or a bare number of minutes. Not a timestamp.",
            },
            "label": {
                "type": "STRING",
                "description": "Short label said aloud when it fires, e.g. 'pasta' or 'tea'.",
            },
        },
        "required": ["duration"],
    },
)
async def set_timer(ctx, fc):
    bind_context(ctx)
    seconds = _parse_duration(fc.args.get("duration"))
    if seconds <= 0:
        return "I need a duration like '10m', '1h 30m' or '90s'."
    if seconds > MAX_SECONDS:
        return "That's longer than a day - set a reminder with set_reminder instead."

    label = (fc.args.get("label") or "Timer").strip() or "Timer"
    timer_id = _register(label, seconds, reminder=False)
    return f"Timer set for {_format_duration(seconds)} (ID {timer_id}, label '{label}')."


@tool(
    name="set_reminder",
    description=(
        "Sets a reminder for a specific time or date, e.g. 'remind me at 18:30 to call mum'. "
        "For durations from now ('in 20 minutes') use set_timer instead."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "when": {
                "type": "STRING",
                "description": "Local time as ISO 8601 ('2026-12-01T18:30:00') or 'HH:MM' (today, or tomorrow if that time has passed).",
            },
            "message": {
                "type": "STRING",
                "description": "What to remind the user about, phrased as the thing to say.",
            },
        },
        "required": ["when", "message"],
    },
)
async def set_reminder(ctx, fc):
    bind_context(ctx)
    target = _parse_when(fc.args.get("when") or "")
    if target is None:
        return "I couldn't understand that time - give me something like '18:30' or '2026-12-01T18:30:00'."

    seconds = int((target - datetime.now().astimezone()).total_seconds())
    if seconds <= 0:
        return "That time is in the past already."

    message = (fc.args.get("message") or "Reminder").strip() or "Reminder"
    timer_id = _register(message, seconds, reminder=True)
    return f"Reminder set for {target.strftime('%a %d %b at %H:%M')} (ID {timer_id})."


@tool(
    name="list_timers",
    description="Lists active timers and reminders with the time remaining on each.",
    parameters={"type": "OBJECT", "properties": {}},
)
async def list_timers(ctx, fc):
    bind_context(ctx)
    timers = _timers()
    if not timers:
        return "No timers or reminders are running."

    now = time.time()
    lines = []
    for entry in sorted(timers.values(), key=lambda item: item["ends_at"]):
        remaining = max(0, int(entry["ends_at"] - now))
        kind = "Reminder" if entry["reminder"] else "Timer"
        lines.append(f"- {kind} '{entry['label']}' (ID {entry['id']}): {_format_duration(remaining)} left")
    return "\n".join(lines)


@tool(
    name="cancel_timer",
    description="Cancels an active timer or reminder by its ID.",
    parameters={
        "type": "OBJECT",
        "properties": {
            "timer_id": {
                "type": "STRING",
                "description": "The ID returned when the timer was set (see list_timers).",
            }
        },
        "required": ["timer_id"],
    },
)
async def cancel_timer(ctx, fc):
    bind_context(ctx)
    timer_id = str(fc.args.get("timer_id") or "").strip()
    entry = _timers().get(timer_id)
    if entry is None:
        return f"No timer with ID '{timer_id}'. Use list_timers to see what's running."

    _cancel(timer_id)
    kind = "Reminder" if entry["reminder"] else "Timer"
    return f"Cancelled {kind.lower()} '{entry['label']}' (ID {timer_id})."


# ─────────────────────────────────────────────────────────────
# UI actions (Timer HUD)
# ─────────────────────────────────────────────────────────────

@ui_action("timer_state_request")
async def ui_timer_state_request(sio, sid, data):
    _bind_sio(sio, sid)
    await sio.emit("timer_state", _state_payload(), room=sid)


@ui_action("timer_create")
async def ui_timer_create(sio, sid, data):
    _bind_sio(sio, sid)

    seconds = 0
    if data.get("seconds") is not None:
        try:
            seconds = int(float(data["seconds"]))
        except (TypeError, ValueError):
            seconds = 0
    if seconds <= 0:
        seconds = _parse_duration(data.get("duration"))

    if seconds <= 0:
        await sio.emit("timer_error", {"message": "Enter a duration greater than zero."}, room=sid)
        return
    if seconds > MAX_SECONDS:
        await sio.emit("timer_error", {"message": "Timers can be at most 24 hours."}, room=sid)
        return

    label = str(data.get("label") or "").strip() or "Timer"
    timer_id = _register(label, seconds, reminder=False)
    await sio.emit("timer_state", _state_payload(), room=sid)
    print(f"[timer] UI created timer {timer_id} ({seconds}s, '{label}')")


@ui_action("timer_cancel")
async def ui_timer_cancel(sio, sid, data):
    _bind_sio(sio, sid)
    timer_id = str(data.get("id") or "").strip()
    if not _cancel(timer_id):
        await sio.emit("timer_error", {"message": "That timer is no longer running."}, room=sid)
        return
    await sio.emit("timer_state", _state_payload(), room=sid)
