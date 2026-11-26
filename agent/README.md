# agent/

Single source of truth for the voice agent. Used by the Vapi sync script, the text simulator
and the eval harness, so all three behave the same.

Planned layout (filled in Phase 1):

```
agent/
  prompts/      system prompt templates
  tools/        tool JSON schemas (get_clinic_info, check_availability, book_appointment, ...)
  languages/    per-language greetings, disclosures, recording notice
  clinics/      per-clinic variables and overrides
```
