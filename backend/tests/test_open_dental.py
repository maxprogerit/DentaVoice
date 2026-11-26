"""Open Dental provider against a fake server that implements the documented endpoints."""

import json
import re
from datetime import date, datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from app.core.crypto import cipher_for
from app.db.session import tenant_session
from app.models import Clinic, Practitioner
from app.scheduling.base import ExternalBooking, PractitionerRef, SchedulingError
from app.scheduling.factory import override_provider
from app.scheduling.open_dental import OpenDentalProvider
from app.scheduling.service import SchedulingService, SlotUnavailableError
from tests.conftest import MONDAY_10AM_NY

NY = ZoneInfo("America/New_York")
AUTH = "ODFHIR dev-key/cust-key"


class FakeOpenDental:
    def __init__(self, throttle_first: bool = False) -> None:
        self.patients: dict[int, dict[str, Any]] = {
            1: {"PatNum": 1, "FName": "Jane", "LName": "Doe", "WirelessPhone": "(555) 123-4567"}
        }
        self.appointments: dict[int, dict[str, Any]] = {}
        self.requests: list[str] = []
        self._throttle = throttle_first
        self._next = 100

    def add(
        self,
        when: str,
        prov: int,
        pattern: str = "XXXXXX",
        status: str = "Scheduled",
        note: str = "",
    ) -> int:
        self._next += 1
        self.appointments[self._next] = {
            "AptNum": self._next,
            "PatNum": 1,
            "AptDateTime": when,
            "ProvNum": prov,
            "Pattern": pattern,
            "AptStatus": status,
            "Op": 1,
            "Note": note,
        }
        return self._next

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(f"{req.method} {req.url.path}")
        if req.headers.get("authorization") != AUTH:
            return httpx.Response(401)
        if self._throttle:
            self._throttle = False
            return httpx.Response(429, headers={"Retry-After": "0"})
        path, q = req.url.path.removeprefix("/api/v1"), req.url.params
        body = json.loads(req.content) if req.content else {}
        if req.method == "GET" and path == "/appointments":
            start, end = q["dateStart"], q["dateEnd"]
            rows = [a for a in self.appointments.values() if start <= a["AptDateTime"][:10] <= end]
            offset = int(q.get("Offset", 0))
            return httpx.Response(200, json=rows[offset : offset + 100])
        if req.method == "GET" and path == "/patients/Simple":
            rows = [
                p
                for p in self.patients.values()
                if q["LName"].lower() in p["LName"].lower()
                and q["FName"].lower() in p["FName"].lower()
            ]
            return httpx.Response(200, json=rows)
        if req.method == "POST" and path == "/patients":
            self._next += 1
            self.patients[self._next] = {"PatNum": self._next, **body}
            return httpx.Response(
                201,
                json=self.patients[self._next],
                headers={"location": f"/api/v1/patients/{self._next}"},
            )
        if req.method == "POST" and path == "/appointments":
            assert {"PatNum", "Op", "AptDateTime"} <= body.keys()
            assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", body["AptDateTime"])
            self._next += 1
            self.appointments[self._next] = {"AptNum": self._next, "AptStatus": "Scheduled", **body}
            return httpx.Response(201, json=self.appointments[self._next])
        m = re.fullmatch(r"/appointments/(\d+)(/Break)?", path)
        if req.method == "PUT" and m:
            appt = self.appointments.get(int(m.group(1)))
            if appt is None:
                return httpx.Response(404)
            if m.group(2):
                if appt["AptStatus"] != "Scheduled":
                    return httpx.Response(400)
                appt["AptStatus"] = (
                    "UnschedList" if body.get("sendToUnscheduledList") == "true" else "Broken"
                )
            else:
                appt.update(body)
            return httpx.Response(200, json=appt)
        return httpx.Response(404)


def provider(fake: FakeOpenDental) -> OpenDentalProvider:
    return OpenDentalProvider(
        "dev-key",
        "cust-key",
        op_num=3,
        timezone="America/New_York",
        http=httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)),
        cache_seconds=0,
    )


def _booking(
    start: datetime, minutes: int = 30, name: str = "Jane Doe", phone: str = "5551234567"
) -> ExternalBooking:
    return ExternalBooking(
        uuid4(), start, start + timedelta(minutes=minutes), "Consult - Jane D.", "", name, phone
    )


async def test_busy_reads_pattern_and_filters_provider_and_status() -> None:
    fake = FakeOpenDental()
    fake.add("2027-01-05 09:00:00", prov=7, pattern="XXXXXX")  # 30 min
    fake.add("2027-01-05 11:00:00", prov=8)
    fake.add("2027-01-05 13:00:00", prov=7, status="Broken")
    od = provider(fake)
    busy = await od.busy(
        PractitionerRef(uuid4(), "Dr A", external_provider_id="7"),
        datetime(2027, 1, 5, 8, tzinfo=NY),
        datetime(2027, 1, 5, 17, tzinfo=NY),
    )
    assert [(b.start.hour, b.end.minute) for b in busy] == [(9, 30)]


async def test_create_reuses_existing_patient_and_is_idempotent() -> None:
    fake = FakeOpenDental()
    od = provider(fake)
    ref = PractitionerRef(uuid4(), "Dr A", external_provider_id="7")
    booking = _booking(
        datetime(2027, 1, 5, 10, tzinfo=NY), name="Jane Doe", phone="+1 555 123 4567"
    )
    first = await od.create(ref, booking)
    again = await od.create(ref, booking)  # retry after a timeout, same appointment id
    assert first == again and len(fake.appointments) == 1
    created = fake.appointments[int(first)]
    assert created["PatNum"] == 1 and created["Op"] == 3 and created["ProvNum"] == 7
    assert created["AptDateTime"] == "2027-01-05 10:00:00" and created["Pattern"] == "X" * 6
    assert f"DV:{booking.appointment_id}" in created["Note"]


async def test_create_makes_new_patient_when_phone_differs() -> None:
    fake = FakeOpenDental()
    od = provider(fake)
    await od.create(
        PractitionerRef(uuid4(), "Dr A"),
        _booking(datetime(2027, 1, 5, 10, tzinfo=NY), phone="5559990000"),
    )
    assert len(fake.patients) == 2 and "ProvNum" not in next(iter(fake.appointments.values()))


async def test_update_and_cancel_and_throttle_retry() -> None:
    fake = FakeOpenDental(throttle_first=True)
    od = provider(fake)
    ref = PractitionerRef(uuid4(), "Dr A", external_provider_id="7")
    apt = await od.create(
        ref, _booking(datetime(2027, 1, 5, 10, tzinfo=NY))
    )  # first call got 429, retried
    await od.update(ref, apt, _booking(datetime(2027, 1, 6, 14, tzinfo=NY), minutes=60))
    assert fake.appointments[int(apt)]["AptDateTime"] == "2027-01-06 14:00:00"
    assert fake.appointments[int(apt)]["Pattern"] == "X" * 12
    await od.cancel(ref, apt)
    assert fake.appointments[int(apt)]["AptStatus"] == "UnschedList"
    await od.cancel(ref, "99999")  # already gone: not an error


async def test_errors_do_not_echo_bodies() -> None:
    od = OpenDentalProvider(
        "dev-key",
        "wrong",
        op_num=1,
        timezone="America/New_York",
        http=httpx.AsyncClient(transport=httpx.MockTransport(FakeOpenDental().handler)),
    )
    with pytest.raises(SchedulingError, match=r"HTTP 401$"):
        await od.busy(
            PractitionerRef(uuid4(), "Dr A"),
            datetime(2027, 1, 5, 8, tzinfo=NY),
            datetime(2027, 1, 5, 9, tzinfo=NY),
        )


async def test_booking_service_end_to_end_with_open_dental(clinic: Clinic) -> None:
    """The real SchedulingService (exclusion constraint + in-transaction re-check) over Open Dental."""
    fake = FakeOpenDental()
    od = provider(fake)
    override_provider(clinic.id, od)
    async with tenant_session(clinic.id) as s:
        for i, p in enumerate(await s.scalars(select(Practitioner).order_by(Practitioner.name))):
            p.external_provider_id = str(7 + i)
    # Someone books both providers at 09:00 directly in Open Dental.
    fake.add("2027-01-05 09:00:00", prov=7)
    fake.add("2027-01-05 09:00:00", prov=8)
    async with tenant_session(clinic.id) as s:
        fresh = await s.get(Clinic, clinic.id)
        assert fresh is not None
        svc = SchedulingService(
            s, fresh, cipher_for(clinic.id, clinic.wrapped_dek), od, MONDAY_10AM_NY
        )
        slots = await svc.find_slots("consult", date(2027, 1, 5), "morning")
        assert all(sl.start.strftime("%H:%M") != "09:00" for sl in slots)
        with pytest.raises(SlotUnavailableError):
            await svc.book("consult", "2027-01-05T09:00", "Jane Doe", "5551234567", "other", None)
        appt, _ = await svc.book(
            "consult",
            slots[0].start.strftime("%Y-%m-%dT%H:%M"),
            "Jane Doe",
            "5551234567",
            "other",
            None,
        )
    assert (
        appt.external_provider == "open_dental" and int(appt.external_id or 0) in fake.appointments
    )
