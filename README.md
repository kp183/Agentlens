<div align="center">

# 🔍 AgentLens

### Real-Time Observability & Tracing for AI Agents

**Know why your agents fail. Know how to recover.**

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776AB?style=flat&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.136-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?style=flat&logo=next.js&logoColor=white)](https://nextjs.org)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat&logo=postgresql&logoColor=white)](https://postgresql.org)
[![Redis 7](https://img.shields.io/badge/Redis-7-DC382D?style=flat&logo=redis&logoColor=white)](https://redis.io)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?style=flat&logo=docker&logoColor=white)](https://docker.com)
[![Tests](https://img.shields.io/badge/tests-120%20passed-brightgreen?style=flat)](.)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow?style=flat)](LICENSE)

**Capture trace hierarchies · Analyze nested tool calls · Monitor token costs in real-time**

---

## 👀 See It In Action

**Every LLM call, tool execution, and cost — automatically captured.**

<table>
<tr>
<td width="50%">

**Hierarchical span tree with live timing**

![Span execution timeline](.github/assets/span-tree.png)

</td>
<td width="50%">

**Per-span token counts and cost breakdown**

![LLM span inspector](.github/assets/inspector.png)

</td>
</tr>
</table>

![Trace list view](.github/assets/trace-list.png)

---

[Quick Start](#-quick-start) · [SDK Usage](#-sdk-usage) · [API Reference](#-api-reference) · [Architecture](#-architecture) · [Testing](#-testing--quality)

</div>

---

## ✨ Features

- 🔄 **Real-Time Streaming** — WebSocket-powered live span updates via Redis Pub/Sub
- 🌳 **Hierarchical Trace Trees** — Nested parent-child span relationships with Gantt chart visualization
- 💰 **Automatic Cost Tracking** — Built-in pricing engine for OpenAI & Anthropic models with CometAPI catalog pricing sync utility (`python -m agentlens.pricing_sync`)
- 🔌 **Zero-Config Instrumentation** — Monkey-patch OpenAI, Anthropic, CometAPI gateways, and LangGraph with a single function call
- 🔀 **Trace Diffing** — Side-by-side execution comparison and diff visualization for prompt/model iterations
- 🛠️ **Tool Span Inspector** — Dedicated tool execution details view for input/output payloads and error diagnosis
- 🔐 **Multi-Tenant Security** — Clerk-based authentication, org/project scoping, and tenant-isolated API keys
- ⚡ **Non-Blocking SDK** — Thread-safe daemon worker with background queue for zero-overhead tracing
- 🧪 **120 automated tests (unit, integration, property, smoke)** (81 API, 39 SDK)
- 📊 **Cursor Pagination** — Efficient, production-grade pagination for trace listing endpoints

---

## 🏗 Architecture

AgentLens is built as a production-grade monorepo with three core components:

```
┌─────────────────────────────────────────────────────────────────┐
│                        Developer's Code                         │
│                                                                 │
│   import agentlens as al                                        │
│   al.init(api_key="al_live_...")                                │
│   al.instrument_openai()                                        │
│                                                                 │
│   @al.trace(name="My Agent")                                    │
│   def run():                                                    │
│       client.chat.completions.create(...)                       │
└──────────────────────────┬──────────────────────────────────────┘
                           │  HTTP POST /v1/ingest
                           ▼
┌──────────────────────────────────────────────────────────────────┐
│                     FastAPI Backend (apps/api)                    │
│                                                                  │
│  ┌──────────┐  ┌──────────┐  ┌───────────┐  ┌────────────────┐  │
│  │  Ingest  │  │  Traces  │  │  API Keys │  │   WebSocket    │  │
│  │  Router  │  │  Router  │  │  Router   │  │   /v1/ws/...   │  │
│  └────┬─────┘  └────┬─────┘  └─────┬─────┘  └───────┬────────┘  │
│       │              │              │                │            │
│       ▼              ▼              ▼                ▼            │
│  ┌──────────────────────────────────────────────────────────┐    │
│  │              Service Layer (business logic)              │    │
│  └─────────────────────┬────────────────────────────────────┘    │
│                        │                                         │
│       ┌────────────────┼────────────────┐                        │
│       ▼                ▼                ▼                        │
│  ┌─────────┐     ┌──────────┐    ┌──────────┐                   │
│  │ Postgres│     │  Redis   │    │  Clerk   │                   │
│  │  (data) │     │ (cache/  │    │  (auth)  │                   │
│  │         │     │  pubsub) │    │          │                   │
│  └─────────┘     └──────────┘    └──────────┘                   │
└──────────────────────────────────────────────────────────────────┘
                           │  React Query + WebSocket
                           ▼
┌──────────────────────────────────────────────────────────────────┐
│                  Next.js Dashboard (apps/web)                    │
│                                                                  │
│  ┌──────────────┐  ┌──────────────┐  ┌────────────────────────┐  │
│  │  Trace List  │  │ Gantt Chart  │  │   Span Inspector      │  │
│  │  (filtered)  │  │ (real-time)  │  │   (tokens/cost/IO)    │  │
│  └──────────────┘  └──────────────┘  └────────────────────────┘  │
└──────────────────────────────────────────────────────────────────┘
```

| Component | Stack | Purpose |
|-----------|-------|---------|
| **Backend API** | FastAPI, SQLAlchemy (async), asyncpg, Alembic, Redis | Ingestion pipeline, trace queries, WebSocket streaming, auth |
| **Frontend** | Next.js 15, TypeScript, TailwindCSS, TanStack Query, Clerk | Interactive dashboard with Gantt charts and span inspector |
| **Python SDK** | httpx, structlog, threading | Non-blocking trace capture with auto-instrumentation |

---

## 📁 Project Structure

```
agentlens/
├── docker-compose.yml              # Orchestrates all 4 services
├── docker-compose.demo.yml         # Demo override (runs source from built images)
├── Makefile                         # Developer shortcuts (make dev, make test, etc.)
├── LICENSE                          # MIT license
├── .env.example                     # Template for environment variables
├── .env.local.example               # Zero-setup local dev config (LOCAL_MODE=true)
├── .gitignore
│
├── apps/
│   ├── api/                         # ── FastAPI Backend ──────────────────
│   │   ├── Dockerfile               # Python 3.11-slim container
│   │   ├── pyproject.toml           # Dependencies & tool config (ruff, pytest)
│   │   ├── uv.lock                  # Locked dependency versions for reproducible installs
│   │   ├── .dockerignore            # Excludes .venv, __pycache__, etc. from Docker build context
│   │   ├── alembic.ini              # Alembic migration config
│   │   │
│   │   ├── app/
│   │   │   ├── main.py              # FastAPI app factory, lifespan, router registration
│   │   │   ├── config.py            # Pydantic Settings (DB, Redis, Clerk, rate limits)
│   │   │   ├── database.py          # Async SQLAlchemy engine & session factory
│   │   │   ├── redis_client.py      # Redis async client singleton
│   │   │   ├── exceptions.py        # Custom HTTP exception classes
│   │   │   │
│   │   │   ├── models/              # SQLAlchemy ORM models
│   │   │   │   ├── user.py          #   User (clerk_id, email, name)
│   │   │   │   ├── org.py           #   Organization + OrgMember (RBAC)
│   │   │   │   ├── project.py       #   Project (belongs to org)
│   │   │   │   ├── api_key.py       #   API Key (SHA-256 hashed, revocable)
│   │   │   │   ├── trace.py         #   Trace (aggregated metrics)
│   │   │   │   └── span.py          #   Span (LLM call details, tokens, cost)
│   │   │   │
│   │   │   ├── schemas/             # Pydantic request/response schemas
│   │   │   │   ├── ingest.py        #   IngestRequest, SpanPayload, IngestResponse
│   │   │   │   ├── traces.py        #   TraceList, TraceDetail, SpanTree
│   │   │   │   └── orgs.py          #   OrgCreate, ProjectCreate, APIKeyCreate
│   │   │   │
│   │   │   ├── routers/             # API route handlers
│   │   │   │   ├── health.py        #   GET /health, GET /ready
│   │   │   │   ├── ingest.py        #   POST /v1/ingest (span batch ingestion)
│   │   │   │   ├── traces.py        #   GET /v1/traces, /v1/traces/{id}, /failure-analysis
│   │   │   │   ├── api_keys.py      #   CRUD for API keys
│   │   │   │   ├── orgs.py          #   Org/project management
│   │   │   │   └── ws.py            #   WebSocket /v1/ws/traces/{id}
│   │   │   │
│   │   │   ├── services/            # Business logic layer
│   │   │   │   ├── ingest.py        #   resolve_trace, bulk_insert, publish_spans
│   │   │   │   ├── traces.py        #   Cursor pagination, span tree builder
│   │   │   │   ├── failure_analysis.py # Deterministic failure autopsy & exports
│   │   │   │   └── api_keys.py      #   Key generation (al_live_*), SHA-256 hashing
│   │   │   │
│   │   │   └── middleware/           # Cross-cutting concerns
│   │   │       ├── auth.py          #   Clerk JWT + API key auth, rate limiting
│   │   │       ├── cors.py          #   CORS configuration
│   │   │       └── logging.py       #   Structured JSON logging (structlog)
│   │   │
│   │   ├── migrations/              # Alembic database migrations
│   │   │   ├── env.py
│   │   │   ├── script.py.mako
│   │   │   └── versions/
│   │   │       ├── 001_initial_schema.py
│   │   │       └── 002_stopped_status.py
│   │   │
│   │   ├── scripts/
│   │   │   └── run_test_checks.py   # Isolated test DB migration 002 round-trip + pytest runner
│   │   │
│   │   └── tests/                   # Backend test suite (81 tests)
│   │       ├── conftest.py          # Shared pytest fixtures (mock DB, mock Redis, test client)
│   │       │
│   │       ├── unit/                # (contains __init__.py for pytest discovery)
│   │       │   ├── test_api_keys.py         # Key format, hashing, uniqueness
│   │       │   ├── test_clerk_jwt.py        # Issuer validation, JWKS caching, rotation
│   │       │   ├── test_failure_analysis.py # Failure classification, idempotency, exports
│   │       │   ├── test_ingest.py           # Batch limits, payload size limits, rate limiting
│   │       │   └── test_traces.py           # Cursor encoding, auth, tenant isolation
│   │       ├── integration/         # (contains __init__.py for pytest discovery)
│   │       │   └── test_integration.py  # Full ingest→query roundtrip
│   │       ├── property/            # (contains __init__.py for pytest discovery)
│   │       │   ├── test_auth_properties.py       # JWT/key format invariants
│   │       │   ├── test_ingest_properties.py     # Batch count, idempotency
│   │       │   ├── test_query_properties.py      # Pagination, tenant isolation
│   │       │   └── test_serialization_props.py   # Span payload round-trip
│   │       └── smoke/               # (contains __init__.py for pytest discovery)
│   │           └── test_schema.py       # Table existence, index verification
│   │
│   └── web/                         # ── Next.js Frontend ─────────────────
│       ├── Dockerfile               # Node 20-slim container
│       ├── .dockerignore            # Excludes host node_modules and .next from build context
│       ├── package.json             # Dependencies (clerk, tanstack-query, etc.)
│       ├── tsconfig.json
│       ├── next.config.ts
│       ├── middleware.ts            # Clerk auth middleware for route protection
│       │
│       ├── lib/
│       │   ├── api.ts               # Typed API client (traces, failure autopsy, exports)
│       │   ├── auth.tsx             # Clerk / local-mode auth wrapper
│       │   └── span-utils.ts        # Duration & Gantt timing helpers
│       │
│       └── app/                     # Next.js App Router pages
│           ├── layout.tsx           #   Root layout (ClerkProvider + Providers)
│           ├── page.tsx             #   Landing / redirect page
│           ├── globals.css          #   Global styles
│           ├── providers.tsx        #   React Query + Devtools provider
│           ├── dashboard/
│           │   ├── page.tsx         #   Main dashboard route
│           │   └── DashboardClient.tsx # Traces, Gantt timeline, inspector, failure autopsy
│           ├── onboarding/
│           │   └── page.tsx         #   Org + project creation flow
│           ├── sign-in/
│           │   └── [[...sign-in]]/page.tsx
│           └── sign-up/
│               └── [[...sign-up]]/page.tsx
│
├── docs/
│   ├── production-setup.md          # Clerk setup + multi-tenant production deployment guide
│   └── cometapi-integration/
│       └── cometapi-integration-writeup.md
│
├── examples/                        # ── Demos & Seed Scripts ─────────────
│   ├── cometapi_agentlens_demo.py   # Multi-provider CometAPI fallback demo
│   ├── offline_demo.py              # Zero-key simulated offline trace demo
│   ├── pathlayer_demo.py            # Durable Pathlayer scope importer demo
│   ├── seed_failure_traces.py       # Seeds timeout, stopped, and no-checkpointing traces
│   └── long_running_recovery/
│       └── run_demo.py              # LangGraph checkpointing vs restart recovery simulation
│
└── packages/
    └── python-sdk/                  # ── AgentLens Python SDK ─────────────
        ├── pyproject.toml           # Package metadata & dependencies
        ├── README.md                # SDK-specific documentation
        │
        ├── agentlens/
        │   ├── __init__.py          # Public API: init(), trace(), flush(), instrument_*()
        │   ├── client.py            # HTTP client + background queue worker
        │   ├── context.py           # contextvars for trace_id / span_id propagation
        │   ├── decorators.py        # @al.trace(), al.span(), Span.set_status()
        │   ├── failure.py           # Shared failure categories & side-effect helpers
        │   ├── pricing.py           # Cost lookup tables (OpenAI, Anthropic models)
        │   ├── pricing_sync.py      # CometAPI catalog pricing sync utility
        │   ├── importers/
        │   │   └── pathlayer.py     # Durable Pathlayer SQLite scope importer
        │   └── instruments/
        │       ├── openai.py        #   Monkey-patch for openai.ChatCompletions
        │       ├── anthropic.py     #   Monkey-patch for anthropic.Messages
        │       └── langgraph.py     #   Callback handler for LangGraph runs
        │
        └── tests/                   # SDK test suite (39 tests)
            ├── unit/
            │   ├── test_failure_helpers.py
            │   ├── test_langgraph.py
            │   ├── test_long_running_recovery_demo.py
            │   ├── test_openai_provider.py
            │   ├── test_pathlayer_importer.py
            │   ├── test_pricing_sync.py
            │   ├── test_queue.py        # Queue worker, flush, thread safety
            │   ├── test_redaction.py    # Configurable prompt/completion capture & redaction
            │   ├── test_silent_tracing_warning.py
            │   └── test_span_status.py
            └── property/
                ├── test_pricing_properties.py   # Cost calculation invariants
                └── test_sdk_properties.py       # Payload structure invariants
```

---

## 🚀 Quick Start

> [!IMPORTANT]
> **Prerequisites & Port Availability:**
> Ensure host ports `3000` (Web Dashboard), `8000` (FastAPI), `5432` (PostgreSQL), and `6379` (Redis) are free before running Docker Compose:
> - **PowerShell:** `Get-NetTCPConnection -LocalPort 3000, 8000, 5432, 6379`
> - **Bash:** `lsof -i :3000,8000,5432,6379`

```bash
git clone https://github.com/kp183/agentlens.git
cd agentlens
cp .env.local.example .env   # works immediately, no accounts needed
docker compose up --build
# Dashboard at http://localhost:3000
```

```bash
pip install agentlens-py openai
```

> [!NOTE]
> Note that the package is installed via `agentlens-py`, but the Python import name remains `import agentlens as al`. Install your model provider package (such as `openai`, `anthropic`, or `langgraph`) alongside `agentlens-py`.
>
> The live example below requires an active `OPENAI_API_KEY` environment variable (`export OPENAI_API_KEY="your-key"` or `$env:OPENAI_API_KEY="your-key"`). No OpenAI key? Run the simulated offline demo: `python examples/offline_demo.py`.

```python
import agentlens as al
import openai

# 1. Initialize SDK & instrument provider
al.init(api_key="local-dev-key", base_url="http://localhost:8000")
al.instrument_openai()

client = openai.OpenAI()

# 2. Execute an LLM call inside a traced context
@al.trace(name="Quickstart Run")
def main():
    return client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Hello AgentLens!"}],
    )

response = main()
al.flush()

# Your trace appears live at http://localhost:3000
```

No API key? Run the offline demo: `python examples/offline_demo.py`.

For production deployment and multi-tenant authentication using Clerk, see [docs/production-setup.md](docs/production-setup.md).

### Import a Pathlayer run

Install the optional importer extra and start the local AgentLens stack:

```bash
pip install -e 'packages/python-sdk[pathlayer]'
docker compose up --build
python examples/pathlayer_demo.py
```

The demo writes Pathlayer's durable scope to `.pathlayer/state.db`, then reads it after the run with `SQLiteStateStore.read_scope()` and imports it as one AgentLens trace. Set `PATHLAYER_STATE_DB` or `PATHLAYER_SCOPE_ID` to choose a different database path or scope. The generated IDs are stable for that scope, so importing it again does not create another trace or duplicate spans. Configure `AGENTLENS_API_KEY` and `AGENTLENS_BASE_URL` for a non-local AgentLens backend. Pathlayer stores tool arguments and results in its local database; protect that file with the same care as trace data.

### Long-running recovery simulation

Install the optional LangGraph extra, then run the deterministic simulation from the repository root:

```bash
pip install -e 'packages/python-sdk[langgraph]'
make recovery-demo
```

The equivalent direct command is `python examples/long_running_recovery/run_demo.py`. It reconciles 600 fake invoices, times out the fake supplier POST at invoice 412 once, then compares (A) a full restart, (B) LangGraph in-memory checkpoint resume, and (C) checkpoint resume with AgentLens diagnosis. Set `INVOICE_COUNT`, `FAIL_INVOICE`, and `RECOVERY_SEED`, or pass `--count`, `--fail-invoice`, and `--seed`; for example, `python examples/long_running_recovery/run_demo.py --count 12 --fail-invoice 7 --seed 17`.

The report is generated from each run in `examples/long_running_recovery/results/results.md` and `results.json`. Wall time, completed invoices, supplier operation counts, and duplicate operations are measured during that execution. The fake model uses a deterministic simulated budget of 20 input and 5 output tokens per invoice, with cost calculated by AgentLens's `gpt-4o-mini` pricing helper; these are not real model usage or billed costs. The timeout is an ambiguous POST side effect, so the diagnosis asks for human review and warns that idempotency must be verified. AgentLens diagnoses and quantifies the failure; it does not perform recovery.

### Seed dashboard examples

To open real timeout, stopped, and repeated-operations (`no_checkpointing`) traces in the local dashboard, use PowerShell from the repository root. This demo override runs source from the images, while the default `docker-compose.yml` keeps API and web bind mounts with hot reload. The alternate host port avoids conflicts with a local PostgreSQL installation:

```powershell
$env:POSTGRES_HOST_PORT = "5433"
docker compose -f docker-compose.yml -f docker-compose.demo.yml -p agentlens-dashboard up --build -d
python examples/seed_failure_traces.py
```

The seed script waits for `/health`, writes all three traces through `/v1/ingest` using local-mode auth and deterministic UUID5 IDs (so re-runs are idempotent and skip traces that are already present), then prints dashboard deep links plus Markdown and JSON export URLs for each trace. Open the timeout URL to inspect its `TIMEOUT` diagnosis and idempotency-key guidance; open the stopped URL to inspect its guardrail stop report; open the `no_checkpointing` URL to inspect repeated-operation waste computed from the looped spans. Stop the isolated stack with `docker compose -f docker-compose.yml -f docker-compose.demo.yml -p agentlens-dashboard down`.

See [CometAPI integration write-up](docs/cometapi-integration/cometapi-integration-writeup.md) for a real end-to-end example with multi-provider fallback and cost tracking.

---

## 📦 SDK Usage

### Installation

```bash
pip install agentlens-py
```

> [!NOTE]
> Note that the package is installed via `agentlens-py`, but the Python import name remains `import agentlens as al`.

### Basic Example

```python
import agentlens as al
import openai

# 1. Initialize with your API key
al.init(
    api_key="al_live_YOUR_API_KEY",
    base_url="http://localhost:8000"  # optional, for local dev
)

# 2. Auto-instrument LLM clients (one line each)
al.instrument_openai()
al.instrument_anthropic()  # if using Anthropic

# 3. Wrap your agent logic with @al.trace()
@al.trace(name="Customer Support Agent")
def handle_ticket(issue: str):
    client = openai.OpenAI()

    @al.trace(name="Classify Intent")
    def classify():
        return client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": f"Classify: {issue}"}]
        )

    @al.trace(name="Generate Response")
    def respond(intent):
        return client.chat.completions.create(
            model="gpt-4o",
            messages=[{"role": "user", "content": f"Respond to {intent}"}]
        )

    intent = classify()
    response = respond(intent)
    return response

# 4. Run and flush
handle_ticket("I can't access my account")
al.flush()  # Ensure all spans are sent before exit
```

### What Gets Captured Automatically

By default, AgentLens records prompts, completions, operational metrics, and error diagnostics to facilitate observability and debugging.

| Field | Description | Default Behavior |
|-------|-------------|------------------|
| `id` / `span_id` | Unique UUID identifier for each operation span | Always generated |
| `trace_id` | UUID linking related spans into a single execution tree | Inherited or generated |
| `parent_span_id` | UUID linking child spans to parent steps | Assigned via context hierarchy |
| `name` | Human-readable name of the span or function | Function name or custom label |
| `span_type` | Span category: `llm`, `tool`, `agent`, or `custom` | Inferred from provider or decorator |
| `model` | LLM model identifier (e.g., `gpt-4o-mini`, `claude-3-5-sonnet`) | Extracted from API request |
| `provider` | Resolved LLM provider or gateway (e.g. `openai`, `cometapi`) | Auto-resolved from client `base_url` |
| `started_at` / `ended_at` | RFC 3339 timestamps for start and completion | Measured automatically |
| `duration_ms` | Wall-clock execution time in milliseconds | Computed automatically |
| `input_tokens` / `output_tokens` | Token usage from API response | Extracted from provider response |
| `cost_usd` | Estimated USD cost calculated from pricing tables | Computed from token counts |
| `input` | Prompt messages, input arguments, or user queries | **Captured by default** (configurable) |
| `output` | Generated completion texts, tool outputs, or return values | **Captured by default** (configurable) |
| `status` | Operation outcome: `running`, `success`, `error`, or deliberate `stopped` | Set automatically |
| `error_type` / `error_message` / `error_stack` | Exception diagnostics when an operation fails | Captured on exceptions |

> [!IMPORTANT]
> **API Key Safety:** Your AgentLens project API key is transmitted exclusively in the HTTP `Authorization: Bearer <key>` request header. Model provider keys (e.g. `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`) are **never** captured, stored, or transmitted.

### Configuring Privacy, Capture & Redaction

You can selectively opt out of prompt or completion collection or automatically mask sensitive fields:

```python
import agentlens as al

# Initialize with prompt/completion capture disabled or custom redaction
al.init(
    api_key="al_live_YOUR_API_KEY",
    capture_prompts=False,       # Set to False to omit prompt messages entirely
    capture_completions=False,   # Set to False to omit LLM outputs entirely
    redact_fields=["password", "secret", "token", "ssn", "api_key"],  # Mask as [REDACTED]
    # Optional custom redaction function: (field_name, field_value) -> sanitized_value
    redact_fn=lambda key, val: "[FILTERED]" if "ssn" in key.lower() else val,
)
```

You can also control capture and redaction without code changes using environment variables:
```bash
export AGENTLENS_CAPTURE_PROMPTS=false
export AGENTLENS_CAPTURE_COMPLETIONS=false
export AGENTLENS_REDACT_FIELDS="password,token,secret,ssn"
```

For complete details on data transmission and sanitization guarantees, see [Privacy, Redaction & Data Transmission](packages/python-sdk/README.md#privacy-redaction--data-transmission).

---

## 🔌 API Reference

### Ingestion

### Failure analysis

`GET /v1/traces/{trace_id}/failure-analysis` returns a deterministic report for failed or stopped traces. The response includes `category`, `root_cause_span_id`, `evidence_span_ids`, `last_successful_span_id`, token and cost totals, repeated-operation counts, and elapsed time. It returns `data: null` when there is no failure evidence. The endpoint uses the same Clerk authentication and project access checks as trace detail.

The report also includes named root-cause and last-successful spans (`root_cause_span_name`, `last_successful_span_name`, and `name (\`id\`)` formatting in Markdown), human-readable evidence, `time_lost_ms`, side-effect risk, `idempotency_key_present` (JSON and Markdown), and a suggested action with a reason. `GET /v1/traces/{trace_id}/failure-analysis/export?format=markdown` downloads an incident report; `format=json` downloads the structured report. A tool call that may have changed external state leads to `HUMAN_REVIEW`: if a non-empty idempotency key is present in the tool arguments (case-insensitive, top-level or nested one level), the guidance notes that retrying with the same idempotency key is likely safe if the supplier honors idempotency keys after verifying the outcome; otherwise it keeps the conservative idempotency check warning.

Categories are `TIMEOUT`, `RATE_LIMIT`, `INVALID_TOOL_ARGS`, `MODEL_ERROR`, `LOOP_DETECTED`, `REPEATED_TOOL_CALL`, `EXTERNAL_DEPENDENCY`, `STOPPED`, and `UNKNOWN`. Unknown evidence stays `UNKNOWN` rather than relying on a model guess. Tool repetition detection defaults to three identical calls (`FAILURE_REPEAT_THRESHOLD`); sequence-cycle detection defaults to two cycles (`FAILURE_CYCLE_REPEAT_THRESHOLD`).

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `POST` | `/v1/ingest` | API Key (`Bearer al_live_...`) | Batch ingest up to 500 spans |

### Traces & Spans

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `GET` | `/v1/traces` | Clerk JWT | List traces with cursor pagination & filters |
| `GET` | `/v1/traces/{id}` | Clerk JWT | Get trace detail with aggregated metrics |
| `GET` | `/v1/traces/{id}/spans` | Clerk JWT | Get hierarchical span tree |

### Real-Time Streaming

| Protocol | Endpoint | Auth | Description |
|----------|----------|------|-------------|
| `WebSocket` | `/v1/ws/traces/{id}` | JWT or API Key (sent as first message) | Live span streaming via Redis Pub/Sub |

**Connecting:**
```javascript
const ws = new WebSocket(`ws://localhost:8000/v1/ws/traces/${traceId}`)
ws.onopen = () => {
  // Send auth token as the first message — never in the URL
  ws.send(JSON.stringify({ token: yourJwtOrApiKey }))
}
ws.onmessage = (event) => {
  const { type, data } = JSON.parse(event.data)
  // type is "span" or "trace_ended"
}
```

### Organization & Project Management

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `POST` | `/v1/orgs` | Clerk JWT | Create organization |
| `GET` | `/v1/orgs` | Clerk JWT | List user's organizations |
| `POST` | `/v1/projects` | Clerk JWT | Create project (body: `{"org_id": "...", "name": "...", "slug": "..."}`) |
| `GET` | `/v1/projects` | Clerk JWT | List projects (query: `?org_id={org_id}`) |

### API Key Management

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `POST` | `/v1/api-keys` | Clerk JWT | Generate new API key (body: `{"project_id": "...", "name": "..."}`) |
| `GET` | `/v1/api-keys` | Clerk JWT | List keys (query: `?project_id={project_id}`, prefix only) |
| `DELETE` | `/v1/api-keys/{id}` | Clerk JWT | Revoke a key |

### Health

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `GET` | `/health` | None | Basic liveness check |
| `GET` | `/ready` | None | Database + Redis connectivity |

All responses follow the envelope format: `{"data": ..., "meta": {...}}`

---

## 🧪 Testing & Quality

The API and SDK suites cover unit, integration, property, and schema checks.

### Run the complete API suite with its isolated test database

From the repository root, run:

```bash
docker compose --profile test run --build --rm api-test
```

Compose starts disposable PostgreSQL and Redis test services, validates migration 002 against pre-existing trace and span rows, then runs the full API suite. The test database uses `agentlens_test` credentials on the internal Compose network and does not share the development database volume. Re-running the command resets only that dedicated test database.

```bash
# Run everything
docker compose exec api pytest -v

# Run specific test categories
docker compose exec api pytest tests/unit/ -v          # Unit tests
docker compose exec api pytest tests/integration/ -v   # Integration tests
docker compose exec api pytest tests/property/ -v      # Property-based tests
docker compose exec api pytest tests/smoke/ -v          # Schema verification
```

| Category | Tests | What's Covered |
|----------|-------|----------------|
| **Unit** | 58 | API key format/hashing, Clerk JWT & key rotation, failure autopsy/exports, payload size limits, cursor encoding |
| **Integration** | 3 | Full ingest → query roundtrip, API key lifecycle |
| **Property** | 16 | Format invariants, batch counting, tenant isolation, serialization (Hypothesis) |
| **Smoke** | 4 | Table existence, index verification, GIN index type, partial index validation |

### Using Make shortcuts

```bash
make test    # Run all tests (API + SDK)
make lint    # Run ruff linter and format checks
make dev     # Start all services with hot reload
make logs    # Follow logs from all services
make db-shell  # Open psql shell in Postgres container
```

---

## 🔒 Security Model

- **API Keys**: Generated with `secrets.token_urlsafe(32)`, SHA-256 hashed before storage, prefixed with `al_live_`
- **Authentication**: Dual-path — Clerk JWTs for dashboard users in production (API keys always required for SDK ingestion regardless of mode). For local development, set LOCAL_MODE=true to bypass Clerk entirely with a zero-config dev user — see Quick Start.
- **Tenant Isolation**: Every query enforces `project_id` scoping; cross-org access returns `403`
- **Rate Limiting**: Redis-backed sliding window, configurable per-key (default: 1000 req/min)
- **Key Revocation**: Instant revocation with Redis cache invalidation (300s TTL)
- **CORS**: Explicit allowlist, no wildcards

---

## 🛠 Development Commands

```bash
# Start development environment
docker compose up --build

# Run database migrations
docker compose exec api alembic upgrade head

# Create a new migration
docker compose exec api alembic revision --autogenerate -m "description"

# Open database shell
docker compose exec postgres psql -U agentlens -d agentlens

# Install SDK in API container (for running test scripts)
docker compose exec api pip install -e /sdk
docker compose exec api pip install openai  # for mock tests
```

---

## 📄 License

MIT

---

<div align="center">

Built with ❤️ using FastAPI, Next.js, and PostgreSQLVRG7YF
</div>

