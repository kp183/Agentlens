# AgentLens project memory

## 2026-12-16 — Failure intelligence core

- Added deterministic failure categories in the SDK and API (`packages/python-sdk/agentlens/failure.py`, `apps/api/app/services/failure_analysis.py`). Keep the matching enum values aligned; the backend image is built from `apps/api` and cannot import the SDK package without an explicit install.
- Added `stopped` status across the SDK, ingest/response schemas, ORM constraints, trace aggregation, and dashboard. Migration `002_stopped_status.py` updates both database check constraints; downgrade maps existing `stopped` records to `error` before restoring old constraints.
- Added tenant-scoped `GET /v1/traces/{trace_id}/failure-analysis`. Repeat thresholds default to three identical calls and two sequence cycles; deterministic HTTP/error evidence and repeated tool arguments drive analysis, with `UNKNOWN` as the fallback.
- Repo baseline on 2026-12-16: SDK 33 passed. API initial run could not load config until `DATABASE_URL` was supplied; with sample URL it reported 51 passed, 5 failed, 3 errors because the local database rejected the supplied password. Dashboard lint initially lacked `next`; `npm ci` exited 1 without a diagnostic. Docker Desktop could not start its service from this session.
- Repository had no `BRAIN.md` before this entry. `fix/pilot-findings` is already merged into `main`.
