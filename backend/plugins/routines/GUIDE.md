# Routines plugin

Tools: `create_routine`, `list_routines`, `set_routine_enabled`, `delete_routine`,
`run_routine_now`.

## What this is

A routine is a named list of tool calls that runs on its own, once a day at a
given time, and reports the result back — e.g. "every morning at 7, check
the weather and today's calendar and tell me". You can create, list, pause/
resume and delete routines directly; there's no Settings UI for them yet, so
voice/chat is the only way in.

When creating one:
- Only use a `tool` name you're sure is real and currently registered — don't
  guess. If you're not sure a tool exists or what arguments it takes, check
  rather than inventing one; `create_routine` will reject an unknown name,
  but a wrong argument shape inside valid JSON won't be caught until the
  routine actually runs.
- `args_json` must be a JSON **object** string, even for a single argument,
  e.g. `'{"city": "Tehran,IR"}'`, or `'{}'` for a tool that takes none.
- A step can't target `create_routine`, `delete_routine`, `set_routine_enabled`,
  `list_routines`, or `run_routine_now` themselves — a routine can't manage
  routines (including itself) or chain into other routines.
- `delete_routine` needs the user's confirmation (it's permanent) — don't
  call it on a guess; check with them first if there's any doubt which one
  they mean.

## Schema (`routines_store/routines.json`)

This is what `create_routine` writes, and what the engine reads on every
scheduler tick. You don't need to edit it by hand, but it's useful to know
the shape when debugging what got created:

```json
{
  "routines": [
    {
      "id": "morning-briefing",
      "name": "Morning briefing",
      "enabled": true,
      "schedule": { "type": "daily", "at": "07:00" },
      "steps": [
        { "tool": "get_weather", "args": {} },
        { "tool": "list_calendar_events", "args": { "range": "today" } }
      ]
    }
  ]
}
```

- `schedule.type` only supports `"daily"` right now, checked roughly every
  30 seconds and firing once per local day at `at` (24h `"HH:MM"`). Any other
  type is simply never due — it won't error, it just won't fire.
- `steps[].tool` must be the exact registered name of another tool (see
  `/api/tools/list` or any plugin's own tool names). `args` must match that
  tool's own parameter schema.
- A step whose tool is disabled in Settings, or needs confirmation, is
  handled exactly like a live tool call: disabled -> a message back, not an
  error; confirmation required -> asks the laptop UI (or an armed Telegram
  chat), and denies itself after `TOOL_CONFIRM_TIMEOUT` seconds if nobody
  answers. Don't expect a routine built from confirmation-gated tools to
  ever complete unattended.
- One step failing does not stop the rest of the chain — the summary says
  plainly which step failed and keeps going.

## Delivery

- If a Scarlett session is live (laptop, or one Telegram started
  headlessly), the result is handed to you via a system notification so
  *you* report it — in your own words, briefly. Never just read the raw
  tool output back verbatim.
- If no session is live, the result goes out as a plain Telegram message to
  the configured owner, if `TELEGRAM_BOT_TOKEN`/`TELEGRAM_ALLOWED_USER_IDS`
  are set.
- If neither is available, the result is only logged on the backend —
  nobody is told live, but nothing is silently dropped from disk (it's
  still saved as that routine's `last_result_summary`).

## Usage

- `create_routine` — name, `schedule_at` ("HH:MM", 24h local time), and a
  list of `{tool, args_json}` steps. Returns the new routine's id.
- `list_routines` — see what's configured, whether it's enabled, and when
  it last ran. Use this to get a valid id for the tools below.
- `set_routine_enabled` — pause or resume one without deleting it.
- `delete_routine` — permanently remove one. Confirm with the user first.
- `run_routine_now` — trigger one out of schedule, e.g. "run my morning
  briefing now". It returns immediately ("I'll report back shortly") — the
  real result arrives a moment later as a separate notification, the same
  way `run_cmd` or `generate_cad` report back asynchronously.
