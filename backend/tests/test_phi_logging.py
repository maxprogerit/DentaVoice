"""PHI never reaches logs.

Sentinel PHI strings are pushed through every flow that touches patient data (simulator booking,
Vapi tool calls, transcripts with emergencies, end-of-call reports, validation errors, failed
logins, a database error) with the root logger at DEBUG, using the app's real handler. The test
then asserts none of the sentinels appear anywhere in the captured output.
"""

import io
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

from app.agent.definition import AgentDefinition
from app.core.config import get_settings
from app.core.logging import build_handler, scrub
from app.models import Clinic
from app.scheduling.memory import InMemoryProvider
from app.simulator.engine import Simulator
from app.simulator.llm import ScriptedLLM, text, tool_call
from app.vapi.variables import call_variables
from tests.conftest import MONDAY_10AM_NY

NAME = "Zelda Quixote-Phi"
PHONE = "+1 (215) 555-0199"
PHONE_DIGITS = "2155550199"
EMAIL = "zelda.phi@example.org"
SYMPTOM = "swollen-jaw-sentinel"
SENTINELS = [NAME, "Quixote", PHONE, PHONE_DIGITS, "555-0199", EMAIL, SYMPTOM]
AUTH = {"authorization": f"Bearer {get_settings().vapi_webhook_secret}"}


@pytest.fixture
def captured() -> Iterator[io.StringIO]:
    buf = io.StringIO()
    handler = build_handler(buf)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield buf
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)


def _assert_clean(buf: io.StringIO) -> None:
    out = buf.getvalue()
    assert out, "expected some log output (the test must exercise logging)"
    for s in SENTINELS:
        assert s not in out, f"PHI sentinel {s!r} leaked into logs"


async def test_phi_never_logged_across_flows(
    captured: io.StringIO,
    client: AsyncClient,
    definition: AgentDefinition,
    clinic: Clinic,
    calendar: InMemoryProvider,
) -> None:
    logging.getLogger("app.test").info(
        "start", extra={"route": "/sentinel-check"}
    )  # guarantees output

    # 1) Simulator booking with PHI in the conversation and tool args.
    def script(messages: list[dict[str, Any]]) -> Any:
        if isinstance(messages[-1]["content"], str) and len(messages) < 5:
            return tool_call(
                "book_appointment",
                {
                    "service_code": "exam_cleaning",
                    "start": "2027-01-05T09:00",
                    "patient_name": NAME,
                    "callback_phone": PHONE,
                    "reason_category": "toothache",
                },
                "tu_phi",
            )
        return text(f"Booked for {NAME}")

    sim = Simulator(definition, ScriptedLLM(script))
    started = await sim.start(clinic.id, now=MONDAY_10AM_NY)
    await sim.say(
        clinic.id,
        started.call_id,
        f"I'm {NAME}, {PHONE}, email {EMAIL}, {SYMPTOM}",
        now=MONDAY_10AM_NY,
    )
    await sim.end(clinic.id, started.call_id, now=MONDAY_10AM_NY)

    # 2) Vapi tool call with PHI arguments, including an invalid one.
    call = {
        "id": "vapi-phi-1",
        "type": "webCall",
        "assistantOverrides": {"variableValues": call_variables(definition, clinic)},
    }
    for args in (
        {"patient_name": NAME, "callback_phone": PHONE},
        {"patient_name": NAME, "callback_phone": f"{EMAIL} {SYMPTOM}"},
    ):
        await client.post(
            "/vapi/webhook",
            headers=AUTH,
            json={
                "message": {
                    "type": "tool-calls",
                    "call": call,
                    "toolCallList": [
                        {
                            "id": f"tc-{len(args['callback_phone'])}",
                            "type": "function",
                            "function": {"name": "cancel_appointment", "arguments": args},
                        }
                    ],
                }
            },
        )

    # 3) Final transcript that trips the emergency rule (logs a forced transfer).
    await client.post(
        "/vapi/webhook",
        headers=AUTH,
        json={
            "message": {
                "type": "transcript",
                "role": "user",
                "transcriptType": "final",
                "call": call,
                "transcript": f"{NAME} here, my jaw is swollen and the pain is awful, call {PHONE} {SYMPTOM}",
            }
        },
    )

    # 4) End-of-call report full of PHI.
    await client.post(
        "/vapi/webhook",
        headers=AUTH,
        json={
            "message": {
                "type": "end-of-call-report",
                "call": call,
                "endedReason": "customer-ended-call",
                "analysis": {},
                "customer": {"number": PHONE},
                "artifact": {
                    "messages": [
                        {
                            "role": "user",
                            "message": f"{NAME} {PHONE} {EMAIL} {SYMPTOM}",
                            "secondsFromStart": 1,
                        }
                    ]
                },
            }
        },
    )

    # 5) Failed login with an email, and a validation error carrying PHI.
    await client.post(
        "/api/auth/login",
        headers={"x-requested-with": "dentavoice"},
        json={"email": EMAIL, "password": NAME},
    )
    await client.post(
        "/api/auth/login",
        headers={"x-requested-with": "dentavoice"},
        json={"email": EMAIL * 40, "password": "x"},
    )

    # 6) A database error whose message would echo row values, logged with exc_info.
    try:
        raise RuntimeError(
            f'duplicate key\nDETAIL:  Key (email)=({EMAIL}) already exists.\n[parameters: ("{NAME}", "{PHONE}")]'
        )
    except RuntimeError:
        logging.getLogger("app.test").exception("db failure")

    _assert_clean(captured)


def test_scrub_patterns() -> None:
    assert scrub(f"call me at {PHONE} or {EMAIL}") == "call me at [REDACTED] or [REDACTED]"
    assert "Jane" not in scrub('INSERT ... [parameters: ("Jane", "x")] more')
    assert (
        scrub("call 3fa85f64-5717-4562-b3fc-2c963f66afa6 took 123 ms")
        == "call 3fa85f64-5717-4562-b3fc-2c963f66afa6 took 123 ms"
    )
