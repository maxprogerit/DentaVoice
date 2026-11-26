"""Google Calendar provider (REST via httpx, OAuth refresh token per clinic).

Endpoints and scopes verified against Google's docs (2026-11-26):
- POST https://www.googleapis.com/calendar/v3/freeBusy             scope calendar.freebusy
- POST/PATCH/DELETE .../calendars/{calendarId}/events[/{eventId}]   scope calendar.events
- POST https://oauth2.googleapis.com/token  (grant_type=authorization_code | refresh_token)

Idempotency: we create events with a client-supplied id ("dv" + appointment uuid hex; Google
allows base32hex characters a-v and 0-9). A retry of the same booking gets 409 and is treated
as success.
"""

import time
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from app.scheduling.base import ExternalBooking, Interval, PractitionerRef, SchedulingError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - URL, not a secret
API = "https://www.googleapis.com/calendar/v3"
SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
]


def authorization_url(client_id: str, redirect_uri: str, state: str) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(
    http: httpx.AsyncClient, client_id: str, client_secret: str, redirect_uri: str, code: str
) -> dict[str, Any]:
    resp = await http.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    if resp.status_code != 200:
        raise SchedulingError(f"google token exchange failed: HTTP {resp.status_code}")
    data: dict[str, Any] = resp.json()
    return data


def event_id_for(booking: ExternalBooking) -> str:
    return "dv" + booking.appointment_id.hex


class GoogleCalendarProvider:
    name = "google"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        default_calendar_id: str = "primary",
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._default_calendar = default_calendar_id
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(5.0))
        self._token: str | None = None
        self._token_expiry = 0.0

    async def _access_token(self) -> str:
        if self._token and time.monotonic() < self._token_expiry - 60:
            return self._token
        resp = await self._http.post(
            TOKEN_URL,
            data={
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "refresh_token": self._refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code != 200:
            raise SchedulingError(f"google token refresh failed: HTTP {resp.status_code}")
        data = resp.json()
        self._token = str(data["access_token"])
        self._token_expiry = time.monotonic() + float(data.get("expires_in", 3600))
        return self._token

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        token = await self._access_token()
        try:
            return await self._http.request(
                method, url, headers={"Authorization": f"Bearer {token}"}, **kwargs
            )
        except httpx.HTTPError as exc:
            raise SchedulingError(f"google calendar unreachable: {type(exc).__name__}") from exc

    def _calendar(self, practitioner: PractitionerRef) -> str:
        return practitioner.external_calendar_id or self._default_calendar

    async def busy(
        self, practitioner: PractitionerRef, start: datetime, end: datetime
    ) -> list[Interval]:
        cal = self._calendar(practitioner)
        resp = await self._request(
            "POST",
            f"{API}/freeBusy",
            json={"timeMin": start.isoformat(), "timeMax": end.isoformat(), "items": [{"id": cal}]},
        )
        if resp.status_code != 200:
            raise SchedulingError(f"google freeBusy failed: HTTP {resp.status_code}")
        entry = resp.json().get("calendars", {}).get(cal, {})
        if entry.get("errors"):
            raise SchedulingError(
                f"google freeBusy calendar error: {entry['errors'][0].get('reason')}"
            )
        return [
            Interval(datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"]))
            for b in entry.get("busy", [])
        ]

    def _event_body(self, booking: ExternalBooking) -> dict[str, Any]:
        return {
            "summary": booking.title,
            "description": booking.description,
            "start": {"dateTime": booking.start.isoformat()},
            "end": {"dateTime": booking.end.isoformat()},
            "extendedProperties": {
                "private": {"dentavoice_appointment_id": str(booking.appointment_id)}
            },
        }

    async def create(self, practitioner: PractitionerRef, booking: ExternalBooking) -> str:
        cal = quote(self._calendar(practitioner), safe="")
        event_id = event_id_for(booking)
        resp = await self._request(
            "POST",
            f"{API}/calendars/{cal}/events",
            params={"sendUpdates": "none"},
            json={"id": event_id, **self._event_body(booking)},
        )
        if resp.status_code == 409:  # already created by an earlier attempt
            return event_id
        if resp.status_code not in (200, 201):
            raise SchedulingError(f"google event insert failed: HTTP {resp.status_code}")
        return str(resp.json()["id"])

    async def update(
        self, practitioner: PractitionerRef, external_id: str, booking: ExternalBooking
    ) -> None:
        cal = quote(self._calendar(practitioner), safe="")
        resp = await self._request(
            "PATCH",
            f"{API}/calendars/{cal}/events/{quote(external_id, safe='')}",
            params={"sendUpdates": "none"},
            json=self._event_body(booking),
        )
        if resp.status_code != 200:
            raise SchedulingError(f"google event patch failed: HTTP {resp.status_code}")

    async def cancel(self, practitioner: PractitionerRef, external_id: str) -> None:
        cal = quote(self._calendar(practitioner), safe="")
        resp = await self._request(
            "DELETE",
            f"{API}/calendars/{cal}/events/{quote(external_id, safe='')}",
            params={"sendUpdates": "none"},
        )
        if resp.status_code not in (200, 204, 404, 410):
            raise SchedulingError(f"google event delete failed: HTTP {resp.status_code}")
