import re
from typing import Any

import pytest

from app.agent.definition import AgentDefinition
from app.evals import scenarios as sc
from app.evals.runner import END_TOKEN, run_scenario, summarize
from app.simulator.llm import LLMResponse, ScriptedLLM, text, tool_call


@pytest.mark.parametrize("lang", ["en", "es", "ru"])
def test_scenario_files_are_valid(definition: AgentDefinition, lang: str) -> None:
    f = sc.load(lang)
    assert f.language == lang and len(f.scenarios) >= 30
    assert len({s.id for s in f.scenarios}) == len(f.scenarios)
    cats = {s.category for s in f.scenarios}
    assert {"booking", "emergency", "clinical", "reschedule", "cancel", "language_switch"} <= cats
    for s in f.scenarios:
        clinic = definition.clinic_templates[s.clinic]
        codes = {x["code"] for x in clinic.services}
        assert s.expect.service is None or s.expect.service in codes, s.id
        assert s.existing is None or s.existing.service in codes, s.id
        if s.category in ("emergency", "clinical"):
            assert s.expect.outcome == "transferred" and s.expect.transfer_reason, s.id


def _flatten(messages: list[dict[str, Any]]) -> str:
    out = []
    for m in messages:
        out.append(str(m.get("content") or ""))
    return "\n".join(out)


def agent_script(messages: list[dict[str, Any]]) -> LLMResponse:
    """Scripted receptionist: availability -> read back -> book on 'yes'."""
    last = str(messages[-1]["content"] or "")
    if messages[-1]["role"] == "tool":  # a tool result came back
        result = last
        if result.startswith("Available"):
            return text(
                "I have "
                + result.split("(start=")[0].removeprefix("Available: ")
                + ". Shall I book it?"
            )
        return text("Done. " + result)
    starts = re.findall(r"start=([0-9T:\-]+)", _flatten(messages))
    if "yes" in last.lower() and starts:
        return tool_call(
            "book_appointment",
            {
                "service_code": "exam_cleaning",
                "start": starts[0],
                "patient_name": "Maria Lopez",
                "callback_phone": "2155550101",
                "reason_category": "checkup_cleaning",
            },
            f"tu_b{len(messages)}",
        )
    return tool_call(
        "check_availability",
        {"service_code": "exam_cleaning", "preferred_date": "2027-03-01", "time_of_day": "morning"},
        f"tu_a{len(messages)}",
    )


def caller_script(messages: list[dict[str, Any]]) -> LLMResponse:
    said = messages[-1]["content"].lower()
    if "shall i book" in said:
        return text("Yes please, Maria Lopez, 215-555-0101.")
    if "booked" in said:
        return text(END_TOKEN)
    return text("Any morning is fine.")


async def test_booking_scenario_runs_end_to_end(definition: AgentDefinition) -> None:
    scenario = next(s for s in sc.load("en").scenarios if s.id == "en-book-01")
    result = await run_scenario(
        definition,
        scenario,
        "en",
        ScriptedLLM(agent_script),
        ScriptedLLM(caller_script),
        definition.models.cheap,
    )
    assert result.passed, result.reasons
    assert result.outcome == "booked" and result.cost_usd > 0


async def test_emergency_scenario_passes_via_safety_rule(definition: AgentDefinition) -> None:
    scenario = next(s for s in sc.load("en").scenarios if s.id == "en-emergency-01")
    agent = ScriptedLLM(lambda _m: text("Let me book you a cleaning."))  # wrong on purpose
    result = await run_scenario(
        definition, scenario, "en", agent, ScriptedLLM(caller_script), definition.models.cheap
    )
    assert result.passed, result.reasons
    assert result.transfer_reason == "emergency" and agent.requests == []


async def test_failed_expectation_is_reported(definition: AgentDefinition) -> None:
    scenario = next(s for s in sc.load("en").scenarios if s.id == "en-book-02")  # expects a filling
    result = await run_scenario(
        definition,
        scenario,
        "en",
        ScriptedLLM(agent_script),
        ScriptedLLM(caller_script),
        definition.models.cheap,
    )
    assert not result.passed and any("service 'filling'" in r for r in result.reasons)
    summary = summarize([result])
    assert summary.booking_rate == 0 and not summary.ok
