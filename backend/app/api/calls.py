"""Calls list, search, detail. PHI rules:
- Search terms travel in a POST body, never in the URL.
- Encrypted fields are decrypted in memory only for the response.
- Every transcript view writes an audit_log row.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select

from app.api.deps import DB, User
from app.core.crypto import FieldCipher, cipher_for, mask_phone
from app.models import Appointment, AuditLog, Call, Clinic, Practitioner

router = APIRouter(prefix="/api/calls", tags=["calls"])

Outcome = Literal["booked", "rescheduled", "cancelled", "transferred", "no_action"]
MAX_SEARCH_SCAN = 1000


class CallFilters(BaseModel):
    date_from: datetime | None = None
    date_to: datetime | None = None
    outcome: Outcome | None = None
    language: str | None = Field(default=None, max_length=8)
    channel: Literal["phone", "web", "simulator"] | None = None


class SearchIn(CallFilters):
    q: str = Field(min_length=2, max_length=100)


def _filtered(f: CallFilters) -> Select[Call]:
    stmt = select(Call)
    if f.date_from:
        stmt = stmt.where(Call.started_at >= f.date_from)
    if f.date_to:
        stmt = stmt.where(Call.started_at < f.date_to)
    if f.outcome:
        stmt = stmt.where(Call.outcome == f.outcome)
    if f.language:
        stmt = stmt.where(Call.language == f.language)
    if f.channel:
        stmt = stmt.where(Call.channel == f.channel)
    return stmt


def _item(call: Call, cipher: FieldCipher) -> dict[str, Any]:
    return {
        "id": str(call.id),
        "started_at": call.started_at.isoformat(),
        "channel": call.channel,
        "status": call.status,
        "language": call.language,
        "outcome": call.outcome,
        "transfer_reason": call.transfer_reason,
        "forced_transfer": call.forced_transfer,
        "needs_callback": call.needs_callback,
        "duration_seconds": call.duration_seconds,
        "cost_usd": float(call.cost_usd) if call.cost_usd is not None else None,
        "latency_p50_ms": call.latency_p50_ms,
        "caller": mask_phone(cipher.decrypt("calls.caller_phone", call.caller_phone_enc)),
        "patient_name": cipher.decrypt("calls.patient_name", call.patient_name_enc),
        "summary": cipher.decrypt("calls.summary", call.summary_enc),
    }


async def _cipher(db: DB, user: User) -> FieldCipher:
    clinic = await db.get(Clinic, user.clinic_id)
    assert clinic is not None
    return cipher_for(clinic.id, clinic.wrapped_dek)


@router.get("")
async def list_calls(
    user: User,
    db: DB,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    outcome: Outcome | None = None,
    language: str | None = Query(default=None, max_length=8),
    channel: Literal["phone", "web", "simulator"] | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    f = CallFilters(
        date_from=date_from, date_to=date_to, outcome=outcome, language=language, channel=channel
    )
    stmt = _filtered(f)
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = await db.scalars(
        stmt.order_by(Call.started_at.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    cipher = await _cipher(db, user)
    return {
        "items": [_item(c, cipher) for c in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/search")
async def search_calls(body: SearchIn, user: User, db: DB) -> dict[str, Any]:
    """Encrypted fields can't be searched in SQL: scan a bounded, filtered window in memory.
    Defaults to the last 90 days."""
    if body.date_from is None:
        body.date_from = datetime.now(UTC) - timedelta(days=90)
    rows = list(
        await db.scalars(_filtered(body).order_by(Call.started_at.desc()).limit(MAX_SEARCH_SCAN))
    )
    cipher = await _cipher(db, user)
    q = body.q.casefold()
    digits = "".join(ch for ch in body.q if ch.isdigit())
    hits = []
    for call in rows:
        name = cipher.decrypt("calls.patient_name", call.patient_name_enc) or ""
        phone = cipher.decrypt("calls.caller_phone", call.caller_phone_enc) or ""
        summary = cipher.decrypt("calls.summary", call.summary_enc) or ""
        transcript = cipher.decrypt("calls.transcript", call.transcript_enc) or ""
        if (
            q in name.casefold()
            or q in summary.casefold()
            or q in transcript.casefold()
            or (len(digits) >= 4 and digits in phone)
        ):
            hits.append(_item(call, cipher))
    return {
        "items": hits[:100],
        "total": len(hits),
        "scanned": len(rows),
        "truncated": len(rows) == MAX_SEARCH_SCAN,
    }


@router.get("/{call_id}")
async def call_detail(call_id: UUID, user: User, db: DB) -> dict[str, Any]:
    call = await db.get(Call, call_id)
    if (
        call is None
    ):  # RLS makes other clinics' calls invisible, so this is also the cross-tenant case
        raise HTTPException(404, "call not found")
    cipher = await _cipher(db, user)
    db.add(
        AuditLog(
            clinic_id=user.clinic_id,
            user_id=user.id,
            action="transcript.view",
            resource_type="call",
            resource_id=str(call.id),
        )
    )
    appointment = None
    if call.appointment_id:
        appt = await db.get(Appointment, call.appointment_id)
        if appt is not None:
            practitioner = await db.get(Practitioner, appt.practitioner_id)
            appointment = {
                "id": str(appt.id),
                "service_code": appt.service_code,
                "start": appt.period.lower.isoformat() if appt.period.lower else None,
                "end": appt.period.upper.isoformat() if appt.period.upper else None,
                "status": appt.status,
                "practitioner": practitioner.name if practitioner else None,
                "calendar": appt.external_provider,
                "external_id": appt.external_id,
            }
    transcript = json.loads(cipher.decrypt("calls.transcript", call.transcript_enc) or "[]")
    return {
        **_item(call, cipher),
        "ended_at": call.ended_at.isoformat() if call.ended_at else None,
        "ended_reason": call.ended_reason,
        "agent_version": call.agent_version,
        "turn_count": call.turn_count,
        "latency_p95_ms": call.latency_p95_ms,
        "latency_breakdown": call.latency_breakdown,
        "cost_breakdown": call.cost_breakdown,
        "transcript": transcript,
        "appointment": appointment,
    }
