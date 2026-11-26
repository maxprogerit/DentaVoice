"""Test-agent page: the text simulator in the browser, and the Vapi web call config."""

from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agent.definition import get_definition
from app.api.deps import DB, Admin
from app.core.config import get_settings
from app.models import Clinic
from app.simulator.engine import Simulator
from app.simulator.llm import AnthropicLLM
from app.vapi.variables import call_variables

router = APIRouter(prefix="/api/agent", tags=["agent"])


@lru_cache
def _default_simulator() -> Simulator:
    return Simulator(get_definition(), AnthropicLLM())


def get_simulator() -> Simulator:
    """Overridable in tests (Spring analogue: @MockBean)."""
    return _default_simulator()


Sim = Annotated[Simulator, Depends(get_simulator)]


class StartIn(BaseModel):
    language: str | None = Field(default=None, max_length=8)


class SayIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@router.get("/info")
async def agent_info(admin: Admin) -> dict[str, Any]:
    d = get_definition()
    s = get_settings()
    return {
        "version": d.version,
        "model": d.models.production,
        "languages": d.languages,
        "tools": d.tools,
        "voice_configured": bool(s.vapi_public_key and s.vapi_assistant_id),
    }


@router.post("/sessions")
async def start_session(body: StartIn, admin: Admin, sim: Sim) -> dict[str, Any]:
    lang = body.language if body.language in get_definition().languages else None
    started = await sim.start(admin.clinic_id, lang)
    return {"call_id": str(started.call_id), "greeting": started.greeting}


@router.post("/sessions/{call_id}/messages")
async def say(call_id: UUID, body: SayIn, admin: Admin, sim: Sim) -> dict[str, Any]:
    # No DB session held here: the simulator opens short transactions around the model call.
    # Sessions are looked up under the admin's clinic (RLS), so another clinic's id is a 404.
    try:
        turn = await sim.say(admin.clinic_id, call_id, body.text)
    except KeyError as exc:
        raise HTTPException(404, "session not found") from exc
    return {
        "reply": turn.reply,
        "tool_calls": turn.tool_calls,
        "ended": turn.ended,
        "transferred": turn.transferred,
        "forced_by_rule": turn.forced_by_rule,
        "latency_ms": turn.latency_ms,
        "error": turn.error,
    }


@router.post("/sessions/{call_id}/end")
async def end_session(call_id: UUID, admin: Admin, sim: Sim) -> dict[str, Any]:
    try:
        await sim.end(admin.clinic_id, call_id)
    except KeyError as exc:
        raise HTTPException(404, "session not found") from exc
    return {"ok": True}


@router.post("/web-call")
async def web_call(admin: Admin, db: DB) -> dict[str, Any]:
    """Config for @vapi-ai/web: start(assistantId, assistantOverrides)."""
    s = get_settings()
    if not (s.vapi_public_key and s.vapi_assistant_id):
        raise HTTPException(
            503, "Voice is not configured: set VAPI_PUBLIC_KEY and VAPI_ASSISTANT_ID"
        )
    clinic = await db.scalar(select(Clinic))
    assert clinic is not None
    return {
        "public_key": s.vapi_public_key,
        "assistant_id": s.vapi_assistant_id,
        "assistant_overrides": {"variableValues": call_variables(get_definition(), clinic)},
    }
