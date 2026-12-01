"""Call lifecycle: outcome, summary and metrics, shared by Vapi calls and simulator sessions.

Outcome and summary are derived from our own tool invocation records, not from the LLM, so
they are deterministic, cheap, and identical for voice and text calls.
"""

import json
import statistics
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import FieldCipher
from app.models import Call, ToolInvocation

_MUTATION_OUTCOME = {
    "book_appointment": "booked",
    "reschedule_appointment": "rescheduled",
    "cancel_appointment": "cancelled",
}


async def tool_events(session: AsyncSession, call: Call) -> list[ToolInvocation]:
    rows = await session.scalars(
        select(ToolInvocation)
        .where(ToolInvocation.call_id == call.id)
        .order_by(ToolInvocation.created_at)
    )
    return list(rows)


def derive_outcome(events: list[ToolInvocation]) -> str:
    ok = [e for e in events if e.ok]
    if any(e.tool_name == "transfer_to_staff" for e in ok):
        return "transferred"
    # A preview (cancel_appointment without confirmed) looked something up but changed nothing.
    mutations = [
        e for e in ok if e.tool_name in _MUTATION_OUTCOME and not (e.facts or {}).get("preview")
    ]
    return _MUTATION_OUTCOME[mutations[-1].tool_name] if mutations else "no_action"


def _when(iso: str | None) -> str:
    if not iso:
        return ""
    return datetime.fromisoformat(iso).strftime("%a %b %d, %I:%M %p").replace(" 0", " ")


def derive_summary(events: list[ToolInvocation], outcome: str, services: dict[str, str]) -> str:
    ok = [e for e in events if e.ok]
    last = {e.tool_name: e.facts for e in ok}
    if outcome == "transferred":
        f = last["transfer_to_staff"]
        how = "live transfer" if f.get("mode") == "live" else "callback requested"
        return f"Transferred to staff ({f.get('reason', 'unknown').replace('_', ' ')}; {how})."
    if outcome in ("booked", "rescheduled", "cancelled"):
        tool = next(t for t, o in _MUTATION_OUTCOME.items() if o == outcome)
        f = last[tool]
        service = services.get(f.get("service_code", ""), f.get("service_code", "appointment"))
        if outcome == "booked":
            return f"Booked {service} on {_when(f.get('start'))} with {f.get('practitioner', 'staff')}."
        if outcome == "rescheduled":
            return f"Rescheduled {service} from {_when(f.get('old_start'))} to {_when(f.get('start'))}."
        return f"Cancelled {service} on {_when(f.get('start'))}."
    topics = sorted(
        {
            str(e.facts["topic"])
            for e in ok
            if e.tool_name == "get_clinic_info" and e.facts.get("topic")
        }
    )
    looked = any(e.tool_name == "check_availability" for e in ok)
    bits = []
    if topics:
        bits.append("asked about " + ", ".join(topics))
    if looked:
        bits.append("checked availability without booking")
    failed = [e.tool_name for e in events if not e.ok]
    if failed:
        bits.append(f"{len(failed)} tool error(s)")
    return ("Caller " + "; ".join(bits) + ". No changes made.") if bits else "No booking changes."


def percentile(values: list[float], pct: float) -> int | None:
    if not values:
        return None
    if len(values) == 1:
        return int(values[0])
    qs = statistics.quantiles(sorted(values), n=100, method="inclusive")
    return int(qs[int(pct) - 1])


async def finalize(
    session: AsyncSession,
    call: Call,
    cipher: FieldCipher,
    services: dict[str, str],
    *,
    ended_at: datetime,
    transcript: list[dict[str, Any]],
    turn_latencies_ms: list[float],
    cost_usd: Any = None,
    cost_breakdown: dict[str, Any] | None = None,
    latency_breakdown: dict[str, Any] | None = None,
    ended_reason: str | None = None,
) -> None:
    events = await tool_events(session, call)
    call.outcome = derive_outcome(events)
    call.summary_enc = cipher.encrypt(
        "calls.summary", derive_summary(events, call.outcome, services)
    )
    call.transcript_enc = cipher.encrypt(
        "calls.transcript", json.dumps(transcript, ensure_ascii=False)
    )
    call.status = "ended"
    call.ended_at = ended_at
    call.duration_seconds = max(0.0, (ended_at - call.started_at).total_seconds())
    call.turn_count = sum(1 for t in transcript if t.get("role") == "user")
    call.latency_p50_ms = percentile(turn_latencies_ms, 50)
    call.latency_p95_ms = percentile(turn_latencies_ms, 95)
    call.latency_breakdown = latency_breakdown
    call.cost_usd = cost_usd
    call.cost_breakdown = cost_breakdown
    call.ended_reason = ended_reason
    await session.flush()


def service_names(services: list[dict[str, Any]]) -> dict[str, str]:
    return {s["code"]: s["name"] for s in services}
