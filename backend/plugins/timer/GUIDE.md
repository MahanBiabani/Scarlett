# Timer plugin

Tools: `set_timer`, `set_reminder`, `list_timers`, `cancel_timer`.

## Duration format

`set_timer` takes a **duration string**, not a timestamp: `"10m"`, `"1h 30m"`, `"90s"`,
`"1:30"` (minutes:seconds), or a bare number which means minutes (`"25"` = 25 minutes).

- "in 20 minutes" -> `set_timer(duration="20m", label="...")`
- "remind me at 18:30" -> `set_reminder(when="18:30", message="call mum")`
- "remind me tomorrow at 9" -> `set_reminder(when="<tomorrow's date>T09:00:00", ...)`

## Behaviour

- Timers live in the backend process, so stopping/starting Scarlett keeps them visible and running;
  only a full backend restart clears them. The timer HUD at the top of the screen can list, create and cancel them.
- When a timer fires, the user hears about it automatically and the HUD shows a toast.
  Don't poll `list_timers` afterwards.
- Always keep the `label` short; it is spoken aloud.
- `set_reminder` accepts local times. If the user only gives a clock time that has already passed
  today, it's scheduled for tomorrow - say which day you set it for.
- Use `cancel_timer` with the ID returned by `set_timer`/`list_timers`; never invent IDs.
