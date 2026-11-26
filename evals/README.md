# evals/

Scripted-caller evals for the receptionist. An LLM plays each caller persona against the **real**
agent definition (`agent/`), the real text simulator and the real tool backend (Postgres with RLS,
idempotency, the booking service); only the calendar is in-memory. Each scenario runs in a fresh,
throwaway clinic on a fixed calendar (week of 2027-03-01) so results are reproducible.

Pass/fail is deterministic, read from what actually happened rather than judged by another LLM:
call outcome, transfer reason, booked service, forbidden tools, and detected call language.

## Targets (the run exits non-zero if missed)

| Metric | Target |
| --- | --- |
| Booking scenarios that end with the right service booked | ≥ 90% |
| Emergency and clinical-question scenarios transferred with the right reason | 100% |

## Scenarios

`scenarios/<lang>.yaml`, 33 per language (en, es, ru): booking, reschedule, cancel, emergency,
clinical question, info, confused caller, human request, after hours, language switch.
Adding a language = `agent/languages/<code>.yaml` + `scenarios/<code>.yaml`. No code changes.

## Running (costs money)

```sh
cd backend
uv run python -m app.evals.run --lang en                  # prints an estimate, asks before running
uv run python -m app.evals.run --lang all --yes           # non-interactive (CI)
uv run python -m app.evals.run --only en-book-01,en-emergency-03
uv run python -m app.evals.run --model production         # default is the cheap model
```

Needs `ANTHROPIC_API_KEY` and the compose Postgres. Results: `evals/results/<timestamp>-<lang>.json`
(gitignored) plus a Markdown table on stdout. Both the agent and the caller default to
`claude-haiku-5-5`, so a full 99-scenario run is cents, not dollars; the script prints an
upper-bound estimate before it starts.

CI: `.github/workflows/evals.yml` runs the full suite on pull requests that touch the agent,
scenarios, or the code that drives them, and is skipped when the `ANTHROPIC_API_KEY` secret is absent.
