# evals/

Eval harness (Phase 4): an LLM plays scripted callers against the real agent definition and
the real tool backend in text mode. Produces a results table and pass/fail for CI.

Runs on a cheap model by default; a flag switches to the production model. Each run prints an
estimated cost.
