"""Per-call template variables for the shared Vapi assistant."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.agent import prompt
from app.agent.definition import AgentDefinition
from app.core.security import decode_token, issue_token
from app.models import Clinic

_NO_USER = UUID(int=0)


def call_token(clinic_id: UUID, language: str) -> str:
    """Signed clinic binding for web calls. Vapi echoes it back in call.assistantOverrides, so a
    browser cannot point a call at another clinic by editing variables."""
    return issue_token(
        _NO_USER,
        clinic_id,
        "caller",
        purpose="call",
        ttl=timedelta(minutes=30),
        extra={"lang": language},
    )


def clinic_from_token(token: str | None) -> tuple[UUID, str] | None:
    claims = decode_token(token or "", purpose="call")
    if not claims:
        return None
    return UUID(claims["cid"]), str(claims.get("lang") or "")


def call_variables(
    definition: AgentDefinition,
    clinic: Clinic,
    language: str | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    lang = language or clinic.default_language
    rendered = prompt.render(definition, clinic, now or datetime.now(UTC), lang)
    return {
        "first_message": rendered.first_message,
        "clinic_context": rendered.clinic_context,
        "dv_token": call_token(clinic.id, lang),
    }
