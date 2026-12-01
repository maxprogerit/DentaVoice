# DentaVoice

**AI voice receptionist for dental clinics.** It answers the clinic's phone, books, reschedules and
cancels appointments, answers questions about hours, location, services and insurance, and hands
emergencies and clinical questions to staff. Every call appears in a staff dashboard with its
outcome, summary, transcript, latency and cost.

> Working demo, built solo. Synthetic patient data only; not deployed with real patients.
> Designed for HIPAA ([BAA plan](docs/compliance/baa-plan.md)), not certified.

![A real voice call in the dashboard](docs/screenshots/voice-call.png)

*A real browser voice call through Vapi: the agent checked availability, read the details back,
booked only after the caller said "yeah", and the call landed in the dashboard as Booked.*

## Highlights

- **Voice booking end to end.** Vapi (Deepgram speech-to-text, OpenAI GPT-6 Luna, ElevenLabs voice)
  calls six backend tools over authenticated webhooks: availability, book, reschedule, cancel,
  clinic info, transfer to staff.
- **Tested like a product, not a prompt.** 99 scripted-caller scenarios in English, Spanish and
  Russian run against the real backend and database: booking 97%, emergency and clinical
  transfers 100%. CI gates changes to the agent. [Results](evals/README.md#latest-results)
- **The tests caught real bugs.** US numbers in `+1` format did not match stored bookings, and the
  model could cancel an appointment before the caller said yes. Both are fixed in code, not only in
  the prompt ([ADR 0007](docs/adr/0007-llm-openai.md)).
- **Safety floor outside the LLM.** Deterministic per-language rules force a transfer on
  emergencies, whatever the model decides ([ADR 0003](docs/adr/0003-deterministic-safety-rules.md)).
- **Built for patient data.** Row Level Security per clinic, per-clinic envelope encryption of
  transcripts, a test that fails if patient data reaches the logs, an audit log of transcript
  views, a vendor BAA plan and an AWS Terraform design.
- **Multi-clinic** with admin and front-desk roles; dashboard in English, Spanish and Russian.

## Measured on a real call

| Metric | Value |
| --- | --- |
| Outcome | Booked, details read back and confirmed |
| Cost | $0.13 for a 1:38 call (about $0.08 per minute) |
| Turn latency p50 | 5.4 s (LLM 3.8 s average; speech-to-text 0.7 s; voice 0.35 s) |

**Known issues.** Response latency is well above the 1.2 s target, and the time is spent in the LLM
step; this is the next thing being fixed. Switching a live voice call to Russian did not work yet,
although the Russian text evals pass.

## Dashboard

![Overview](docs/screenshots/overview.png)

![Calls list](docs/screenshots/calls.png)

*Overview and calls list with seeded synthetic data: the numbers on these two screens are generated,
not measured.*

**Stack:** Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL 16, Next.js 16, TypeScript, Tailwind,
shadcn/ui, Vapi, OpenAI, Docker, GitHub Actions, Terraform.

## Architecture

```mermaid
flowchart LR
    caller((Caller)) -- PSTN --> twilio[Twilio number]
    twilio --> vapi[Vapi<br/>orchestration]
    browser((Staff browser)) -- HTTPS --> caddy[Caddy / ALB]
    vapi <-- STT --> deepgram[Deepgram Nova-3<br/>en/es/ru multi]
    vapi <-- LLM --> llm[OpenAI GPT-6 Luna]
    vapi <-- TTS --> eleven[ElevenLabs Flash v2.5]
    vapi -- "webhooks: tool-calls,<br/>transcript, end-of-call" --> api
    caddy --> web[Next.js dashboard]
    caddy -- "/api, /vapi" --> api[FastAPI backend]
    api -- "live call control<br/>(transfer, say)" --> vapi
    api --> db[(PostgreSQL 16<br/>RLS + encrypted PHI)]
    api --> cal{SchedulingProvider}
    cal --> gcal[Google Calendar]
    cal --> od[Open Dental API]
    cal --> mem[In-memory]
    agent[/agent/: prompt, tools,<br/>languages, clinics/] -. sync .-> vapi
    agent -. same definition .-> sim[Text simulator<br/>+ eval harness]
    sim --> api
```

- **One agent definition** (`agent/`) drives the Vapi assistant, the text simulator and the evals,
  so all three behave the same ([ADR 0002](docs/adr/0002-one-shared-vapi-assistant.md)).
- **Safety floor**: per-language deterministic rules force a transfer on emergencies and clinical
  questions, next to the LLM ([ADR 0003](docs/adr/0003-deterministic-safety-rules.md)).
- **No double booking**: Postgres EXCLUDE constraint plus an in-transaction re-check of the
  external calendar ([ADR 0005](docs/adr/0005-scheduling-provider.md)).
- **PHI**: per-clinic envelope encryption, Row Level Security, no PHI in logs (tested) or URLs,
  audit log for transcript views ([ADR 0004](docs/adr/0004-encryption-and-tenancy.md)).

## What's where

| Folder | What |
| --- | --- |
| `agent/` | System prompt, tool schemas, en/es/ru language packs (greeting, safety rules), demo clinics |
| `backend/` | FastAPI, SQLAlchemy 2 async, Alembic, uv. Tools, scheduling, Vapi webhook + sync, simulator, evals |
| `frontend/` | Next.js 16 App Router, Tailwind, shadcn/ui, TanStack Query, next-intl (en/es/ru) |
| `evals/` | 99 scripted-caller scenarios (33 per language), how to run them, latest results (91/99) |
| `infra/deploy/` | Single-VPS demo: compose + Caddy (HTTPS) |
| `infra/terraform/` | AWS production design (validated, not deployed) |
| `docs/` | ADRs, environments, compliance (BAA plan), demo script |

## Quick start (local)

Requirements: Docker Desktop. For working outside containers: [uv](https://docs.astral.sh/uv/) and Node 22.

```sh
cp .env.example .env
docker compose up --build
```

- Dashboard: <http://localhost:3000>. Log in as `admin@bright-smile.demo` / `dentavoice-demo`
  (or `frontdesk@…`, or the Spanish clinic `admin@sonrisa.demo`). Seeded with synthetic calls.
- API docs: <http://localhost:8000/docs> · Postgres: `localhost:5433`.

The backend container runs migrations and seeds the two demo clinics on start (idempotent).

### Talk to the agent without spending voice minutes

Set `OPENAI_API_KEY` in `.env`, then use **Test agent** in the dashboard, or the terminal:

```sh
cd backend && uv run python -m app.simulator.cli --clinic bright-smile
```

### Voice

Expose the backend over HTTPS (e.g. `cloudflared tunnel --url http://localhost:8000`), set
`PUBLIC_API_URL`, `VAPI_API_KEY`, `VAPI_PUBLIC_KEY`, `VAPI_SERVER_CREDENTIAL_ID`, then
`uv run python -m app.vapi.sync` and put the printed id in `VAPI_ASSISTANT_ID`.
Full steps, including the phone number: [infra/deploy/README.md](infra/deploy/README.md).

## Quality gates

| Check | Command |
| --- | --- |
| Backend lint / types / tests (real Postgres) | `cd backend && uv run ruff check . && uv run mypy && uv run pytest` |
| Frontend lint / types / build | `cd frontend && npm run lint && npm run typecheck && npm run build` |
| E2E (running stack) | `cd frontend && npx playwright test` |
| Evals (costs tokens; asks first) | `cd backend && uv run python -m app.evals.run --lang all` |
| Terraform | see [infra/terraform/README.md](infra/terraform/README.md) |

CI runs all of these except evals on every push; evals run on pull requests that touch the agent
when an `OPENAI_API_KEY` secret is configured.

## Success criteria → where they are met

| Criterion | Where |
| --- | --- |
| Voice call books into Google Calendar; dashboard shows it within 10 s | `app/vapi/webhook.py`, `app/scheduling/google.py`; calls list polls every 5 s |
| Voice turn latency p50 measured and shown per call | Vapi `performanceMetrics.turnLatencies` → `calls.latency_p50_ms`, call detail page |
| ≥ 30 eval scenarios per language; booking ≥ 90 %; emergency/clinical transfer 100 % | Met on 2026-12-01: booking 97 %, emergency/clinical 100 % ([results](evals/README.md#latest-results)); enforced by `app/evals/runner.py` exit code |
| No PHI in logs, enforced by a test | `backend/tests/test_phi_logging.py` |
| Two demo clinics, different hours/services/languages, isolated | `agent/clinics/*.yaml`, RLS tests in `tests/test_rls.py` |
| `docker compose up` starts everything; seed creates demo data | `docker-compose.yml`, `app/seed.py` |

## Environment

All settings: [.env.example](.env.example). Environment separation:
[docs/environments.md](docs/environments.md).
