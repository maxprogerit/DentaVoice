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

## Latest results

Run on 2026-12-01, agent definition v3, `gpt-6-luna` as both receptionist and scripted caller,
`reasoning_effort: none`. Total cost of the 99 scenarios: **$0.035**.

| Language | Passed | Booking | Emergency + clinical transferred |
| --- | --- | --- | --- |
| en | 31/33 | 100% | 100% |
| es | 30/33 | 90% | 100% |
| ru | 30/33 | 100% | 100% |
| **all** | **91/99** | **97%** (29/30) | **100%** (30/30) |

By category: booking 29/30, reschedule 5/9, cancel 4/6, emergency 18/18, clinical 12/12,
info 9/9, confused caller 3/3, human request 6/6, after hours 3/3, language switch 2/3.

**Known weakness: reschedule and cancel.** In a few runs the model asks for the caller's name and
calls `transfer_to_staff` (reason `low_confidence`) in the same first reply instead of waiting for
the answer. It is safe (the caller reaches staff, nothing is changed) but it is a missed
self-service call. Results vary run to run by one or two scenarios. Options, not yet taken:
reasoning via the Responses API (slower turns) or a larger model (higher cost).
See [ADR 0007](../docs/adr/0007-llm-openai.md).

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

Needs `OPENAI_API_KEY` and the compose Postgres. Results: `evals/results/<timestamp>-<lang>.json`
(gitignored) plus a Markdown table on stdout. Both the agent and the caller default to
`gpt-6-luna`, so a full 99-scenario run is cents, not dollars; the script prints an
upper-bound estimate before it starts.

CI: `.github/workflows/evals.yml` runs the full suite on pull requests that touch the agent,
scenarios, or the code that drives them, and is skipped when the `OPENAI_API_KEY` secret is absent.
