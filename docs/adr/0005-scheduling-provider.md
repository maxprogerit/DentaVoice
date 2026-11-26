# ADR 0005: Our DB is the booking source of truth; calendars behind one interface

- Status: accepted
- Date: 2026-11-26

## Decision

`SchedulingProvider` (busy / create / update / cancel) with three implementations: Google Calendar
(REST + per-clinic OAuth refresh token), Open Dental (remote API), in-memory (tests, evals, demo
clinics without a calendar). Bookings are written to Postgres first, inside a transaction that
(1) relies on an EXCLUDE constraint over `tstzrange` per clinic/practitioner and (2) re-reads the
external calendar's busy time for that exact interval before creating the external event.
External creates are idempotent (Google: client-supplied event id; Open Dental: marker in Note)
and compensated (cancelled) if the DB transaction fails afterwards.

## Consequences

- No double booking even with concurrent calls (tested with two racing transactions).
- Open Dental's remote API is throttled (~1 req/s); the provider caches each day's appointments
  briefly. Busy practices should use Open Dental's Local API / API Service.
