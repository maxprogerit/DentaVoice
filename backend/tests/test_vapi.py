from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.agent.definition import AgentDefinition
from app.core.config import get_settings
from app.db.session import tenant_session
from app.models import Appointment, Call, Clinic
from app.scheduling.memory import InMemoryProvider
from app.vapi import webhook
from app.vapi.assistant import build_assistant
from app.vapi.variables import call_variables

AUTH = {"authorization": f"Bearer {get_settings().vapi_webhook_secret}"}


def _web_call(clinic: Clinic, definition: AgentDefinition, vapi_id: str) -> dict[str, Any]:
    return {
        "id": vapi_id,
        "type": "webCall",
        "monitor": {"controlUrl": "https://control.example/call"},
        "assistantOverrides": {"variableValues": call_variables(definition, clinic)},
    }


def test_assistant_payload_uses_the_agent_definition(definition: AgentDefinition) -> None:
    a = build_assistant(
        definition, env="dev", api_base_url="https://api.example", credential_id="cred_1"
    )
    assert a["model"]["provider"] == "anthropic" and a["model"]["model"] == "claude-haiku-5-5"
    assert a["model"]["messages"][0]["content"] == definition.system_prompt
    assert "{{ clinic_context }}" in a["model"]["messages"][0]["content"]
    assert [t["function"]["name"] for t in a["model"]["tools"]] == definition.tools
    assert all(
        t["server"]
        == {
            "url": "https://api.example/vapi/webhook",
            "timeoutSeconds": 10,
            "credentialId": "cred_1",
        }
        for t in a["model"]["tools"]
    )
    assert a["maxDurationSeconds"] == 300
    assert a["hooks"][0]["on"] == "customer.speech.timeout"
    assert a["transcriber"]["language"] == "multi"


async def test_rejects_unauthenticated(client: AsyncClient) -> None:
    r = await client.post("/vapi/webhook", json={"message": {"type": "status-update"}})
    assert r.status_code == 401
    r = await client.post(
        "/vapi/webhook", json={"message": {}}, headers={"authorization": "Bearer wrong"}
    )
    assert r.status_code == 401


async def test_tool_call_books_and_returns_flat_results(
    client: AsyncClient, definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    call = _web_call(clinic, definition, "vapi-call-1")
    body = {
        "message": {
            "type": "tool-calls",
            "call": call,
            "toolCallList": [
                {
                    "id": "tc1",
                    "type": "function",
                    "function": {
                        "name": "check_availability",
                        "arguments": {
                            "service_code": "consult",
                            "preferred_date": "2031-03-04",
                            "time_of_day": "morning",
                        },
                    },
                },
            ],
        }
    }
    r = await client.post("/vapi/webhook", json=body, headers=AUTH)
    assert r.status_code == 200
    result = r.json()["results"][0]
    assert result["toolCallId"] == "tc1" and result["name"] == "check_availability"
    assert result["result"].startswith("Available") and "\n" not in result["result"]
    start = result["result"].split("start=")[1].split(")")[0]

    book = {
        "message": {
            "type": "tool-calls",
            "call": call,
            "toolCallList": [
                {
                    "id": "tc2",
                    "type": "function",
                    "function": {
                        "name": "book_appointment",
                        "arguments": {
                            "service_code": "consult",
                            "start": start,
                            "patient_name": "Pat Kim",
                            "callback_phone": "5550102030",
                            "reason_category": "other",
                        },
                    },
                },
            ],
        }
    }
    for _ in range(2):  # Vapi retry: idempotent
        r = await client.post("/vapi/webhook", json=book, headers=AUTH)
        assert "result" in r.json()["results"][0]
    async with tenant_session(clinic.id) as s:
        appts = list(await s.scalars(select(Appointment)))
        db_call = await s.scalar(select(Call).where(Call.vapi_call_id == "vapi-call-1"))
        assert len(appts) == 1 and db_call is not None and db_call.channel == "web"


async def test_forged_clinic_token_is_ignored(
    client: AsyncClient, definition: AgentDefinition, clinic: Clinic
) -> None:
    call = _web_call(clinic, definition, "vapi-call-forged")
    call["assistantOverrides"]["variableValues"]["dv_token"] = "not-a-valid-token"
    body = {
        "message": {
            "type": "tool-calls",
            "call": call,
            "toolCallList": [
                {
                    "id": "x",
                    "type": "function",
                    "function": {"name": "get_clinic_info", "arguments": {"topic": "hours"}},
                }
            ],
        }
    }
    r = await client.post("/vapi/webhook", json=body, headers=AUTH)
    assert "error" in r.json()["results"][0]


async def test_emergency_transcript_forces_control_command(
    client: AsyncClient,
    definition: AgentDefinition,
    clinic: Clinic,
    calendar: InMemoryProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[dict[str, Any]] = []

    async def fake_control(clinic_id: Any, call_id: Any, command: dict[str, Any]) -> None:
        sent.append(command)

    monkeypatch.setattr(webhook, "_control", fake_control)
    call = _web_call(clinic, definition, "vapi-call-2")
    msg = {
        "type": 'transcript[transcriptType="final"]',
        "role": "user",
        "transcriptType": "final",
        "transcript": "my jaw is swollen and the pain is terrible",
        "call": call,
    }
    for _ in range(2):  # second hit in the same call must not trigger again
        r = await client.post("/vapi/webhook", json={"message": msg}, headers=AUTH)
        assert r.status_code == 200
    assert len(sent) == 1
    # Web call: no phone bridge, so the agent says the emergency line and hangs up.
    assert sent[0]["type"] == "say" and sent[0]["endCallAfterSpoken"] is True
    async with tenant_session(clinic.id) as s:
        db_call = await s.scalar(select(Call).where(Call.vapi_call_id == "vapi-call-2"))
        assert db_call is not None and db_call.forced_transfer and db_call.needs_callback


async def test_end_of_call_report_stores_outcome_latency_cost(
    client: AsyncClient, definition: AgentDefinition, clinic: Clinic, calendar: InMemoryProvider
) -> None:
    call = _web_call(clinic, definition, "vapi-call-3")
    report = {
        "message": {
            "type": "end-of-call-report",
            "call": call,
            "endedReason": "customer-ended-call",
            "startedAt": "2031-03-03T15:00:00Z",
            "endedAt": "2031-03-03T15:02:30Z",
            "cost": 0.0931,
            "costs": [{"type": "transcriber", "cost": 0.01}, {"type": "model", "cost": 0.002}],
            "analysis": {},
            "artifact": {
                "messages": [
                    {"role": "bot", "message": "Thank you for calling", "secondsFromStart": 0},
                    {"role": "user", "message": "What are your hours?", "secondsFromStart": 3.2},
                    {"role": "bot", "message": "We open at eight.", "secondsFromStart": 4.4},
                ],
                "performanceMetrics": {
                    "turnLatencies": [
                        {"turnLatency": 900},
                        {"turnLatency": 1100},
                        {"turnLatency": 0, "unmeasured": ["voice"]},
                    ],
                    "modelLatencyAverage": 410,
                    "turnLatencyAverage": 1000,
                },
            },
        }
    }
    r = await client.post("/vapi/webhook", json=report, headers=AUTH)
    assert r.status_code == 200
    async with tenant_session(clinic.id) as s:
        c = await s.scalar(select(Call).where(Call.vapi_call_id == "vapi-call-3"))
        assert c is not None and c.status == "ended" and c.outcome == "no_action"
        assert c.duration_seconds == 150 and float(c.cost_usd or 0) == pytest.approx(0.0931)
        assert c.latency_p50_ms == 1000 and c.latency_breakdown["modelLatencyAverage"] == 410  # type: ignore[index]
