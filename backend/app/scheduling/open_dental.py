"""Open Dental provider (remote API).

Verified against Open Dental's API docs (opendental.com/site/api*.html, 2026-11-26):
- Base URL https://api.opendental.com/api/v1, header "Authorization: ODFHIR {DeveloperKey}/{CustomerKey}",
  Content-Type application/json.
- GET /appointments?dateStart&dateEnd (yyyy-MM-dd, inclusive), 100 rows per page via Offset.
- POST /appointments {PatNum, Op, AptDateTime "yyyy-MM-dd HH:mm:ss", Pattern, ProvNum, Note} -> 201.
- PUT /appointments/{AptNum} (only sent fields change); PUT /appointments/{AptNum}/Break
  {"sendToUnscheduledList": "true"} (only Scheduled appointments can be broken).
- GET /patients/Simple?LName&FName; POST /patients {LName, FName, WirelessPhone} -> 201.
- Pattern: one character per 5 minutes ('X' = provider time).
- Times are the office's local time. 429 means throttled: retry after Retry-After.

Throttling: the remote API allows about one request per second per key, so this provider caches
each day's appointment list briefly and reuses it for every practitioner. Offices that need more
throughput run Open Dental's Local API / API Service, which is not throttled (same endpoints).

Idempotency: the appointment Note carries "DV:<appointment id>". Before creating, we look for an
existing appointment with that marker at the same time and reuse it.
"""

import asyncio
import time
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx

from app.scheduling.base import ExternalBooking, Interval, PractitionerRef, SchedulingError

DEFAULT_BASE_URL = "https://api.opendental.com/api/v1"
FMT = "%Y-%m-%d %H:%M:%S"
PAGE = 100
BLOCKING = {"Scheduled", "Complete", "ASAP"}


class OpenDentalProvider:
    name = "open_dental"

    def __init__(
        self,
        developer_key: str,
        customer_key: str,
        op_num: int,
        timezone: str,
        base_url: str = DEFAULT_BASE_URL,
        http: httpx.AsyncClient | None = None,
        cache_seconds: float = 30.0,
    ) -> None:
        if not developer_key or not customer_key:
            raise SchedulingError("open dental keys are not configured")
        self._tz = ZoneInfo(timezone)
        self._op = op_num
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        self._base = base_url.rstrip("/")
        self._headers = {
            "Authorization": f"ODFHIR {developer_key}/{customer_key}",
            "Content-Type": "application/json",
        }
        self._cache: dict[tuple[date, date], tuple[float, list[dict[str, Any]]]] = {}
        self._cache_seconds = cache_seconds

    @classmethod
    def from_integration(
        cls, config: dict[str, Any], customer_key: str, developer_key: str, timezone: str
    ) -> "OpenDentalProvider":
        return cls(
            developer_key,
            customer_key,
            int(config.get("op_num", 1)),
            timezone,
            str(config.get("base_url") or DEFAULT_BASE_URL),
        )

    # ---------- HTTP ----------

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(3):
            try:
                resp = await self._http.request(
                    method, f"{self._base}{path}", headers=self._headers, **kwargs
                )
            except httpx.HTTPError as exc:
                raise SchedulingError(f"open dental unreachable: {type(exc).__name__}") from exc
            if resp.status_code != 429 or attempt == 2:
                return resp
            await asyncio.sleep(min(float(resp.headers.get("Retry-After", "1") or 1), 5.0))
        raise SchedulingError("open dental throttled")  # pragma: no cover

    def _check(self, resp: httpx.Response, what: str, ok: tuple[int, ...] = (200,)) -> None:
        if resp.status_code not in ok:
            # Status only: Open Dental error bodies can echo patient data.
            raise SchedulingError(f"open dental {what} failed: HTTP {resp.status_code}")

    # ---------- reads ----------

    async def _appointments(self, start: date, end: date) -> list[dict[str, Any]]:
        key = (start, end)
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < self._cache_seconds:
            return cached[1]
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            params: dict[str, Any] = {"dateStart": start.isoformat(), "dateEnd": end.isoformat()}
            if offset:
                params["Offset"] = offset
            resp = await self._request("GET", "/appointments", params=params)
            self._check(resp, "appointments list")
            page = resp.json()
            rows.extend(page)
            if len(page) < PAGE:
                break
            offset += PAGE
        self._cache[key] = (time.monotonic(), rows)
        return rows

    def _interval(self, row: dict[str, Any]) -> Interval:
        start = datetime.strptime(row["AptDateTime"], FMT).replace(tzinfo=self._tz)
        minutes = 5 * max(1, len(str(row.get("Pattern") or "X")))
        return Interval(start, start + timedelta(minutes=minutes))

    async def busy(
        self, practitioner: PractitionerRef, start: datetime, end: datetime
    ) -> list[Interval]:
        prov = str(practitioner.external_provider_id or "")
        window = Interval(start, end)
        rows = await self._appointments(
            start.astimezone(self._tz).date(), end.astimezone(self._tz).date()
        )
        out = []
        for r in rows:
            if r.get("AptStatus") not in BLOCKING:
                continue
            if prov and str(r.get("ProvNum")) != prov:
                continue
            iv = self._interval(r)
            if iv.overlaps(window):
                out.append(iv)
        return out

    # ---------- writes ----------

    async def _patient(self, name: str, phone: str) -> int:
        parts = name.split()
        first, last = (parts[0], " ".join(parts[1:])) if len(parts) > 1 else (name, "Unknown")
        digits = "".join(ch for ch in phone if ch.isdigit())
        resp = await self._request(
            "GET", "/patients/Simple", params={"LName": last, "FName": first}
        )
        self._check(resp, "patient search")
        for p in resp.json():
            phones = [
                "".join(ch for ch in str(p.get(k) or "") if ch.isdigit())
                for k in ("WirelessPhone", "HmPhone", "WkPhone")
            ]
            if digits and any(
                ph and (ph.endswith(digits[-10:]) or digits.endswith(ph)) for ph in phones
            ):
                return int(p["PatNum"])
        resp = await self._request(
            "POST", "/patients", json={"LName": last, "FName": first, "WirelessPhone": phone}
        )
        self._check(resp, "patient create", ok=(200, 201))
        return _id_from(resp, "PatNum")

    async def create(self, practitioner: PractitionerRef, booking: ExternalBooking) -> str:
        marker = f"DV:{booking.appointment_id}"
        local = booking.start.astimezone(self._tz)
        self._cache.clear()
        for row in await self._appointments(local.date(), local.date()):
            if marker in str(row.get("Note") or "") and row.get("AptStatus") in BLOCKING:
                return str(row["AptNum"])  # created by an earlier attempt
        pat_num = await self._patient(booking.patient_name, booking.patient_phone)
        body: dict[str, Any] = {
            "PatNum": pat_num,
            "Op": self._op,
            "AptDateTime": local.strftime(FMT),
            "Pattern": _pattern(booking),
            "Note": f"{booking.title}. {marker}",
        }
        if practitioner.external_provider_id:
            body["ProvNum"] = int(practitioner.external_provider_id)
        resp = await self._request("POST", "/appointments", json=body)
        self._check(resp, "appointment create", ok=(200, 201))
        self._cache.clear()
        return str(_id_from(resp, "AptNum"))

    async def update(
        self, practitioner: PractitionerRef, external_id: str, booking: ExternalBooking
    ) -> None:
        body: dict[str, Any] = {
            "AptDateTime": booking.start.astimezone(self._tz).strftime(FMT),
            "Pattern": _pattern(booking),
        }
        if practitioner.external_provider_id:
            body["ProvNum"] = int(practitioner.external_provider_id)
        resp = await self._request("PUT", f"/appointments/{int(external_id)}", json=body)
        self._check(resp, "appointment update")
        self._cache.clear()

    async def cancel(self, practitioner: PractitionerRef, external_id: str) -> None:
        resp = await self._request(
            "PUT", f"/appointments/{int(external_id)}/Break", json={"sendToUnscheduledList": "true"}
        )
        if resp.status_code == 404:
            return
        self._check(resp, "appointment break")
        self._cache.clear()


def _pattern(booking: ExternalBooking) -> str:
    minutes = int((booking.end - booking.start).total_seconds() // 60)
    return "X" * max(1, minutes // 5)


def _id_from(resp: httpx.Response, field: str) -> int:
    """201 responses carry the new object (and a Location header); accept either."""
    try:
        data = resp.json()
        if isinstance(data, dict) and field in data:
            return int(data[field])
    except ValueError:
        pass
    location = resp.headers.get("location", "")
    tail = urlparse(location).path.rstrip("/").rsplit("/", 1)[-1]
    if tail.isdigit():
        return int(tail)
    raise SchedulingError(f"open dental did not return {field}")
