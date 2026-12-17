"""
Google Calendar plugin.

Uses the same desktop-app OAuth pattern as the email plugin, but with a
separate token because it requests the Calendar scope. Credentials are
looked up in this folder first, then in the email plugin's folder (one
Google Cloud client can serve both), then backend/credentials.json.

The first calendar call opens a browser for consent and stores
capabilities in token.json next to this file. Blocking Google API calls run
in a worker thread so the voice session keeps streaming.
"""

import asyncio
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from plugins.base import tool

_SCOPES = ["https://www.googleapis.com/auth/calendar"]
_PLUGIN_DIR = Path(__file__).resolve().parent
_TOKEN_PATH = _PLUGIN_DIR / "token.json"
_CREDENTIAL_CANDIDATES = [
    _PLUGIN_DIR / "credentials.json",
    _PLUGIN_DIR.parent / "email" / "credentials.json",
    _PLUGIN_DIR.parent.parent / "credentials.json",
]

_service = None
_build_lock = threading.Lock()


def _local_tz():
    return datetime.now().astimezone().tzinfo


def _auth_help() -> str:
    return (
        "Calendar isn't set up yet. Put your Google OAuth 'credentials.json' in "
        "backend/plugins/calendar/ (or reuse the one from backend/plugins/email/), make sure the "
        "Google Calendar API is enabled for that project, then ask again - the first call opens a "
        "browser to authorise access."
    )


def _build_service():
    """Blocking: loads/refreshes/creates credentials and builds the API client."""
    global _service

    with _build_lock:
        if _service is not None:
            return _service

        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise RuntimeError(
                "Google Calendar libraries aren't installed: pip install "
                "google-api-python-client google-auth google-auth-oauthlib"
            ) from exc

        credentials = None
        if _TOKEN_PATH.exists():
            try:
                credentials = Credentials.from_authorized_user_file(str(_TOKEN_PATH), _SCOPES)
            except Exception:
                credentials = None

            if credentials is not None:
                granted = set(credentials.scopes or [])
                if not set(_SCOPES).issubset(granted):
                    credentials = None  # token from a different scope set

        if credentials is None or not credentials.valid:
            if credentials is not None and credentials.expired and credentials.refresh_token:
                credentials.refresh(Request())
            else:
                credentials_file = next(
                    (path for path in _CREDENTIAL_CANDIDATES if path.exists()), None
                )
                if credentials_file is None:
                    raise FileNotFoundError("credentials.json not found")

                flow = InstalledAppFlow.from_client_secrets_file(str(credentials_file), _SCOPES)
                credentials = flow.run_local_server(host="127.0.0.1", port=0)

            _TOKEN_PATH.write_text(credentials.to_json(), encoding="utf-8")

        _service = build("calendar", "v3", credentials=credentials, cache_discovery=False)
        return _service


async def _get_service():
    """Returns (service, error_message)."""
    try:
        return await asyncio.to_thread(_build_service), None
    except FileNotFoundError:
        return None, _auth_help()
    except Exception as exc:
        return None, f"Calendar authentication failed: {exc}"


def _parse_start(value: str):
    """Returns (datetime, is_all_day) or raises ValueError."""
    text = (value or "").strip()
    if not text:
        raise ValueError("empty datetime")

    if len(text) == 10:
        return datetime.fromisoformat(text).date(), True

    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_local_tz())
    return parsed, False


def _format_event(event: dict) -> str:
    start = event.get("start", {})
    when = start.get("dateTime") or start.get("date") or ""
    if start.get("dateTime"):
        try:
            moment = datetime.fromisoformat(start["dateTime"].replace("Z", "+00:00"))
            when = moment.astimezone(_local_tz()).strftime("%a %d %b, %H:%M")
        except ValueError:
            pass

    line = f"- {when}: {event.get('summary', '(no title)')}"
    if event.get("location"):
        line += f" @ {event['location']}"
    if event.get("id"):
        line += f" [id: {event['id']}]"
    return line


@tool(
    name="list_calendar_events",
    description=(
        "Lists upcoming Google Calendar events. Use for 'what's on today?', 'do I have meetings "
        "tomorrow?', or to find an event before rescheduling it. Returns times, titles, locations "
        "and event IDs."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "days_ahead": {
                "type": "INTEGER",
                "description": "How many days to look ahead, 1-30. Defaults to 7.",
            },
            "query": {
                "type": "STRING",
                "description": "Optional text to search for in event titles/details, e.g. 'dentist'.",
            },
            "max_results": {
                "type": "INTEGER",
                "description": "Maximum number of events to return, 1-25. Defaults to 10.",
            },
        },
    },
)
async def list_calendar_events(ctx, fc):
    service, error = await _get_service()
    if error:
        return error

    try:
        days = max(1, min(int(fc.args.get("days_ahead") or 7), 30))
    except (TypeError, ValueError):
        days = 7
    try:
        limit = max(1, min(int(fc.args.get("max_results") or 10), 25))
    except (TypeError, ValueError):
        limit = 10

    now = datetime.now().astimezone()
    params = {
        "calendarId": "primary",
        "timeMin": now.isoformat(),
        "timeMax": (now + timedelta(days=days)).isoformat(),
        "maxResults": limit,
        "singleEvents": True,
        "orderBy": "startTime",
    }
    query = (fc.args.get("query") or "").strip()
    if query:
        params["q"] = query

    def _fetch():
        return service.events().list(**params).execute(num_retries=3)

    try:
        result = await asyncio.to_thread(_fetch)
    except Exception as exc:
        return f"Couldn't read the calendar: {exc}"

    events = result.get("items", [])
    if not events:
        return f"No calendar events in the next {days} day{'s' if days != 1 else ''}."
    return f"Upcoming events:\n" + "\n".join(_format_event(event) for event in events)


@tool(
    name="create_calendar_event",
    description=(
        "Creates a Google Calendar event. Use when the user says to add/book something, e.g. "
        "'put lunch with Sam on Friday at 1pm'. Needs a title and start time; end is optional "
        "(defaults to one hour, or the whole day for a date-only start)."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "title": {"type": "STRING", "description": "Event title."},
            "start": {
                "type": "STRING",
                "description": "Start as ISO 8601 with local offset ('2026-12-01T13:00:00+03:30'), or a date ('2026-12-01') for an all-day event.",
            },
            "end": {
                "type": "STRING",
                "description": "Optional end, same format as start. Defaults to start + 1 hour, or the next day for all-day events.",
            },
            "description": {"type": "STRING", "description": "Optional notes/description."},
            "location": {"type": "STRING", "description": "Optional location."},
        },
        "required": ["title", "start"],
    },
    requires_confirmation=True,
)
async def create_calendar_event(ctx, fc):
    service, error = await _get_service()
    if error:
        return error

    title = (fc.args.get("title") or "").strip()
    if not title:
        return "An event needs a title."

    try:
        start, all_day = _parse_start(fc.args.get("start"))
        end_arg = fc.args.get("end")
        if end_arg:
            end, end_all_day = _parse_start(end_arg)
            if end_all_day != all_day:
                return "Start and end must both be dates, or both be date-times."
        elif all_day:
            end = start + timedelta(days=1)
        else:
            end = start + timedelta(hours=1)
    except ValueError:
        return "I couldn't parse that date/time - use ISO 8601 like '2026-12-01T13:00:00'."

    if all_day:
        if end <= start:
            return "The end date must be after the start date."
        body = {
            "summary": title,
            "start": {"date": start.isoformat()},
            "end": {"date": end.isoformat()},
        }
    else:
        if end <= start:
            return "The end time must be after the start time."
        body = {
            "summary": title,
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()},
        }

    if fc.args.get("description"):
        body["description"] = fc.args["description"]
    if fc.args.get("location"):
        body["location"] = fc.args["location"]

    def _insert():
        return service.events().insert(calendarId="primary", body=body).execute()

    try:
        created = await asyncio.to_thread(_insert)
    except Exception as exc:
        return f"Couldn't create the event: {exc}"

    when = start.strftime("%a %d %b") if all_day else start.strftime("%a %d %b at %H:%M")
    link = created.get("htmlLink")
    return f"Created '{title}' on {when}." + (f" Link: {link}" if link else "")


@tool(
    name="delete_calendar_event",
    description="Deletes a Google Calendar event by its ID (get the ID from list_calendar_events).",
    parameters={
        "type": "OBJECT",
        "properties": {
            "event_id": {"type": "STRING", "description": "The event ID from list_calendar_events."}
        },
        "required": ["event_id"],
    },
    requires_confirmation=True,
)
async def delete_calendar_event(ctx, fc):
    service, error = await _get_service()
    if error:
        return error

    event_id = (fc.args.get("event_id") or "").strip()
    if not event_id:
        return "I need the event ID from list_calendar_events."

    def _delete():
        service.events().delete(calendarId="primary", eventId=event_id).execute(num_retries=3)

    try:
        await asyncio.to_thread(_delete)
    except Exception as exc:
        return f"Couldn't delete that event: {exc}"
    return f"Event {event_id} deleted."
