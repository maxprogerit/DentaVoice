"""Core schema: clinics, users, calls, appointments, tool invocations, callbacks, audit.

Written as plain SQL on purpose: the exclusion constraint, RLS policies and the
SECURITY DEFINER lookup functions read more clearly in SQL than in Alembic ops.

Tenant isolation:
- The app connects as `dentavoice_app` (not the table owner), so RLS applies to it.
- Each request/transaction sets `app.clinic_id`; every policy compares against it.
- Lookups that must happen before the tenant is known (login by email, inbound phone
  number -> clinic, Vapi call id -> clinic) go through SECURITY DEFINER functions that
  return only ids/hashes, never PHI.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-26
"""

from collections.abc import Sequence

from alembic import op
from app.core.config import get_settings

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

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

SCHEMA = """
CREATE TABLE clinics (
    id uuid PRIMARY KEY,
    slug varchar(64) NOT NULL UNIQUE,
    name varchar(200) NOT NULL,
    timezone varchar(64) NOT NULL,
    default_language varchar(8) NOT NULL,
    address text NOT NULL DEFAULT '',
    public_phone varchar(32) NOT NULL DEFAULT '',
    transfer_number varchar(32) NOT NULL DEFAULT '',
    emergency_number varchar(16) NOT NULL DEFAULT '911',
    hours jsonb NOT NULL DEFAULT '{}',
    services jsonb NOT NULL DEFAULT '[]',
    insurance_accepted jsonb NOT NULL DEFAULT '[]',
    agent_overrides jsonb NOT NULL DEFAULT '[]',
    inbound_number varchar(32) UNIQUE,
    vapi_phone_number_id varchar(64) UNIQUE,
    scheduling_provider varchar(32) NOT NULL DEFAULT 'in_memory'
        CHECK (scheduling_provider IN ('in_memory', 'google', 'open_dental')),
    wrapped_dek bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE practitioners (
    id uuid PRIMARY KEY,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    name varchar(200) NOT NULL,
    external_calendar_id varchar(320),
    external_provider_id varchar(64),
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (clinic_id, id)
);

CREATE TABLE users (
    id uuid PRIMARY KEY,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    email varchar(320) NOT NULL UNIQUE CHECK (email = lower(email)),
    full_name varchar(200) NOT NULL DEFAULT '',
    password_hash varchar(255) NOT NULL,
    role varchar(16) NOT NULL CHECK (role IN ('admin', 'front_desk')),
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE calls (
    id uuid PRIMARY KEY,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    channel varchar(16) NOT NULL CHECK (channel IN ('phone', 'web', 'simulator')),
    vapi_call_id varchar(64) UNIQUE,
    status varchar(16) NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'ended')),
    language varchar(8) NOT NULL,
    agent_version integer NOT NULL DEFAULT 0,
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    duration_seconds double precision,
    outcome varchar(16)
        CHECK (outcome IN ('booked', 'rescheduled', 'cancelled', 'transferred', 'no_action')),
    transfer_reason varchar(32),
    forced_transfer boolean NOT NULL DEFAULT false,
    needs_callback boolean NOT NULL DEFAULT false,
    ended_reason varchar(128),
    caller_phone_enc bytea,
    caller_phone_bidx bytea,
    patient_name_enc bytea,
    summary_enc bytea,
    transcript_enc bytea,
    turn_count integer NOT NULL DEFAULT 0,
    cost_usd numeric(10, 5),
    cost_breakdown jsonb,
    latency_p50_ms integer,
    latency_p95_ms integer,
    latency_breakdown jsonb,
    control_url text,
    appointment_id uuid,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_calls_clinic_started ON calls (clinic_id, started_at DESC);
CREATE INDEX ix_calls_caller_phone_bidx ON calls (caller_phone_bidx);
CREATE INDEX ix_calls_outcome ON calls (outcome);

CREATE TABLE appointments (
    id uuid PRIMARY KEY,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    practitioner_id uuid NOT NULL,
    service_code varchar(64) NOT NULL,
    reason_category varchar(32) NOT NULL,
    period tstzrange NOT NULL CHECK (NOT isempty(period) AND lower_inc(period) AND NOT upper_inc(period)),
    status varchar(16) NOT NULL DEFAULT 'booked' CHECK (status IN ('booked', 'cancelled')),
    patient_name_enc bytea NOT NULL,
    patient_phone_enc bytea NOT NULL,
    patient_phone_bidx bytea NOT NULL,
    external_provider varchar(32) NOT NULL,
    external_id varchar(1024),
    created_by_call_id uuid REFERENCES calls(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    -- The practitioner must belong to the same clinic.
    FOREIGN KEY (clinic_id, practitioner_id) REFERENCES practitioners (clinic_id, id),
    -- No double booking: one practitioner cannot have two overlapping booked appointments.
    CONSTRAINT appointments_no_overlap EXCLUDE USING gist (
        clinic_id WITH =,
        practitioner_id WITH =,
        period WITH &&
    ) WHERE (status = 'booked')
);
CREATE INDEX ix_appointments_clinic_phone ON appointments (clinic_id, patient_phone_bidx);

ALTER TABLE calls ADD CONSTRAINT fk_calls_appointment
    FOREIGN KEY (appointment_id) REFERENCES appointments(id) ON DELETE SET NULL;

CREATE TABLE tool_invocations (
    id uuid PRIMARY KEY,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    call_id uuid REFERENCES calls(id) ON DELETE CASCADE,
    idempotency_key varchar(128) NOT NULL,
    tool_name varchar(64) NOT NULL,
    ok boolean NOT NULL,
    facts jsonb NOT NULL DEFAULT '{}',
    result_enc bytea NOT NULL,
    duration_ms integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (clinic_id, idempotency_key)
);
CREATE INDEX ix_tool_invocations_call ON tool_invocations (call_id);

CREATE TABLE callback_requests (
    id uuid PRIMARY KEY,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    call_id uuid REFERENCES calls(id) ON DELETE SET NULL,
    reason varchar(32) NOT NULL,
    urgent boolean NOT NULL DEFAULT false,
    caller_name_enc bytea,
    caller_phone_enc bytea,
    summary_enc bytea,
    status varchar(16) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done')),
    resolved_at timestamptz,
    resolved_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_callback_requests_clinic_status ON callback_requests (clinic_id, status);

CREATE TABLE clinic_integrations (
    id uuid PRIMARY KEY,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    kind varchar(32) NOT NULL CHECK (kind IN ('google_calendar', 'open_dental')),
    config jsonb NOT NULL DEFAULT '{}',
    secret_enc bytea,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (clinic_id, kind)
);

CREATE TABLE audit_log (
    id uuid PRIMARY KEY,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    action varchar(64) NOT NULL,
    resource_type varchar(32) NOT NULL,
    resource_id varchar(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_log_clinic_created ON audit_log (clinic_id, created_at DESC);

CREATE TABLE simulator_sessions (
    call_id uuid PRIMARY KEY REFERENCES calls(id) ON DELETE CASCADE,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    state_enc bytea NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
"""

FUNCTIONS = """
-- current tenant, NULL when unset (policies then match nothing)
CREATE FUNCTION dv_current_clinic() RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.clinic_id', true), '')::uuid
$$;

CREATE FUNCTION dv_find_user_for_login(p_email text)
RETURNS TABLE (id uuid, clinic_id uuid, password_hash text, role text, is_active boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT u.id, u.clinic_id, u.password_hash::text, u.role::text, u.is_active
    FROM users u WHERE u.email = lower(p_email)
$$;

CREATE FUNCTION dv_clinic_by_vapi_phone(p_phone_number_id text, p_number text)
RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT c.id FROM clinics c
    WHERE (p_phone_number_id IS NOT NULL AND c.vapi_phone_number_id = p_phone_number_id)
       OR (p_number IS NOT NULL AND c.inbound_number = p_number)
    ORDER BY (c.vapi_phone_number_id = p_phone_number_id) DESC NULLS LAST
    LIMIT 1
$$;

CREATE FUNCTION dv_clinic_by_vapi_call(p_vapi_call_id text)
RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT clinic_id FROM calls WHERE vapi_call_id = p_vapi_call_id
$$;

CREATE FUNCTION dv_clinic_by_slug(p_slug text)
RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT id FROM clinics WHERE slug = p_slug
$$;
"""


def _app_role_sql() -> str:
    # In the prod design the role is managed by Terraform/Secrets Manager instead.
    # Escaped by doubling quotes; the value is operator config, not user input.
    password = get_settings().app_db_password.replace("'", "''")
    return _APP_ROLE_TEMPLATE.replace("{password}", password)


_APP_ROLE_TEMPLATE = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dentavoice_app') THEN
        CREATE ROLE dentavoice_app LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS;
    ELSE
        ALTER ROLE dentavoice_app LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS;
    END IF;
END $$;
GRANT USAGE ON SCHEMA public TO dentavoice_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO dentavoice_app;
REVOKE ALL ON alembic_version FROM dentavoice_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO dentavoice_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO dentavoice_app;
"""


def _run_script(sql: str) -> None:
    """asyncpg executes one statement per call: split on ';' line ends outside $$ bodies."""
    buf: list[str] = []
    for line in sql.splitlines():
        if not buf and (not line.strip() or line.strip().startswith("--")):
            continue
        buf.append(line)
        chunk = "\n".join(buf)
        if line.rstrip().endswith(";") and chunk.count("$$") % 2 == 0:
            op.execute(chunk)
            buf = []
    if "\n".join(buf).strip():
        op.execute("\n".join(buf))


def upgrade() -> None:
    _run_script(SCHEMA)
    _run_script(FUNCTIONS)

    # Row Level Security. The owner (migrations, seed) is not subject to RLS; the app role is.
    op.execute("ALTER TABLE clinics ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON clinics "
        "USING (id = dv_current_clinic()) WITH CHECK (id = dv_current_clinic())"
    )
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (clinic_id = dv_current_clinic()) "
            "WITH CHECK (clinic_id = dv_current_clinic())"
        )

    _run_script(_app_role_sql())


def downgrade() -> None:
    op.execute(
        "DROP TABLE IF EXISTS simulator_sessions, audit_log, clinic_integrations, "
        "callback_requests, tool_invocations CASCADE"
    )
    op.execute("ALTER TABLE calls DROP CONSTRAINT IF EXISTS fk_calls_appointment")
    op.execute("DROP TABLE IF EXISTS appointments, calls, users, practitioners, clinics CASCADE")
    op.execute(
        "DROP FUNCTION IF EXISTS dv_current_clinic, dv_find_user_for_login, "
        "dv_clinic_by_vapi_phone, dv_clinic_by_vapi_call, dv_clinic_by_slug"
    )
