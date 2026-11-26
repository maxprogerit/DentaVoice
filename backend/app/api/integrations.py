"""Google Calendar OAuth per clinic (authorization-code flow, offline access)."""

from datetime import timedelta
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, Admin
from app.core.config import get_settings
from app.core.crypto import cipher_for
from app.core.security import decode_token, issue_token
from app.models import Clinic, ClinicIntegration
from app.scheduling import google
from app.scheduling.base import SchedulingError

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


@router.get("/google/start")
async def google_start(admin: Admin) -> dict[str, Any]:
    s = get_settings()
    if not (s.google_client_id and s.google_client_secret):
        raise HTTPException(
            503, "Google OAuth is not configured: set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET"
        )
    state = issue_token(
        admin.id, admin.clinic_id, admin.role, purpose="oauth", ttl=timedelta(minutes=10)
    )
    return {"url": google.authorization_url(s.google_client_id, s.google_redirect_uri, state)}


@router.get("/google/callback")
async def google_callback(
    admin: Admin, db: DB, code: str = Query(max_length=2048), state: str = Query(max_length=2048)
) -> RedirectResponse:
    s = get_settings()
    claims = decode_token(state, purpose="oauth")
    # The state must be ours, fresh, and minted for this same signed-in admin.
    if not claims or claims["sub"] != str(admin.id) or claims["cid"] != str(admin.clinic_id):
        raise HTTPException(400, "invalid OAuth state")
    async with httpx.AsyncClient(timeout=10) as http:
        try:
            tokens = await google.exchange_code(
                http, s.google_client_id, s.google_client_secret, s.google_redirect_uri, code
            )
        except SchedulingError as exc:
            raise HTTPException(502, "Google token exchange failed") from exc
    refresh = tokens.get("refresh_token")
    if not refresh:
        raise HTTPException(
            400, "Google did not return a refresh token; remove app access and try again"
        )
    clinic = await db.get(Clinic, admin.clinic_id)
    assert clinic is not None
    cipher = cipher_for(clinic.id, clinic.wrapped_dek)
    integration = await db.scalar(
        select(ClinicIntegration).where(ClinicIntegration.kind == "google_calendar")
    )
    if integration is None:
        integration = ClinicIntegration(clinic_id=clinic.id, kind="google_calendar")
        db.add(integration)
    integration.config = {"calendar_id": "primary", "scopes": tokens.get("scope", "")}
    integration.secret_enc = cipher.encrypt("clinic_integrations.google_calendar", refresh)
    clinic.scheduling_provider = "google"
    return RedirectResponse(
        f"{s.public_app_url}/{clinic.default_language}/settings?google=connected", status_code=303
    )


@router.delete("/google")
async def google_disconnect(admin: Admin, db: DB) -> dict[str, Any]:
    integration = await db.scalar(
        select(ClinicIntegration).where(ClinicIntegration.kind == "google_calendar")
    )
    if integration is not None:
        await db.delete(integration)
    clinic = await db.get(Clinic, admin.clinic_id)
    assert clinic is not None
    if clinic.scheduling_provider == "google":
        clinic.scheduling_provider = "in_memory"
    return {"ok": True}


class OpenDentalIn(BaseModel):
    customer_key: str = Field(min_length=8, max_length=200)
    op_num: int = Field(ge=1)
    base_url: str = Field(default="https://api.opendental.com/api/v1", pattern=r"^https://")


@router.put("/open-dental")
async def open_dental_connect(body: OpenDentalIn, admin: Admin, db: DB) -> dict[str, Any]:
    """Store the clinic's Open Dental customer key (encrypted) and operatory; map practitioners to
    ProvNums via PUT /api/clinic/practitioners/{id}."""
    clinic = await db.get(Clinic, admin.clinic_id)
    assert clinic is not None
    integration = await db.scalar(
        select(ClinicIntegration).where(ClinicIntegration.kind == "open_dental")
    )
    if integration is None:
        integration = ClinicIntegration(clinic_id=clinic.id, kind="open_dental")
        db.add(integration)
    integration.config = {"op_num": body.op_num, "base_url": body.base_url}
    integration.secret_enc = cipher_for(clinic.id, clinic.wrapped_dek).encrypt(
        "clinic_integrations.open_dental", body.customer_key
    )
    return {"ok": True}


@router.delete("/open-dental")
async def open_dental_disconnect(admin: Admin, db: DB) -> dict[str, Any]:
    integration = await db.scalar(
        select(ClinicIntegration).where(ClinicIntegration.kind == "open_dental")
    )
    if integration is not None:
        await db.delete(integration)
    clinic = await db.get(Clinic, admin.clinic_id)
    assert clinic is not None
    if clinic.scheduling_provider == "open_dental":
        clinic.scheduling_provider = "in_memory"
    return {"ok": True}
