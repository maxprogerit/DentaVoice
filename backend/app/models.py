"""ORM models. Spring analogue: JPA @Entity classes.

Every tenant table carries clinic_id and is protected by Postgres Row Level Security
(see alembic/versions/0002_core_schema.py). Columns ending in _enc hold AES-GCM ciphertext
(app/core/crypto.py); columns ending in _bidx hold blind-index HMACs for exact lookups.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSTZRANGE, Range
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _clinic_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("clinics.id", ondelete="CASCADE"), index=True, nullable=False)


class Clinic(TimestampMixin, Base):
    __tablename__ = "clinics"

    id: Mapped[uuid.UUID] = _uuid_pk()
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(64))
    default_language: Mapped[str] = mapped_column(String(8))
    address: Mapped[str] = mapped_column(Text, default="")
    public_phone: Mapped[str] = mapped_column(String(32), default="")
    transfer_number: Mapped[str] = mapped_column(String(32), default="")
    emergency_number: Mapped[str] = mapped_column(String(16), default="911")
    hours: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    services: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    insurance_accepted: Mapped[list[str]] = mapped_column(JSONB, default=list)
    agent_overrides: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # Inbound routing: a Vapi phone number (id) or E.164 number -> this clinic.
    inbound_number: Mapped[str | None] = mapped_column(String(32), unique=True)
    vapi_phone_number_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    scheduling_provider: Mapped[str] = mapped_column(String(32), default="in_memory")
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Practitioner(TimestampMixin, Base):
    __tablename__ = "practitioners"

    id: Mapped[uuid.UUID] = _uuid_pk()
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    name: Mapped[str] = mapped_column(String(200))
    external_calendar_id: Mapped[str | None] = mapped_column(String(320))
    external_provider_id: Mapped[str | None] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    email: Mapped[str] = mapped_column(String(320), unique=True)
    full_name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))  # admin | front_desk
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Call(TimestampMixin, Base):
    __tablename__ = "calls"

    id: Mapped[uuid.UUID] = _uuid_pk()
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    channel: Mapped[str] = mapped_column(String(16))  # phone | web | simulator
    vapi_call_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="in_progress")  # in_progress | ended
    language: Mapped[str] = mapped_column(String(8))
    agent_version: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[float | None]
    # booked | rescheduled | cancelled | transferred | no_action
    outcome: Mapped[str | None] = mapped_column(String(16), index=True)
    transfer_reason: Mapped[str | None] = mapped_column(String(32))
    forced_transfer: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_callback: Mapped[bool] = mapped_column(Boolean, default=False)
    ended_reason: Mapped[str | None] = mapped_column(String(128))
    caller_phone_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    caller_phone_bidx: Mapped[bytes | None] = mapped_column(LargeBinary, index=True)
    patient_name_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    summary_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    transcript_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 5))
    cost_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    latency_p50_ms: Mapped[int | None]
    latency_p95_ms: Mapped[int | None]
    latency_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    control_url: Mapped[str | None] = mapped_column(Text)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("appointments.id", ondelete="SET NULL", use_alter=True)
    )


class Appointment(TimestampMixin, Base):
    __tablename__ = "appointments"

    id: Mapped[uuid.UUID] = _uuid_pk()
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    practitioner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practitioners.id", ondelete="RESTRICT")
    )
    service_code: Mapped[str] = mapped_column(String(64))
    reason_category: Mapped[str] = mapped_column(String(32))
    # Half-open [start, end) in UTC. EXCLUDE constraint prevents overlaps per practitioner.
    period: Mapped[Range[datetime]] = mapped_column(TSTZRANGE)
    status: Mapped[str] = mapped_column(String(16), default="booked")  # booked | cancelled
    patient_name_enc: Mapped[bytes] = mapped_column(LargeBinary)
    patient_phone_enc: Mapped[bytes] = mapped_column(LargeBinary)
    patient_phone_bidx: Mapped[bytes] = mapped_column(LargeBinary, index=True)
    external_provider: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str | None] = mapped_column(String(1024))
    created_by_call_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("calls.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ToolInvocation(TimestampMixin, Base):
    """One row per tool call. Doubles as the idempotency store (unique clinic + key)."""

    __tablename__ = "tool_invocations"
    __table_args__ = (UniqueConstraint("clinic_id", "idempotency_key"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    call_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("calls.id", ondelete="CASCADE"), index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128))
    tool_name: Mapped[str] = mapped_column(String(64))
    ok: Mapped[bool] = mapped_column(Boolean)
    # Non-PHI facts used for outcome/summary (e.g. service code, start time, reason).
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result_enc: Mapped[bytes] = mapped_column(LargeBinary)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)


class CallbackRequest(TimestampMixin, Base):
    __tablename__ = "callback_requests"

    id: Mapped[uuid.UUID] = _uuid_pk()
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("calls.id", ondelete="SET NULL"))
    reason: Mapped[str] = mapped_column(String(32))
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    caller_name_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    caller_phone_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    summary_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | done
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class ClinicIntegration(TimestampMixin, Base):
    __tablename__ = "clinic_integrations"
    __table_args__ = (UniqueConstraint("clinic_id", "kind"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    kind: Mapped[str] = mapped_column(String(32))  # google_calendar | open_dental
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    secret_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AuditLog(TimestampMixin, Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = _uuid_pk()
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(64))  # e.g. transcript.view
    resource_type: Mapped[str] = mapped_column(String(32))
    resource_id: Mapped[str] = mapped_column(String(64))


class SimulatorSession(Base):
    __tablename__ = "simulator_sessions"

    call_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("calls.id", ondelete="CASCADE"), primary_key=True
    )
    clinic_id: Mapped[uuid.UUID] = _clinic_fk()
    state_enc: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


TENANT_TABLES = [
    "practitioners",
    "users",
    "calls",
    "appointments",
    "tool_invocations",
    "callback_requests",
    "clinic_integrations",
    "audit_log",
    "simulator_sessions",
]
