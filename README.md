# DentaVoice

AI voice receptionist for dental clinics. It answers inbound calls, books, reschedules and
cancels appointments, answers basic questions, and transfers to staff for emergencies or
anything it is unsure about. Staff see every call in a web dashboard.

> Status: Phase 0 (skeleton). Synthetic data only.

## Layout

| Folder      | What                                                                    |
|-------------|-------------------------------------------------------------------------|
| `backend/`  | FastAPI, SQLAlchemy 2.0 async, Alembic, PostgreSQL 16 (uv)              |
| `frontend/` | Next.js 16 App Router, Tailwind, shadcn/ui, TanStack Query, next-intl   |
| `agent/`    | Agent definition as code (prompts, tool schemas, languages, clinics)    |
| `evals/`    | Scripted-caller eval harness                                            |
| `infra/`    | Caddy (demo VPS), Terraform skeleton (prod design)                      |
| `docs/`     | ADRs (`docs/adr`), compliance                                           |

## Quick start

Requirements: Docker Desktop. For working outside containers: [uv](https://docs.astral.sh/uv/)
and Node 22.

```sh
cp .env.example .env
docker compose up --build
```

- Frontend: http://localhost:3000 (status page shows backend + database health)
- Backend: http://localhost:8000/healthz, http://localhost:8000/readyz, docs at `/docs`
- Postgres: `localhost:5433` (5433 on the host so it does not clash with a local Postgres)

The backend container runs `alembic upgrade head` on start.

## Common commands

Backend (from `backend/`, needs the compose Postgres running):

```sh
uv sync                      # install deps into .venv
uv run pytest                # tests (real Postgres)
uv run ruff format . && uv run ruff check .
uv run mypy
uv run alembic upgrade head  # apply migrations
uv run alembic revision -m "describe change"   # new migration
uv run uvicorn app.main:app --reload            # run outside Docker
```

Frontend (from `frontend/`):

```sh
npm install
npm run dev
npm run lint && npm run format:check && npm run typecheck
npm run build
```

Reset the local database: `docker compose down -v`.
