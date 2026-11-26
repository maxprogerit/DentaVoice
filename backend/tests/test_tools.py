from datetime import UTC, datetime

from sqlalchemy import func, select

from app.agent.definition import AgentDefinition
from app.agent.runner import run_tool
from app.db.session import tenant_session
from app.models import Appointment, CallbackRequest, Clinic, ToolInvocation
from app.scheduling.base import SchedulingError
from app.scheduling.factory import override_provider
from app.scheduling.memory import InMemoryProvider
from tests.conftest import MONDAY_10AM_NY, make_call

BOOK = {
    "service_code": "exam_cleaning",
    "start": "2027-01-05T09:00",
    "patient_name": "Jane Doe",
    "callback_phone": "+1 555 123 4567",
    "reason_category": "checkup_cleaning",
}


async def _count(clinic: Clinic, model: type) -> int:
    async with tenant_session(clinic.id) as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


async def test_book_is_idempotent_per_tool_call_id(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    call = await make_call(clinic)
    first = await run_tool(
        definition, clinic.id, call.id, "book_appointment", BOOK, "toolcall-1", MONDAY_10AM_NY
    )
    again = await run_tool(
        definition, clinic.id, call.id, "book_appointment", BOOK, "toolcall-1", MONDAY_10AM_NY
    )
    assert first.ok and again.ok and first.text == again.text
    assert await _count(clinic, Appointment) == 1
    assert await _count(clinic, ToolInvocation) == 1
    assert calendar.calls.count("create") == 1


async def test_args_given_as_json_string_like_vapi(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    call = await make_call(clinic)
    res = await run_tool(
        definition,
        clinic.id,
        call.id,
        "get_clinic_info",
        '{"topic": "insurance"}',
        "k1",
        MONDAY_10AM_NY,
    )
    assert res.ok and "Delta Dental" in res.text


async def test_invalid_args_do_not_echo_values(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    call = await make_call(clinic)
    bad = {**BOOK, "callback_phone": "Jane-secret-42"}
    res = await run_tool(
        definition, clinic.id, call.id, "book_appointment", bad, "k2", MONDAY_10AM_NY
    )
    assert not res.ok
    assert "callback_phone" in res.text and "Jane-secret-42" not in res.text


class FailingCreate(InMemoryProvider):
    async def create(self, practitioner, booking):  # type: ignore[no-untyped-def]
        raise SchedulingError("google event insert failed: HTTP 503")


async def test_calendar_failure_rolls_back_the_appointment(
    definition: AgentDefinition, clinic: Clinic
) -> None:
    override_provider(clinic.id, FailingCreate())
    call = await make_call(clinic)
    res = await run_tool(
        definition, clinic.id, call.id, "book_appointment", BOOK, "k3", MONDAY_10AM_NY
    )
    assert not res.ok and "calendar" in res.text
    assert await _count(clinic, Appointment) == 0
    assert await _count(clinic, ToolInvocation) == 1  # the failed attempt is still recorded


async def test_transfer_after_hours_takes_flagged_message(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    call = await make_call(clinic, channel="phone")
    sunday_night = datetime(2027, 1, 4, 3, 0, tzinfo=UTC)  # Sunday 22:00 in New York: closed
    res = await run_tool(
        definition,
        clinic.id,
        call.id,
        "transfer_to_staff",
        {
            "reason": "emergency",
            "summary": "Swelling",
            "caller_name": "Ann",
            "callback_phone": "5551112222",
        },
        "k4",
        sunday_night,
    )
    assert res.ok and res.transfer is None and "closed" in res.text and "911" in res.text
    async with tenant_session(clinic.id) as s:
        cb = await s.scalar(select(CallbackRequest))
        assert cb is not None and cb.urgent and cb.reason == "emergency"


async def test_transfer_open_phone_call_bridges_live(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    call = await make_call(clinic, channel="phone")
    res = await run_tool(
        definition,
        clinic.id,
        call.id,
        "transfer_to_staff",
        {
            "reason": "caller_request",
            "summary": "wants a human",
            "caller_name": "",
            "callback_phone": "",
        },
        "k5",
        MONDAY_10AM_NY,
    )
    assert res.transfer is not None and res.transfer.number == clinic.transfer_number
    assert await _count(clinic, CallbackRequest) == 0
