"""Renders the system prompt and greeting for a clinic.

The same text is used by the simulator (rendered here in full) and by Vapi, where the assistant's
system message is agent/prompts/system.md verbatim and `{{ clinic_context }}` is filled in per call
through assistantOverrides.variableValues (Vapi uses LiquidJS, which shares Jinja's {{ }} syntax).
"""

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from jinja2 import Environment, StrictUndefined

from app.agent.definition import AgentDefinition
from app.models import Clinic
from app.scheduling.hours import WEEKDAYS, is_open_at

_env = Environment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=True)  # noqa: S701 - plain text, not HTML

_DAY_NAMES = {
    "mon": "Monday",
    "tue": "Tuesday",
    "wed": "Wednesday",
    "thu": "Thursday",
    "fri": "Friday",
    "sat": "Saturday",
    "sun": "Sunday",
}


@dataclass(frozen=True)
class RenderedPrompt:
    system: str
    clinic_context: str
    first_message: str


def hours_lines(clinic: Clinic) -> list[str]:
    lines = []
    for day in WEEKDAYS:
        spans = clinic.hours.get(day) or []
        text = ", ".join(f"{a} to {b}" for a, b in spans) if spans else "closed"
        lines.append(f"{_DAY_NAMES[day]}: {text}")
    return lines


def render_clinic_context(
    definition: AgentDefinition, clinic: Clinic, now_utc: datetime, language: str | None = None
) -> str:
    tz = ZoneInfo(clinic.timezone)
    now_local = now_utc.astimezone(tz)
    lang = definition.language(language or clinic.default_language)
    return _env.from_string(definition.clinic_context_template).render(
        clinic=clinic,
        language_name=lang.name,
        now_local=now_local.strftime("%A, %B %d, %Y, %H:%M"),
        is_open_now=is_open_at(clinic.hours, now_local),
        hours_lines=hours_lines(clinic),
        agent_overrides=[line[:300] for line in (clinic.agent_overrides or [])][:10],
    )


def first_message(definition: AgentDefinition, clinic: Clinic, language: str | None = None) -> str:
    lang = definition.language(language or clinic.default_language)
    return lang.greeting.format(clinic_name=clinic.name)


def render(
    definition: AgentDefinition, clinic: Clinic, now_utc: datetime, language: str | None = None
) -> RenderedPrompt:
    context = render_clinic_context(definition, clinic, now_utc, language)
    system = _env.from_string(definition.system_prompt).render(clinic_context=context)
    return RenderedPrompt(system, context, first_message(definition, clinic, language))
