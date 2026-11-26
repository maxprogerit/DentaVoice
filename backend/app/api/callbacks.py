from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.api.deps import DB, User
from app.core.crypto import cipher_for
from app.models import CallbackRequest, Clinic

router = APIRouter(prefix="/api/callbacks", tags=["callbacks"])


@router.get("")
async def list_callbacks(
    user: User, db: DB, status: Literal["open", "done", "all"] = "open"
) -> dict[str, Any]:
    clinic = await db.get(Clinic, user.clinic_id)
    assert clinic is not None
    cipher = cipher_for(clinic.id, clinic.wrapped_dek)
    stmt = (
        select(CallbackRequest)
        .order_by(CallbackRequest.urgent.desc(), CallbackRequest.created_at.desc())
        .limit(200)
    )
    if status != "all":
        stmt = stmt.where(CallbackRequest.status == status)
    return {
        "items": [
            {
                "id": str(cb.id),
                "call_id": str(cb.call_id) if cb.call_id else None,
                "created_at": cb.created_at.isoformat(),
                "reason": cb.reason,
                "urgent": cb.urgent,
                "status": cb.status,
                "caller_name": cipher.decrypt("callback_requests.caller_name", cb.caller_name_enc),
                "caller_phone": cipher.decrypt(
                    "callback_requests.caller_phone", cb.caller_phone_enc
                ),
                "summary": cipher.decrypt("callback_requests.summary", cb.summary_enc),
                "resolved_at": cb.resolved_at.isoformat() if cb.resolved_at else None,
            }
            for cb in await db.scalars(stmt)
        ]
    }


@router.post("/{callback_id}/resolve")
async def resolve_callback(callback_id: UUID, user: User, db: DB) -> dict[str, Any]:
    cb = await db.get(CallbackRequest, callback_id)
    if cb is None:
        raise HTTPException(404, "not found")
    cb.status = "done"
    cb.resolved_at = datetime.now(UTC)
    cb.resolved_by = user.id
    return {"ok": True}
