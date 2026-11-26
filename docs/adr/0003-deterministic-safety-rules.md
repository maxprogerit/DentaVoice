# ADR 0003: A deterministic safety rule runs next to the LLM

- Status: accepted
- Date: 2026-11-26

## Context

Emergencies (swelling with pain, uncontrolled bleeding, trauma, fever, breathing or swallowing
problems) and clinical questions must reach a human 100% of the time. A prompt alone is
probabilistic, and the model is the fastest (smallest) one for latency.

## Decision

Per-language regex rules (`agent/languages/<code>.yaml`, `safety_rules`) run on every final caller
utterance: in the simulator before the model, in voice on Vapi `transcript` webhooks. A hit forces
`transfer_to_staff` with a fixed, pre-written line, at most once per call. The prompt still tells
the model to transfer; the rule is a floor, not the only mechanism.

## Consequences

- High-precision patterns only; nuance stays with the model. Tests cover positives and routine
  negatives in all three languages.
- Voice: the forced transfer happens a moment after the utterance (webhook + control URL), so the
  model may start speaking first; the control command interrupts it.
- Adding a language means adding its rules; no code change.
