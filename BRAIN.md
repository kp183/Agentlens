# AgentLens project memory

## 2026-12-16 — Failure intelligence core

- Added deterministic failure categories in the SDK and API (`packages/python-sdk/agentlens/failure.py`, `apps/api/app/services/failure_analysis.py`). Keep the matching enum values aligned; the backend image is built from `apps/api` and cannot import the SDK package without an explicit install.
- Added `stopped` status across the SDK, ingest/response schemas, ORM constraints, trace aggregation, and dashboard. Migration `002_stopped_status.py` updates both database check constraints; downgrade maps existing `stopped` records to `error` before restoring old constraints.
- Added tenant-scoped `GET /v1/traces/{trace_id}/failure-analysis`. Repeat thresholds default to three identical calls and two sequence cycles; deterministic HTTP/error evidence and repeated tool arguments drive analysis, with `UNKNOWN` as the fallback.
- Repo baseline on 2026-12-16: SDK 33 passed. API initial run could not load config until `DATABASE_URL` was supplied; with sample URL it reported 51 passed, 5 failed, 3 errors because the local database rejected the supplied password. Dashboard lint initially lacked `next`; `npm ci` exited 1 without a diagnostic. Docker Desktop could not start its service from this session.
- Repository had no `BRAIN.md` before this entry. `fix/pilot-findings` is already merged into `main`.

## 2026-12-16 — Pathlayer scope importer

- Pathlayer 0.1.x exposes `SQLiteStateStore(path).read_scope(state_key)` and immutable ordered ticks with `event_id`, event timestamps, decisions, signals, and event payloads. The importer uses that read API after the run; it does not wrap individual calls.
- `agentlens.importers.pathlayer.import_pathlayer_state` creates stable UUID5 trace/span ids from the state key and event IDs/tick indices. Re-imports are idempotent with AgentLens ingestion's existing span-ID conflict behavior.
- Pathlayer is an optional `pathlayer` extra (also installed in the SDK dev extra for the fixture-based importer tests); it is not an SDK runtime dependency.
- The demo now persists one durable Pathlayer scope and imports it after the run. Pathlayer state includes raw tool args/results and should be protected like trace data.

## 2026-12-16 — Failure autopsy panel

- The trace autopsy now includes named root-cause/last-success spans, evidence descriptions, wasted time/cost/tokens, and a conservative suggested action. Unknown tool operations are treated as potentially side-effecting; retry guidance is withheld until idempotency is checked.
- Added JSON and Markdown export routes using the same tenant-scoped trace authorization as detail endpoints. The dashboard panel supports system light/dark variants, loading/empty/error states, and clicking evidence to scroll to the matching span.
- Theme inspection found the dashboard root currently forces `className="dark"`; the panel has both light and dark utility styles, but the app does not currently expose a light-theme switch.

## 2026-12-16 — Long-running recovery simulation

- Added `examples/long_running_recovery/run_demo.py`: each invoice is one LangGraph node, with an optional in-memory checkpointer. A deterministic fake supplier POST has one ambiguous timeout at the configured invoice; checkpointed runs reuse the same thread and resume from the failed invoice.
- All three configurations emit AgentLens SDK spans into an in-process capture sink, so the demo runs without an AgentLens server, API key, real LLM, or network call. The diagnosis uses the SDK's deterministic failure helpers and flags the POST as a possible side effect.
- Operation count and wall time are measured on each actual run. Token counts are simulated as 20 input + 5 output per invoice; the cost uses `calculate_cost("gpt-4o-mini", ...)` and is labeled as simulated in output/docs. Output Markdown and JSON are generated, never checked in as benchmark facts.
- LangGraph was added to the SDK dev extra for the small-N regression test and remains an optional `langgraph` runtime extra. Run the example with `pip install -e 'packages/python-sdk[langgraph]'` then `make recovery-demo`; override inputs with `INVOICE_COUNT`, `FAIL_INVOICE`, `RECOVERY_SEED` or CLI flags.

## 2026-12-16 — Isolated API test database

- Compose development credentials are `agentlens` / `agentlens` / `agentlens`; the previous host test command accidentally connected to an unrelated local PostgreSQL service on port 5432. `.env.example` points at the Compose hostname `postgres`.
- Added profile-only `postgres-test`, `redis-test`, and `api-test` services. `docker compose --profile test run --build --rm api-test` starts an isolated test database and runs `scripts/run_test_checks.py`; it never targets the development database.
- The runner resets only `agentlens_test`, creates legacy trace/span rows at migration 001, tests 002 upgrade/downgrade/upgrade and stopped-to-error downgrade behavior, cleans fixture rows, then runs pytest.
- Added an endpoint test proving a user from tenant A receives 403 for tenant B's failure-analysis report. README and Makefile document the single command.
- The tenant test checks the error envelope contains no `data`, exposes no diagnosis category, and performs no span query after membership denial.
- Development startup migrations now use FastAPI lifespan instead of deprecated `on_event`; the test fixture installs an empty lifespan so tests keep startup side effects disabled. API test dependencies install Starlette's preferred `httpx2` client.
- Added `examples/seed_failure_traces.py` and a documented PowerShell flow for a timeout POST trace with a prior success and a stopped guardrail trace. `POSTGRES_HOST_PORT` is configurable to avoid a local port 5432 collision.
- The web Docker build now excludes host `node_modules`/`.next` via `.dockerignore` and uses `npm ci` from the committed lockfile; the prior build copied a 137 MB Windows dependency tree and ran unlocked `npm install` in Linux.

## 2026-12-16 — Failure autopsy polish

- Restyled the Failure autopsy panel in `apps/web/app/dashboard/DashboardClient.tsx` with direct dark-theme Tailwind classes matching neighboring trace-view panels (`slate-900/30` / `slate-950/60`) and removed `max-h-64` and `overflow-y-auto` so the full panel and Suggested action box render without an inner scrollbar. Tailwind v4 `dark:` variants default to `prefers-color-scheme: dark` unless configured otherwise, which previously caused light-mode styling to render on Windows despite `<html className="dark">`.
- Added additive `root_cause_span_name` and `last_successful_span_name` fields in `apps/api/app/services/failure_analysis.py` (and optional fields in `apps/web/lib/api.ts`) while keeping existing JSON keys unchanged. Updated `failure_report_markdown` to display `name (`id`)` for both Root cause and Last successful span (`none` when absent).
- Added deterministic `_has_idempotency_key` detection in `failure_analysis.py` (case-insensitive key matching at top level or nested one level in tool `input`, requiring non-empty values) and exposed `idempotency_key_present` in JSON and Markdown exports. Side-effecting tool failures with a key keep `HUMAN_REVIEW` with safe-retry-with-same-key guidance; absent/empty keys keep the conservative warning.
- Extended `examples/seed_failure_traces.py` with an idempotent UUID5-keyed `invoice_batch_no_checkpointing` trace (3 uncheckpointed attempts over 4 invoices) so `analyze_failure` computes non-zero `wasted_tokens`, `wasted_cost_usd`, `time_lost_ms`, and `repeated_operations` from the generated spans, and printed dashboard + Markdown/JSON export URLs for all three traces.
- Verification environment notes on `G:\Agentlens`: Docker Desktop service (`com.docker.service`) is stopped and cannot be started from this non-admin session, blocking `docker compose --profile test run --build --rm api-test` and the live `docker compose` demo stack / browser screenshots. Drive `G:` is formatted as FAT32, causing `next build` (both webpack and Turbopack page-data tracing) to fail with `EISDIR: illegal operation on a directory, readlink` inside `node_modules`, even though `npx tsc --noEmit`, `npm run lint`, and Turbopack compilation succeed. API unit tests (58 passed, including tenant-isolation checks) and SDK tests (39 passed) ran locally with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`.
