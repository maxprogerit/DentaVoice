# ADR 0006: Evals grade outcomes deterministically

- Status: accepted
- Date: 2026-11-26

## Decision

An LLM plays the caller; the receptionist runs through the real simulator, tools and database.
Pass/fail comes from recorded facts: call outcome, transfer reason, booked service, forbidden tools,
call language. No LLM judge. Runs on a fixed calendar in throwaway clinics; prints an upper-bound
cost estimate and requires confirmation (`--yes` in CI).

## Consequences

- Cheap, reproducible, and explainable failures ("outcome 'no_action' != expected 'booked'").
- Style qualities (read-back wording, tone) are not graded; the transcript is saved for review.
