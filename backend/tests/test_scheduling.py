import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import cipher_for
from app.db.session import tenant_session
from app.models import Clinic, Practitioner
from app.scheduling.memory import InMemoryProvider
from app.scheduling.service import InvalidRequestError, SchedulingService, SlotUnavailableError
from tests.conftest import MONDAY_10AM_NY

NY = ZoneInfo("America/New_York")


async def _service(
    session: AsyncSession,
    clinic: Clinic,
    provider: InMemoryProvider,
    now: datetime = MONDAY_10AM_NY,
) -> SchedulingService:
    fresh = await session.get(Clinic, clinic.id)
    assert fresh is not None
    return SchedulingService(
        session, fresh, cipher_for(clinic.id, clinic.wrapped_dek), provider, now
    )


async def test_slots_respect_hours_lead_time_and_time_of_day(
    clinic: Clinic, calendar: InMemoryProvider
) -> None:
    async with tenant_session(clinic.id) as s:
        svc = await _service(s, clinic, calendar)
        slots = await svc.find_slots("exam_cleaning", date(2027, 1, 4), "any")
        assert slots, "expected slots"
        first = slots[0].start
        assert first >= MONDAY_10AM_NY + timedelta(hours=1)  # lead time
        for slot in slots:
            assert slot.start.hour >= 8 and slot.end.hour <= 17
        afternoon = await svc.find_slots("exam_cleaning", date(2027, 1, 5), "afternoon")
        assert all(sl.start.hour >= 12 for sl in afternoon)
        assert afternoon[0].start.date() == date(2027, 1, 5)


async def test_unknown_service_lists_valid_codes(
    clinic: Clinic, calendar: InMemoryProvider
) -> None:
    async with tenant_session(clinic.id) as s:
        svc = await _service(s, clinic, calendar)
        with pytest.raises(InvalidRequestError, match="exam_cleaning"):
            await svc.find_slots("nope", date(2027, 1, 4), "any")


async def test_external_busy_time_is_respected(clinic: Clinic, calendar: InMemoryProvider) -> None:
    async with tenant_session(clinic.id) as s:
        svc = await _service(s, clinic, calendar)
        for p in await svc.practitioners():
            # Block all of Tuesday in the clinic's real calendar.
            calendar.add_busy(
                p.id,
                datetime(2027, 1, 5, 0, 0, tzinfo=NY),
                datetime(2027, 1, 6, 0, 0, tzinfo=NY),
                f"x-{p.id}",
            )
        slots = await svc.find_slots("consult", date(2027, 1, 5), "any")
        assert slots and all(sl.start.date() != date(2027, 1, 5) for sl in slots)


async def test_book_writes_db_and_calendar(clinic: Clinic, calendar: InMemoryProvider) -> None:
    async with tenant_session(clinic.id) as s:
        svc = await _service(s, clinic, calendar)
        appt, practitioner = await svc.book(
            "exam_cleaning",
            "2027-01-05T09:00",
            "Jane Doe",
            "+1 555 123 4567",
            "checkup_cleaning",
            None,
        )
        assert appt.external_id and appt.external_id in calendar.events[practitioner.id]
        assert appt.period.lower == datetime(2027, 1, 5, 9, 0, tzinfo=NY)


async def test_book_rejects_outside_hours_and_past(
    clinic: Clinic, calendar: InMemoryProvider
) -> None:
    async with tenant_session(clinic.id) as s:
        svc = await _service(s, clinic, calendar)
        with pytest.raises(InvalidRequestError, match="outside opening hours"):
            await svc.book(
                "exam_cleaning", "2027-01-05T16:30", "Jane Doe", "5551234567", "other", None
            )  # ends 17:30
        with pytest.raises(InvalidRequestError, match="too soon"):
            await svc.book(
                "exam_cleaning", "2027-01-04T10:30", "Jane Doe", "5551234567", "other", None
            )


async def test_in_transaction_recheck_catches_new_external_event(
    clinic: Clinic, calendar: InMemoryProvider
) -> None:
    async with tenant_session(clinic.id) as s:
        svc = await _service(s, clinic, calendar)
        slots = await svc.find_slots("consult", date(2027, 1, 6), "morning")
        start = slots[0].start
        # Between listing and booking, someone fills both practitioners' calendars at that time.
        for p in await svc.practitioners():
            calendar.add_busy(p.id, start, start + timedelta(minutes=30), f"late-{p.id}")
        with pytest.raises(SlotUnavailableError):
            await svc.book(
                "consult", start.strftime("%Y-%m-%dT%H:%M"), "Ann Lee", "5550001111", "other", None
            )


async def test_exclusion_constraint_prevents_concurrent_double_booking(
    clinic: Clinic, calendar: InMemoryProvider
) -> None:
    # Leave a single practitioner so both bookings compete for the same person and time.
    async with tenant_session(clinic.id) as s:
        practitioners = list(await s.scalars(select(Practitioner)))
        for p in practitioners[1:]:
            p.active = False

    async def attempt(name: str) -> str:
        try:
            async with tenant_session(clinic.id) as s:
                svc = await _service(s, clinic, calendar)
                await svc.book("consult", "2027-01-07T11:00", name, "5552223333", "other", None)
                await asyncio.sleep(0.2)  # hold the transaction open so the other one overlaps
            return "booked"
        except SlotUnavailableError:
            return "unavailable"

    results = sorted(await asyncio.gather(attempt("First Caller"), attempt("Second Caller")))
    assert results == ["booked", "unavailable"]


async def test_reschedule_and_cancel(clinic: Clinic, calendar: InMemoryProvider) -> None:
    async with tenant_session(clinic.id) as s:
        svc = await _service(s, clinic, calendar)
        appt, _ = await svc.book(
            "filling", "2027-01-05T13:00", "Maria Lopez", "+15559998888", "toothache", None
        )
    async with tenant_session(clinic.id) as s:
        svc = await _service(s, clinic, calendar)
        assert await svc.find_upcoming("Someone Else", "+15559998888") is None  # name must match
        found = await svc.find_upcoming("maria", "+1 555 999 8888")
        assert found is not None and found.id == appt.id
        moved, _ = await svc.reschedule(found, "2027-01-06T14:00")
        assert moved.period.lower == datetime(2027, 1, 6, 14, 0, tzinfo=NY)
        await svc.cancel(moved)
        assert moved.status == "cancelled"
        assert all(appt.external_id not in evs for evs in calendar.events.values())
