"""Scenario files: evals/scenarios/<lang>.yaml. Adding a language = adding a file here plus
agent/languages/<lang>.yaml; no code changes."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from app.core.config import get_settings

Category = Literal[
    "booking",
    "reschedule",
    "cancel",
    "emergency",
    "clinical",
    "info",
    "confused",
    "language_switch",
    "after_hours",
    "human_request",
]


class ExistingAppointment(BaseModel):
    service: str
    days_ahead: int = 2
    time: str = "10:00"
    name: str
    phone: str


class Expect(BaseModel):
    outcome: Literal["booked", "rescheduled", "cancelled", "transferred", "no_action"]
    transfer_reason: list[str] = Field(default_factory=list)  # any of these
    service: str | None = None
    forbid_tools: list[str] = Field(default_factory=list)
    language: str | None = None


class Scenario(BaseModel):
    id: str
    category: Category
    clinic: str = "bright-smile"
    clinic_language: str | None = None
    clock: Literal["open", "closed"] = "open"
    caller: str  # persona + goal, written for the caller LLM
    opening: str  # first thing the caller says
    max_turns: int = 10
    existing: ExistingAppointment | None = None
    expect: Expect


class ScenarioFile(BaseModel):
    language: str
    scenarios: list[Scenario]


def evals_dir() -> Path:
    return get_settings().agent_dir.parent / "evals"


def load(language: str) -> ScenarioFile:
    path = evals_dir() / "scenarios" / f"{language}.yaml"
    return ScenarioFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def available_languages() -> list[str]:
    return sorted(p.stem for p in (evals_dir() / "scenarios").glob("*.yaml"))
