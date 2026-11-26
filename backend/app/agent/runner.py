"""Runs one tool call in its own tenant transaction. Used by the Vapi webhook and the simulator.

If the commit fails after an external calendar event was created, the event is cancelled
(compensation), so the clinic calendar never shows a booking our database does not have.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.agent.definition import AgentDefinition
from app.agent.tools import ToolContext, ToolResult, compensate, execute_tool
from app.core.crypto import cipher_for
from app.db.session import tenant_session
from app.models import Call, Clinic
from app.scheduling.factory import provider_for


async def run_tool(
    definition: AgentDefinition,
    clinic_id: UUID,
    call_id: UUID,
    name: str,
    args: dict[str, Any] | str,
    idempotency_key: str,
    now: datetime | None = None,
) -> ToolResult:
    ctx: ToolContext | None = None
    try:
        async with tenant_session(clinic_id) as session:
            clinic = await session.get(Clinic, clinic_id)
            call = await session.get(Call, call_id)
            if clinic is None or call is None:
                return ToolResult(
                    "Internal error: call not found.", ok=False, facts={"error": "no_call"}
                )
            cipher = cipher_for(clinic.id, clinic.wrapped_dek)
            provider = await provider_for(session, clinic, cipher)
            ctx = ToolContext(
                session, clinic, cipher, call, provider, definition, now or datetime.now(UTC)
            )
            return await execute_tool(ctx, name, args, idempotency_key)
    except BaseException:
        if ctx is not None:
            await compensate(ctx)
        raise
