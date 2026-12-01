"""Loads the agent definition from the repo's agent/ folder (the single source of truth).

Pydantic models here play the role of DTOs with Bean Validation: a malformed YAML/JSON file fails
on load with a clear error instead of misbehaving mid-call.
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, PrivateAttr

from app.core.config import get_settings


class Models(BaseModel):
    production: str
    cheap: str
    eval_caller: str
    # OpenAI reasoning_effort. Must be "none": gpt-6-luna rejects function tools with any other
    # effort in /v1/chat/completions (verified 2026-12-01), and it is also the fastest for voice.
    effort: Literal["none"] = "none"
    max_tokens: int = 1024


class Limits(BaseModel):
    max_duration_seconds: int
    silence_timeout_seconds: int


class SafetyRule(BaseModel):
    id: str
    reason: Literal["emergency", "clinical_question"]
    all: list[str]
    _patterns: list[re.Pattern[str]] = PrivateAttr(default_factory=list)

    def model_post_init(self, context: Any, /) -> None:
        self._patterns = [re.compile(p) for p in self.all]  # invalid regex fails at load

    def matches(self, normalized_text: str) -> bool:
        return all(p.search(normalized_text) for p in self._patterns)


class Language(BaseModel):
    code: str
    name: str
    greeting: str
    lines: dict[str, str]
    safety_rules: list[SafetyRule] = Field(default_factory=list)


class ClinicTemplate(BaseModel):
    """Demo clinic templates in agent/clinics/*.yaml (seed + evals)."""

    slug: str
    name: str
    timezone: str
    default_language: str
    address: str
    public_phone: str
    transfer_number: str
    emergency_number: str
    hours: dict[str, list[list[str]]]
    services: list[dict[str, Any]]
    insurance_accepted: list[str]
    practitioners: list[dict[str, str]]
    agent_overrides: list[str] = Field(default_factory=list)


class AgentDefinition(BaseModel):
    version: int
    name: str
    models: Models
    voice: dict[str, dict[str, Any]]
    limits: Limits
    tools: list[str]
    languages: list[str]
    # Loaded from sibling files:
    system_prompt: str = ""
    clinic_context_template: str = ""
    tool_schemas: list[dict[str, Any]] = Field(default_factory=list)
    language_packs: dict[str, Language] = Field(default_factory=dict)
    clinic_templates: dict[str, ClinicTemplate] = Field(default_factory=dict)

    def language(self, code: str) -> Language:
        return self.language_packs.get(code) or self.language_packs["en"]


def load_definition(agent_dir: Path) -> AgentDefinition:
    raw = yaml.safe_load((agent_dir / "agent.yaml").read_text(encoding="utf-8"))
    definition = AgentDefinition.model_validate(raw)
    definition.system_prompt = (agent_dir / "prompts" / "system.md").read_text(encoding="utf-8")
    definition.clinic_context_template = (agent_dir / "prompts" / "clinic_context.md.j2").read_text(
        encoding="utf-8"
    )
    definition.tool_schemas = [
        json.loads((agent_dir / "tools" / f"{name}.json").read_text(encoding="utf-8"))
        for name in definition.tools
    ]
    for code in definition.languages:
        data = yaml.safe_load((agent_dir / "languages" / f"{code}.yaml").read_text("utf-8"))
        definition.language_packs[code] = Language.model_validate(data)
    for path in sorted((agent_dir / "clinics").glob("*.yaml")):
        template = ClinicTemplate.model_validate(yaml.safe_load(path.read_text("utf-8")))
        definition.clinic_templates[template.slug] = template
    return definition


@lru_cache
def get_definition() -> AgentDefinition:
    return load_definition(get_settings().agent_dir)
