# ADR 0004: Envelope encryption per clinic + Postgres RLS

- Status: accepted
- Date: 2026-11-26

## Decision

- PHI columns (`*_enc`) hold AES-256-GCM ciphertext; each clinic has its own data key, stored wrapped
  by a KEK (local key in dev, AWS KMS in the prod design). AAD = clinic id + column, so ciphertext
  copied across clinics or columns does not decrypt.
- Exact-match lookups (find an appointment by phone) use a per-clinic HMAC blind index.
- Every tenant table has `clinic_id` and a Row Level Security policy keyed on
  `current_setting('app.clinic_id')`, set per transaction. The app connects as a non-owner role
  without BYPASSRLS; pre-tenant lookups (login, phone → clinic) go through SECURITY DEFINER
  functions that return ids only.

## Consequences

- Free-text search over transcripts is an in-memory scan of a bounded, filtered window (POST body,
  never the URL). Acceptable at clinic scale; a search index would need its own PHI design.
- A bug in a query cannot leak another clinic's rows: Postgres returns nothing (tested).
