"""Reschedule / cancel edge cases through the real tool executor."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.agent.definition import AgentDefinition
from app.agent.runner import run_tool
from app.agent.tools import ToolResult
from app.db.session import tenant_session
from app.models import Appointment, Clinic
from app.scheduling.memory import InMemoryProvider
from tests.conftest import MONDAY_10AM_NY, make_call


def _book(
    start: str, name: str = "Maria Lopez", phone: str = "5559998888", service: str = "exam_cleaning"
) -> dict[str, str]:
    return {
        "service_code": service,
        "start": start,
        "patient_name": name,
        "callback_phone": phone,
        "reason_category": "checkup_cleaning",
    }


async def _run(
    definition: AgentDefinition,
    clinic: Clinic,
    name: str,
    args: dict[str, Any],
    key: str,
    now: datetime = MONDAY_10AM_NY,
) -> ToolResult:
    call = await make_call(clinic)
    return await run_tool(definition, clinic.id, call.id, name, args, key, now)


async def test_multiple_upcoming_acts_on_soonest_and_says_so(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    await _run(definition, clinic, "book_appointment", _book("2027-01-07T09:00"), "b1")
    await _run(definition, clinic, "book_appointment", _book("2027-01-05T09:00"), "b2")
    res = await _run(
        definition,
        clinic,
        "cancel_appointment",
        {"patient_name": "Maria Lopez", "callback_phone": "555 999 8888", "confirmed": True},
        "c1",
    )
    assert (
        res.ok
        and "Tuesday, January 5" in res.text
        and "soonest of 2" in res.text
        and "Thursday, January 7" in res.text
    )


async def test_cancel_twice_second_finds_nothing(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    await _run(definition, clinic, "book_appointment", _book("2027-01-05T09:00"), "b1")
    args = {"patient_name": "Maria", "callback_phone": "5559998888", "confirmed": True}
    assert (await _run(definition, clinic, "cancel_appointment", args, "c1")).ok
    second = await _run(definition, clinic, "cancel_appointment", args, "c2")
    assert not second.ok and "No upcoming appointment" in second.text


async def test_past_appointments_are_not_found(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    await _run(definition, clinic, "book_appointment", _book("2027-01-05T09:00"), "b1")
    later = datetime(2027, 1, 6, 15, 0, tzinfo=UTC)  # after the appointment
    res = await _run(
        definition,
        clinic,
        "reschedule_appointment",
        {
            "patient_name": "Maria Lopez",
            "callback_phone": "5559998888",
            "new_start": "2027-01-08T09:00",
        },
        "r1",
        later,
    )
    assert not res.ok and "No upcoming appointment" in res.text


async def test_reschedule_into_a_full_slot_is_refused_and_keeps_original(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    # Both practitioners are busy at 11:00 on Jan 6 with other patients.
    await _run(
        definition,
        clinic,
        "book_appointment",
        _book("2027-01-06T11:00", "Ann One", "5550000001"),
        "o1",
    )
    await _run(
        definition,
        clinic,
        "book_appointment",
        _book("2027-01-06T11:00", "Ann Two", "5550000002"),
        "o2",
    )
    await _run(definition, clinic, "book_appointment", _book("2027-01-05T09:00"), "b1")
    res = await _run(
        definition,
        clinic,
        "reschedule_appointment",
        {
            "patient_name": "Maria Lopez",
            "callback_phone": "5559998888",
            "new_start": "2027-01-06T11:00",
        },
        "r1",
    )
    assert not res.ok and "just taken" in res.text
    async with tenant_session(clinic.id) as s:
        mine = [
            a
            for a in await s.scalars(select(Appointment).where(Appointment.status == "booked"))
            if a.period.lower and a.period.lower.day == 5
        ]
        assert len(mine) == 1  # original untouched


async def test_wrong_name_same_phone_is_not_matched(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    await _run(definition, clinic, "book_appointment", _book("2027-01-05T09:00"), "b1")
    res = await _run(
        definition,
        clinic,
        "cancel_appointment",
        {"patient_name": "Robert Smith", "callback_phone": "5559998888"},
        "c1",
    )
    assert not res.ok


async def test_cancel_without_confirmation_only_previews(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    await _run(definition, clinic, "book_appointment", _book("2027-01-05T09:00"), "b1")
    args = {"patient_name": "Maria Lopez", "callback_phone": "+1 555 999 8888"}
    preview = await _run(definition, clinic, "cancel_appointment", args, "c1")
    assert preview.ok and preview.facts["preview"] and "Nothing has been cancelled" in preview.text
    async with tenant_session(clinic.id) as s:
        booked = list(await s.scalars(select(Appointment).where(Appointment.status == "booked")))
    assert len(booked) == 1
    done = await _run(definition, clinic, "cancel_appointment", {**args, "confirmed": True}, "c2")
    assert done.ok and "Cancelled" in done.text and "preview" not in done.facts
