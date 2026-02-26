"""Google Calendar API wrapper with OAuth2"""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]

_ROOT = Path(__file__).parent.parent
CREDENTIALS_PATH = _ROOT / "credentials.json"
TOKEN_PATH = _ROOT / "token.json"


def _get_credentials() -> Optional[Credentials]:
    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _save_token(creds)
        return creds
    return None


def _save_token(creds: Credentials):
    with open(TOKEN_PATH, "w") as f:
        f.write(creds.to_json())


def authorize_interactive() -> Credentials:
    """Run OAuth2 flow in browser. Call from /auth/google route."""
    if not CREDENTIALS_PATH.exists():
        raise FileNotFoundError(
            f"credentials.json not found at {CREDENTIALS_PATH}. "
            "Download it from Google Cloud Console."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
    creds = flow.run_local_server(port=0)
    _save_token(creds)
    return creds


def is_authorized() -> bool:
    creds = _get_credentials()
    return creds is not None and creds.valid


def get_service():
    creds = _get_credentials()
    if not creds:
        raise RuntimeError("Not authorized. Visit /auth/google to authorize.")
    return build("calendar", "v3", credentials=creds)


def create_concert_event(
    title: str,
    ticket_sale_date: datetime,
    artist: Optional[str] = None,
    venue: Optional[str] = None,
    event_date: Optional[str] = None,
    event_url: Optional[str] = None,
    reminders: Optional[list] = None,
    calendar_id: str = "primary",
    timezone_str: str = "Asia/Taipei",
) -> str:
    """Create a Calendar event for the ticket sale date. Returns event id."""
    service = get_service()

    # Event title with [票] prefix
    cal_title = f"[票] {title}"

    # Build description
    desc_parts = []
    if artist:
        desc_parts.append(f"藝人：{artist}")
    if venue:
        desc_parts.append(f"場地：{venue}")
    if event_date:
        desc_parts.append(f"演唱會日期：{event_date}")
    if event_url:
        desc_parts.append(f"售票連結：{event_url}")
    description = "\n".join(desc_parts)

    # All-day event on ticket_sale_date
    date_str = ticket_sale_date.strftime("%Y-%m-%d")

    default_reminders = [
        {"method": "email", "minutes": 10080},
        {"method": "email", "minutes": 1440},
        {"method": "popup", "minutes": 60},
    ]
    reminder_overrides = reminders if reminders is not None else default_reminders

    event_body = {
        "summary": cal_title,
        "description": description,
        "start": {"date": date_str, "timeZone": timezone_str},
        "end": {"date": date_str, "timeZone": timezone_str},
        "reminders": {
            "useDefault": False,
            "overrides": reminder_overrides,
        },
    }

    try:
        result = service.events().insert(calendarId=calendar_id, body=event_body).execute()
        return result["id"]
    except HttpError as e:
        raise RuntimeError(f"Google Calendar API error: {e}") from e


def delete_event(event_id: str, calendar_id: str = "primary"):
    service = get_service()
    try:
        service.events().delete(calendarId=calendar_id, eventId=event_id).execute()
    except HttpError as e:
        raise RuntimeError(f"Failed to delete event {event_id}: {e}") from e
