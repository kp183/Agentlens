"""Seed a local AgentLens dashboard with timeout and stopped traces."""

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


def main() -> None:
    wait_for_api()
    now = datetime.now(timezone.utc)

    timeout_trace = str(uuid.uuid4())
    timeout_root = str(uuid.uuid4())
    timeout_lookup = str(uuid.uuid4())
    timeout_start = now - timedelta(seconds=3)
    ingest_trace([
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

    stopped_trace = str(uuid.uuid4())
    stopped_root = str(uuid.uuid4())
    stopped_lookup = str(uuid.uuid4())
    stopped_start = now - timedelta(minutes=2)
    ingest_trace([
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

    orgs = request_json("/v1/orgs")
    projects = request_json(f"/v1/projects?org_id={orgs[0]['id']}")
    project_id = projects[0]["id"]
    print("Seeded two traces. Open either dashboard URL:")
    for label, trace_id in (("timeout", timeout_trace), ("stopped", stopped_trace)):
        print(f"{label}: http://localhost:3000/?project_id={project_id}&trace_id={trace_id}")
        print(
            f"{label} Markdown export: "
            f"{API_URL}/v1/traces/{trace_id}/failure-analysis/export?format=markdown"
        )


if __name__ == "__main__":
    main()
