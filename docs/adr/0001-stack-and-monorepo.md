# ADR 0001: Stack and monorepo layout

- Status: accepted
- Date: 2026-11-26

## Context

DentaVoice is a solo-built MVP: an AI voice receptionist for dental clinics, with a staff
dashboard. It must be demo-able quickly, cheap to run, and credible as a portfolio project
that touches PHI (so compliance design matters even though only synthetic data is used).

## Decision

One repository with these top-level folders:

| Folder      | Contents                                                              |
|-------------|-----------------------------------------------------------------------|
| `backend/`  | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 async, Alembic, uv  |
| `frontend/` | Next.js (App Router, TypeScript), Tailwind, shadcn/ui, TanStack Query, next-intl |
| `agent/`    | Agent definition as code: prompts, tool schemas, languages, clinic templates |
| `evals/`    | Scripted-caller eval harness and scenarios                            |
| `infra/`    | Caddy config for the demo VPS, Terraform skeleton for the prod design |
| `docs/`     | ADRs, compliance docs                                                 |

Voice runs on Vapi (assistant + tools via server webhooks). Database is PostgreSQL 16.
Local stack is `docker compose`.

Further choices:

- **Tests run against real Postgres, not SQLite.** Row Level Security, exclusion constraints
  and `tstzrange` do not exist in SQLite; tests there would pass for the wrong reasons.
- **npm** for the frontend (already present, one fewer tool than pnpm).
- **No task runner** (make/just): `make` is not available on Windows by default. Commands are
  listed in the README.
- **LF line endings enforced** via `.gitattributes` so scripts work inside Linux containers.

## Consequences

- A single PR can change agent prompt, tool backend and eval scenarios together, which is what
  makes "eval in CI on prompt changes" practical.
- Running backend tests locally requires the compose Postgres to be up.
