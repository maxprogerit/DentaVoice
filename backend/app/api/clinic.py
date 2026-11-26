"""Clinic settings. Everyone can read; only admins can change."""

import re
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.agent.definition import get_definition
from app.api.deps import DB, Admin, User
from app.models import Clinic, ClinicIntegration, Practitioner
from app.scheduling.hours import WEEKDAYS

router = APIRouter(prefix="/api/clinic", tags=["clinic"])

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_PHONE = re.compile(r"^\+?[0-9 ()\-.]{7,20}$")


class Service(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9_]{2,40}$")
    name: str = Field(min_length=2, max_length=80)
    duration_min: int = Field(ge=10, le=240)


class ClinicSettingsIn(BaseModel):
    """Spring analogue: a request DTO with Bean Validation annotations."""

    name: str = Field(min_length=2, max_length=200)
    timezone: str
    default_language: str
    address: str = Field(max_length=300)
    public_phone: str = Field(max_length=32)
    transfer_number: str = Field(max_length=32)
    emergency_number: str = Field(min_length=2, max_length=16)
    hours: dict[str, list[list[str]]]
    services: list[Service] = Field(min_length=1, max_length=30)
    insurance_accepted: list[str] = Field(max_length=50)
    agent_overrides: list[str] = Field(max_length=10)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("unknown time zone") from exc
        return v

    @field_validator("default_language")
    @classmethod
    def _lang(cls, v: str) -> str:
        if v not in get_definition().languages:
            raise ValueError(f"language must be one of {get_definition().languages}")
        return v

    @field_validator("transfer_number", "public_phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        if v and not _PHONE.match(v):
            raise ValueError("invalid phone number")
        return v

    @field_validator("hours")
    @classmethod
    def _hours(cls, v: dict[str, list[list[str]]]) -> dict[str, list[list[str]]]:
        for day, spans in v.items():
            if day not in WEEKDAYS:
                raise ValueError(f"unknown day {day}")
            for span in spans:
                if len(span) != 2 or not all(_HHMM.match(t) for t in span) or span[0] >= span[1]:
                    raise ValueError(
                        f"invalid hours for {day}: use [['HH:MM', 'HH:MM']] with open < close"
                    )
        return {d: v[d] for d in WEEKDAYS if v.get(d)}

    @field_validator("services")
    @classmethod
    def _unique(cls, v: list[Service]) -> list[Service]:
        if len({s.code for s in v}) != len(v):
            raise ValueError("service codes must be unique")
        return v

    @field_validator("agent_overrides")
    @classmethod
    def _overrides(cls, v: list[str]) -> list[str]:
        cleaned = [line.strip()[:300] for line in v if line.strip()]
        return cleaned


def _out(c: Clinic) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "slug": c.slug,
        "name": c.name,
        "timezone": c.timezone,
        "default_language": c.default_language,
        "address": c.address,
        "public_phone": c.public_phone,
        "transfer_number": c.transfer_number,
        "emergency_number": c.emergency_number,
        "hours": c.hours,
        "services": c.services,
        "insurance_accepted": c.insurance_accepted,
        "agent_overrides": c.agent_overrides,
        "scheduling_provider": c.scheduling_provider,
        "inbound_number": c.inbound_number,
        "languages": get_definition().languages,
    }


@router.get("")
async def get_clinic(user: User, db: DB) -> dict[str, Any]:
    clinic = await db.get(Clinic, user.clinic_id)
    assert clinic is not None
    practitioners = await db.scalars(select(Practitioner).order_by(Practitioner.name))
    integrations = await db.scalars(select(ClinicIntegration))
    return {
        **_out(clinic),
        "practitioners": [
            {"id": str(p.id), "name": p.name, "active": p.active} for p in practitioners
        ],
        "integrations": {i.kind: {"connected": True, "config": i.config} for i in integrations},
    }


@router.put("")
async def update_clinic(body: ClinicSettingsIn, admin: Admin, db: DB) -> dict[str, Any]:
    clinic = await db.get(Clinic, admin.clinic_id)
    assert clinic is not None
    data = body.model_dump()
    data["services"] = [s.model_dump() for s in body.services]
    for key, value in data.items():
        setattr(clinic, key, value)
    await db.flush()
    return _out(clinic)


class ProviderIn(BaseModel):
    provider: Literal["in_memory", "google", "open_dental"]


@router.put("/scheduling-provider")
async def set_provider(body: ProviderIn, admin: Admin, db: DB) -> dict[str, Any]:
    clinic = await db.get(Clinic, admin.clinic_id)
    assert clinic is not None
    if body.provider != "in_memory":
        kind = {"google": "google_calendar", "open_dental": "open_dental"}[body.provider]
        if await db.scalar(select(ClinicIntegration).where(ClinicIntegration.kind == kind)) is None:
            raise HTTPException(409, f"connect {kind} first")
    clinic.scheduling_provider = body.provider
    return {"scheduling_provider": clinic.scheduling_provider}


class PractitionerIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    active: bool = True
    external_provider_id: str | None = Field(
        default=None, pattern=r"^\d{1,9}$"
    )  # Open Dental ProvNum
    external_calendar_id: str | None = Field(default=None, max_length=320)  # Google calendar id


@router.put("/practitioners/{practitioner_id}")
async def update_practitioner(
    practitioner_id: UUID, body: PractitionerIn, admin: Admin, db: DB
) -> dict[str, Any]:
    p = await db.get(Practitioner, practitioner_id)
    if p is None:
        raise HTTPException(404, "not found")
    p.name, p.active = body.name, body.active
    p.external_provider_id = body.external_provider_id or None
    p.external_calendar_id = body.external_calendar_id or None
    return {
        "id": str(p.id),
        "name": p.name,
        "active": p.active,
        "external_provider_id": p.external_provider_id,
        "external_calendar_id": p.external_calendar_id,
    }
