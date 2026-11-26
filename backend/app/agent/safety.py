"""Deterministic safety check that runs on every caller utterance, next to the LLM.

If a rule matches, the backend forces a transfer regardless of what the model would do.
Rules are config (agent/languages/<code>.yaml), so adding a language needs no code change.
"""

import unicodedata
from dataclasses import dataclass

from app.agent.definition import AgentDefinition


@dataclass(frozen=True)
class SafetyHit:
    rule_id: str
    reason: str  # emergency | clinical_question
    language: str


def normalize(text: str) -> str:
    """Lowercase; strip accents from Latin letters only (é->e, ñ->n) and keep Cyrillic intact,
    because stripping would turn й into и."""
    out: list[str] = []
    for ch in unicodedata.normalize("NFD", text.lower()):
        if unicodedata.combining(ch) and out and out[-1].isascii():
            continue
        out.append(ch)
    text = unicodedata.normalize("NFC", "".join(out)).replace(
        chr(0x2019), "'"
    )  # right single quote -> apostrophe
    return " ".join(text.split())


def check(definition: AgentDefinition, text: str) -> SafetyHit | None:
    """Emergencies win over clinical questions; all languages are checked because callers
    code-switch."""
    normalized = normalize(text)
    for wanted in ("emergency", "clinical_question"):
        for code, lang in definition.language_packs.items():
            for rule in lang.safety_rules:
                if rule.reason == wanted and rule.matches(normalized):
                    return SafetyHit(rule.id, rule.reason, code)
    return None
