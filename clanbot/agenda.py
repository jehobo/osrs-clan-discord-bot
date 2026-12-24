"""The clan agenda: a Google Calendar (GOOGLE_CALENDAR_ID) where the bot adds the Skill of the Week and Boss of the
Week events every week. It uses the same Google service account as the clan sheet; the calendar has to be shared
with that account ("Make changes to events") and the Google Calendar API turned on in its Google Cloud project."""
import asyncio
from datetime import datetime
from urllib.parse import quote

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
API = "https://www.googleapis.com/calendar/v3/calendars"


class AgendaError(Exception):
    """The calendar didn't accept the request; the message says why (e.g. not shared with the bot)."""


class Agenda:
    def __init__(self, service_account_file: str, calendar_id: str):
        self.calendar_id = calendar_id
        self._file = service_account_file
        self._session: AuthorizedSession | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.calendar_id)

    async def add_event(self, title: str, description: str, start: datetime, end: datetime,
                        location: str = "") -> tuple[str, str]:
        """Add an event; returns (event id, link to open it in Google Calendar)."""
        body = {"summary": title, "description": description, "location": location,
                "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}
        data = await asyncio.to_thread(self._request, "POST", "/events", body)
        return data["id"], data.get("htmlLink", "")

    async def update_event(self, event_id: str, title: str, description: str, start: datetime, end: datetime,
                           location: str = "") -> str:
        """Change an event the bot made (title, text, time, place); returns its link."""
        body = {"summary": title, "description": description, "location": location,
                "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}
        data = await asyncio.to_thread(self._request, "PATCH", f"/events/{quote(event_id)}", body)
        return data.get("htmlLink", "")

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        if self._session is None:
            self._session = AuthorizedSession(Credentials.from_service_account_file(self._file, scopes=SCOPES))
        resp = self._session.request(method, f"{API}/{quote(self.calendar_id)}{path}", json=body, timeout=30)
        if not resp.ok:
            try:
                message = resp.json().get("error", {}).get("message", "")
            except ValueError:
                message = resp.text[:200]
            raise AgendaError(f"Google Calendar answered HTTP {resp.status_code}: {message}")
        return resp.json() if resp.content else {}
