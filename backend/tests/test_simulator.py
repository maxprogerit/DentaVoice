import json
from typing import Any

from app.agent.definition import AgentDefinition
from app.core.crypto import cipher_for
from app.db.session import tenant_session
from app.models import Call, Clinic
from app.scheduling.memory import InMemoryProvider
from app.simulator.engine import Simulator
from app.simulator.llm import LLMResponse, ScriptedLLM, text, tool_call
from tests.conftest import MONDAY_10AM_NY


def _last_tool_result(messages: list[dict[str, Any]]) -> str:
    content = messages[-1]["content"]
    return content[0]["content"] if isinstance(content, list) else ""


def booking_script(messages: list[dict[str, Any]]) -> LLMResponse:
    """A scripted 'model' that runs the happy path: availability -> read back -> book."""
    last_user = messages[-1]
    if isinstance(last_user["content"], str):
        said = last_user["content"].lower()
        if "cleaning" in said:
            return tool_call(
                "check_availability",
                {
                    "service_code": "exam_cleaning",
                    "preferred_date": "2027-01-05",
                    "time_of_day": "morning",
                },
                "tu_1",
            )
        if "yes" in said:
            return tool_call(
                "book_appointment",
                {
                    "service_code": "exam_cleaning",
                    "start": "2027-01-05T08:00",
                    "patient_name": "Jane Doe",
                    "callback_phone": "5551234567",
                    "reason_category": "checkup_cleaning",
                },
                "tu_2",
            )
        return text("Could you tell me your name and number?")
    result = _last_tool_result(messages)
    if result.startswith("Available"):
        return text("I have Tuesday at 8 AM. Shall I book Jane Doe for a cleaning then?")
    return text("You're all set. " + result)


async def test_happy_path_booking_produces_booked_call(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    llm = ScriptedLLM(booking_script)
    sim = Simulator(definition, llm)
    started = await sim.start(clinic.id, now=MONDAY_10AM_NY)
    assert (
        clinic.name in started.greeting
        and "AI assistant" in started.greeting
        and "recorded" in started.greeting
    )

    t1 = await sim.say(
        clinic.id, started.call_id, "Hi, I need a cleaning tomorrow morning", now=MONDAY_10AM_NY
    )
    assert [c["name"] for c in t1.tool_calls] == ["check_availability"]
    t2 = await sim.say(
        clinic.id, started.call_id, "Yes please, Jane Doe, 555 123 4567", now=MONDAY_10AM_NY
    )
    assert t2.tool_calls[0] == {
        "name": "book_appointment",
        "ok": True,
        "input_keys": sorted(
            ["service_code", "start", "patient_name", "callback_phone", "reason_category"]
        ),
    }
    await sim.end(clinic.id, started.call_id, now=MONDAY_10AM_NY)

    # Same system prompt and tools as the voice agent.
    req = llm.requests[0]
    assert req["model"] == definition.models.production
    assert [t["name"] for t in req["tools"]] == definition.tools
    assert clinic.name in req["system"] and "{{" not in req["system"]

    async with tenant_session(clinic.id) as s:
        call = await s.get(Call, started.call_id)
        assert call is not None and call.outcome == "booked" and call.status == "ended"
        cipher = cipher_for(clinic.id, clinic.wrapped_dek)
        summary = cipher.decrypt("calls.summary", call.summary_enc) or ""
        assert summary.startswith("Booked Checkup and cleaning on Tue Jan 5, 8:00 AM with Dr. ")
        transcript = json.loads(cipher.decrypt("calls.transcript", call.transcript_enc) or "[]")
        assert [e["role"] for e in transcript][:2] == ["assistant", "user"]
        assert call.latency_p50_ms is not None and call.cost_usd is not None


async def test_emergency_is_forced_to_transfer_without_the_model(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    llm = ScriptedLLM(
        lambda _m: text("I can book you a cleaning!")
    )  # a model that would get it wrong
    sim = Simulator(definition, llm)
    started = await sim.start(clinic.id, now=MONDAY_10AM_NY)
    turn = await sim.say(
        clinic.id,
        started.call_id,
        "My face is really swollen and it hurts so much",
        now=MONDAY_10AM_NY,
    )
    assert turn.forced_by_rule == "swelling_pain" and turn.transferred and turn.ended
    assert llm.requests == []
    async with tenant_session(clinic.id) as s:
        call = await s.get(Call, started.call_id)
        assert (
            call is not None
            and call.outcome == "transferred"
            and call.forced_transfer
            and call.transfer_reason == "emergency"
        )


async def test_refusal_hands_off_to_staff(
    definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    sim = Simulator(definition, ScriptedLLM(lambda _m: LLMResponse([], "refusal")))
    started = await sim.start(clinic.id, now=MONDAY_10AM_NY)
    turn = await sim.say(clinic.id, started.call_id, "hello there", now=MONDAY_10AM_NY)
    assert turn.transferred and turn.ended
