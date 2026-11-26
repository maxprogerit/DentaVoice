# ADR 0002: One Vapi assistant per environment, clinic data per call

- Status: accepted
- Date: 2026-11-26

## Context

Every clinic has its own name, hours, services, insurance list, language and transfer number.
Vapi assistants could be created per clinic, but the brief asks for one assistant per environment,
and Vapi's HIPAA guidance says PHI must not be stored in assistant configuration.

## Decision

- A single assistant per environment (`dentavoice-dev|staging|prod`), built from `agent/` by
  `app.vapi.sync`. Its system message is `agent/prompts/system.md` verbatim, with a
  `{{ clinic_context }}` placeholder; `firstMessage` is `{{first_message}}`.
- Clinic-specific text is rendered by our backend from the same template the simulator uses and
  passed per call in `assistantOverrides.variableValues` (LiquidJS substitution in Vapi).
- Inbound phone: the number is imported with no assistant; Vapi sends `assistant-request` and we
  resolve the clinic by phone-number id. Web calls: the dashboard requests the variables.
- A signed `dv_token` (HS256, 30 min) inside the variables binds a call to a clinic, so a browser
  cannot point a web call at another clinic by editing variables.

## Consequences

- Prompt and tool changes ship once for all clinics; the simulator and evals exercise the exact
  same text as voice calls.
- A missing variable would leave a blank in the prompt, so `call_variables()` always sets all three.
- Transfer numbers differ per clinic, so we transfer with live call control (`controlUrl`) instead of
  a static `transferCall` destination.
