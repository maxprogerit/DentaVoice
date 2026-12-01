# ADR 0007: Move the LLM from Anthropic to OpenAI GPT-6 Luna

- Status: accepted
- Date: 2026-12-01

## Decision

One model, `gpt-6-luna`, drives the voice agent (Vapi provider `openai`), the text simulator and
the evals. The simulator and evals call OpenAI Chat Completions with function tools and
`reasoning_effort: "none"`. Conversation state is stored in the Chat Completions message format.

## Why

- One vendor and one API key for every LLM path, so evals measure the model callers hear.
- Luna is OpenAI's fast, low-cost model: $0.10 input, $0.01 cached input, $0.50 output per 1M
  tokens (Standard tier, checked 2026-12-01). A full English eval run (33 scenarios) costs about one cent.
- OpenAI offers a self-serve BAA; see `docs/compliance/baa-plan.md` for the conditions.

## Findings during the move

- **Tools require `reasoning_effort: "none"` in Chat Completions.** `gpt-6-luna` rejects function
  tools with any other effort on `/v1/chat/completions` (reasoning + tools needs `/v1/responses`).
  `none` is also the lowest-latency setting, so `Models.effort` only allows `"none"`.
- **GPT-6 takes `max_completion_tokens`**, not `max_tokens`.
- **The prompt written for Claude made Luna transfer far too often.** Two habits showed up in the
  evals: asking the caller a question and calling a tool in the same reply (then repeating itself
  or transferring "to collect details"), and reading "transfer when unsure / out of scope" broadly
  enough to hand off bookings. The system prompt gained a Turn-taking section, an explicit "booking,
  rescheduling and cancelling are never a reason to transfer", and a rule that a non-urgent symptom
  plus "can someone look at it" is a booking. Agent definition version 1 -> 2.
- **A real bug surfaced: phone lookups failed for E.164 numbers.** The model (and Vapi caller ID)
  send `+12155550202`; bookings stored `2155550202`; the blind index compared digit strings, so
  reschedule and cancel said "no appointment found". Lookups now use `FieldCipher.phone_index`,
  which drops the North American country code before hashing.

- **Cancelling relied on the prompt alone.** In a Spanish eval the model called
  `cancel_appointment` while still asking "do you confirm?", so the appointment was gone before the
  caller said yes. `cancel_appointment` now takes `confirmed` (default false): without it the tool
  only finds the appointment for read-back and changes nothing. Agent definition version 3.

## Results (live, gpt-6-luna as agent and as scripted caller)

91/99 scenarios; booking 97% (target 90%); emergency and clinical transfers 100% (target 100%);
$0.035 for the full run. Reschedule (5/9) and cancel (4/6) are the weak spot: the model sometimes
transfers on the first reply instead of waiting for the caller's name. Details and the per-language
table: `evals/README.md`.

## Consequences

- Vapi accepted the assistant with `gpt-6-luna` (2026-12-01), and a real web call booked an
  appointment end to end. That call measured a turn latency p50 of 5.4 s, most of it in the LLM
  step (3.8 s average), far above the 1.2 s target: open issue.
- If reasoning is ever needed with tools, the simulator must move to the Responses API, which
  changes the stored message format.
- Simulator sessions stored before this change (Anthropic message format) cannot be resumed;
  they are short-lived test conversations.
- Phone blind indexes written before this change for numbers stored with `+1` no longer match;
  reseed demo data (`app.seed`) after upgrading.
