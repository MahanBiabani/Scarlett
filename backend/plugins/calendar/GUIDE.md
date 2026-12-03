# Google Calendar plugin

Tools: `list_calendar_events`, `create_calendar_event`, `delete_calendar_event`.

## Setup

1. In the same Google Cloud project used for email, enable the **Google Calendar API**.
2. Put your desktop-app OAuth client as `credentials.json` in `backend/plugins/calendar/`.
   (The plugin also falls back to `backend/plugins/email/credentials.json` and
   `backend/credentials.json`, so one client can serve both plugins.)
3. Ask for something calendar-related. The first call opens a browser for consent and saves
   `token.json` in the calendar plugin folder. The requested scope is full read/write Calendar.

If setup is missing, the tool returns instructions - relay them instead of pretending it worked.

## Dates and times

- Use ISO 8601 with the user's local offset: `2026-12-01T13:00:00+03:30`.
- A bare date (`2026-12-01`) means an **all-day** event; its end defaults to the next day
  (Google's end date is exclusive).
- A timed event without `end` defaults to one hour.
- Relative phrases must be resolved against the current date before calling the tool; never send
  "tomorrow" as a value.

## Behaviour

- Always `list_calendar_events` before deleting or claiming an event doesn't exist; use the real
  event ID it returns, never an invented one.
- `create_calendar_event` and `delete_calendar_event` require explicit user confirmation, so the
  user sees exactly what will change.
- Times returned by the list tool are already localised; repeat day + time naturally.
- The event ID is for the primary calendar only - shared/other calendars are not searched.
