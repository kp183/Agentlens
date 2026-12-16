"""Seed a local AgentLens dashboard with timeout, stopped, and no-checkpointing traces.

Uses deterministic UUID5 trace and span IDs so re-running the script is idempotent.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

API_URL = os.getenv("AGENTLENS_DEMO_API_URL", "http://localhost:8000").rstrip("/")
TOKEN = "mock_token_key_dev"  # Accepted only by the local-mode development stack.
SEED_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/kp183/Agentlens/seed-failure-traces")


def stable_id(key: str) -> str:
    return str(uuid.uuid5(SEED_NAMESPACE, key))


def request_json(path: str, payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        f"{API_URL}{path}",
        data=data,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST" if payload is not None else "GET",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def trace_exists(trace_id: str) -> bool:
    try:
        request_json(f"/v1/traces/{trace_id}")
        return True
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise


def wait_for_api() -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            request_json("/health")
            return
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2)
    raise RuntimeError(f"AgentLens API did not become healthy at {API_URL}/health")


def span(
    *, trace_id: str, span_id: str, parent_span_id: str | None, name: str,
    span_type: str, status: str, started_at: datetime, ended_at: datetime,
    **fields,
) -> dict:
    return {
        "id": span_id,
        "trace_id": trace_id,
        "parent_span_id": parent_span_id,
        "name": name,
        "span_type": span_type,
        "status": status,
        "started_at": started_at.isoformat(),
        "ended_at": ended_at.isoformat(),
        "duration_ms": max(0, int((ended_at - started_at).total_seconds() * 1000)),
        **fields,
    }


def ingest_trace(spans: list[dict]) -> None:
    result = request_json("/v1/ingest", {"spans": spans})
    accepted = result.get("data", {}).get("accepted", 0)
    if accepted != len(spans):
        raise RuntimeError(f"Expected {len(spans)} accepted spans; API response was {result}")


def seed_if_absent(trace_id: str, spans: list[dict]) -> bool:
    if trace_exists(trace_id):
        return False
    ingest_trace(spans)
    return True


def build_no_checkpointing_spans(trace_id: str, now: datetime) -> list[dict]:
    """Build a repeated-operations trace simulating restarts without checkpointing."""
    root_id = stable_id("no-checkpointing-v1:root")
    batch_start = now - timedelta(minutes=5)
    cursor = batch_start + timedelta(milliseconds=100)
    child_spans: list[dict] = []
    invoices = (101, 102, 103, 104)
    attempts = 3

    for attempt in range(1, attempts + 1):
        attempt_id = stable_id(f"no-checkpointing-v1:attempt:{attempt}")
        attempt_start = cursor
        for invoice in invoices:
            in_tokens = 120 + (invoice % 4) * 5
            out_tokens = 30 + attempt * 2
            cost_usd = round((in_tokens * 0.15 + out_tokens * 0.60) / 1_000_000, 6)
            call_start = cursor
            call_end = call_start + timedelta(milliseconds=450)
            child_spans.append(
                span(
                    trace_id=trace_id,
                    span_id=stable_id(f"no-checkpointing-v1:attempt:{attempt}:invoice:{invoice}"),
                    parent_span_id=attempt_id,
                    name=f"supplier_submit_invoice_{invoice}",
                    span_type="tool",
                    status="success",
                    started_at=call_start,
                    ended_at=call_end,
                    tool_name="supplier_submit",
                    tool_call_id=f"supplier-submit-{invoice}-attempt-{attempt}",
                    input={"invoice": invoice, "method": "POST", "idempotency_key": f"invoice-{invoice}"},
                    output={"accepted": True, "invoice": invoice},
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    cost_usd=cost_usd,
                )
            )
            cursor = call_end + timedelta(milliseconds=50)

        attempt_end = cursor
        child_spans.append(
            span(
                trace_id=trace_id,
                span_id=attempt_id,
                parent_span_id=root_id,
                name=f"reconcile_attempt_{attempt}_no_checkpoint",
                span_type="agent",
                status="success",
                started_at=attempt_start,
                ended_at=attempt_end,
            )
        )
        cursor = attempt_end + timedelta(milliseconds=250)

    root_span = span(
        trace_id=trace_id,
        span_id=root_id,
        parent_span_id=None,
        name="invoice_batch_no_checkpointing",
        span_type="agent",
        status="error",
        started_at=batch_start,
        ended_at=cursor,
        error_type="CheckpointMissingError",
        error_message="Run restarted from invoice 101 three times without a checkpoint after transient failures",
    )
    return [root_span, *child_spans]


def main() -> None:
    wait_for_api()
    now = datetime.now(timezone.utc)

    timeout_trace = stable_id("timeout-v1:trace")
    timeout_root = stable_id("timeout-v1:root")
    timeout_lookup = stable_id("timeout-v1:lookup")
    timeout_start = now - timedelta(seconds=3)
    timeout_created = seed_if_absent(timeout_trace, [
        span(
            trace_id=timeout_trace,
            span_id=timeout_root,
            parent_span_id=None,
            name="supplier_submit_invoice_412",
            span_type="tool",
            status="error",
            started_at=timeout_start,
            ended_at=now - timedelta(seconds=1),
            tool_name="supplier_submit",
            tool_call_id=f"supplier-submit-{timeout_trace[:8]}",
            input={"invoice": 412, "method": "POST", "idempotency_key": "invoice-412"},
            metadata={"http_status": 504},
            error_type="TimeoutError",
            error_message="Supplier API timed out while submitting invoice 412",
            input_tokens=20,
            output_tokens=5,
            cost_usd=0.000006,
        ),
        span(
            trace_id=timeout_trace,
            span_id=timeout_lookup,
            parent_span_id=timeout_root,
            name="shipment_lookup_invoice_412",
            span_type="tool",
            status="success",
            started_at=timeout_start + timedelta(milliseconds=150),
            ended_at=timeout_start + timedelta(milliseconds=350),
            tool_name="shipment_lookup",
            input={"invoice": 412, "shipment_id": "SHIP-0412"},
            output={"matched": True},
            input_tokens=30,
            output_tokens=8,
            cost_usd=0.00001,
        ),
    ])

    stopped_trace = stable_id("stopped-v1:trace")
    stopped_root = stable_id("stopped-v1:root")
    stopped_lookup = stable_id("stopped-v1:lookup")
    stopped_start = now - timedelta(minutes=2)
    stopped_created = seed_if_absent(stopped_trace, [
        span(
            trace_id=stopped_trace,
            span_id=stopped_root,
            parent_span_id=None,
            name="invoice_reconciliation_guardrail_stop",
            span_type="agent",
            status="stopped",
            started_at=stopped_start,
            ended_at=now - timedelta(minutes=1),
            error_type="GuardrailStop",
            error_message="Reconciliation stopped for human review after a shipment mismatch",
            input_tokens=160,
            output_tokens=24,
            cost_usd=0.00004,
        ),
        span(
            trace_id=stopped_trace,
            span_id=stopped_lookup,
            parent_span_id=stopped_root,
            name="shipment_lookup_invoice_413",
            span_type="tool",
            status="success",
            started_at=stopped_start + timedelta(seconds=10),
            ended_at=stopped_start + timedelta(seconds=11),
            tool_name="shipment_lookup",
            input={"invoice": 413, "shipment_id": "SHIP-0413"},
            output={"matched": False},
        ),
    ])

    repeated_trace = stable_id("no-checkpointing-v1:trace")
    repeated_created = seed_if_absent(
        repeated_trace,
        build_no_checkpointing_spans(repeated_trace, now),
    )

    orgs = request_json("/v1/orgs")
    projects = request_json(f"/v1/projects?org_id={orgs[0]['id']}")
    project_id = projects[0]["id"]
    print("Seeded three failure traces (idempotent re-runs skip existing traces):")
    for label, trace_id, created in (
        ("timeout", timeout_trace, timeout_created),
        ("stopped", stopped_trace, stopped_created),
        ("no_checkpointing", repeated_trace, repeated_created),
    ):
        state = "created" if created else "already present"
        print(f"{label} ({state}): http://localhost:3000/?project_id={project_id}&trace_id={trace_id}")
        print(
            f"{label} Markdown export: "
            f"{API_URL}/v1/traces/{trace_id}/failure-analysis/export?format=markdown"
        )
        print(
            f"{label} JSON export: "
            f"{API_URL}/v1/traces/{trace_id}/failure-analysis/export?format=json"
        )


if __name__ == "__main__":
    main()
