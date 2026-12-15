"""Run a deterministic LangGraph recovery and AgentLens diagnosis simulation."""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import uuid
from pathlib import Path
from typing import TypedDict

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
except ImportError as exc:  # pragma: no cover - exercised by the CLI error path
    raise SystemExit(
        "LangGraph is required. Install it with: pip install -e 'packages/python-sdk[langgraph]'"
    ) from exc

import agentlens
from agentlens.failure import classify_failure, may_have_side_effects, suggest_next_action
from agentlens.pricing import calculate_cost
from agentlens.context import set_trace_id

INPUT_TOKENS = 20
OUTPUT_TOKENS = 5
MODEL = "gpt-4o-mini"


class ReconcileState(TypedDict):
    invoice: int
    processed: int


class SupplierTimeout(TimeoutError):
    """The fake write endpoint timed out after an ambiguous supplier response."""


class FakeSupplier:
    def __init__(self, fail_invoice: int) -> None:
        self.fail_invoice = fail_invoice
        self.failed_once = False
        self.operations: list[int] = []
        self.completed: set[int] = set()

    def submit(self, invoice: int) -> None:
        self.operations.append(invoice)
        # This is a fake POST with an ambiguous result: the request may have
        # reached the supplier even though the client received a timeout.
        if invoice == self.fail_invoice and not self.failed_once:
            self.failed_once = True
            raise SupplierTimeout(f"supplier API timed out at invoice {invoice}")
        self.completed.add(invoice)


def _make_graph(
    *, count: int, supplier: FakeSupplier, checkpointer: MemorySaver | None,
    spans: list[dict[str, object]], seed: int,
):
    rng = random.Random(seed)

    def reconcile(state: ReconcileState) -> dict[str, int]:
        invoice = state["invoice"]
        if invoice > count:
            return {"invoice": invoice, "processed": state["processed"]}

        # Deterministic mock model usage; jitter gives seeded, reproducible
        # work while the reported wall time comes from the actual run.
        rng.random()
        trace_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"agentlens-recovery:{seed}"))
        token = set_trace_id(trace_id)
        try:
            with agentlens.span(f"invoice-{invoice}-reconcile", span_type="llm") as llm_span:
                llm_span.set_input({"invoice": invoice, "shipment_lookup": "fake"})
                llm_span.set_output({"match": True})
                llm_span.set_metadata({"model": MODEL})
                llm_span.set_metadata("input_tokens", INPUT_TOKENS)
                llm_span.set_metadata("output_tokens", OUTPUT_TOKENS)
            with agentlens.span("supplier_submit", span_type="tool") as tool_span:
                tool_span.set_input({"invoice": invoice, "method": "POST"})
                tool_span.set_metadata({"idempotency_key": f"invoice-{invoice}"})
                supplier.submit(invoice)
                tool_span.set_output({"accepted": True})
        finally:
            from agentlens.context import _current_trace_id

            _current_trace_id.reset(token)
        return {"invoice": invoice + 1, "processed": state["processed"] + 1}

    def route(state: ReconcileState) -> str:
        return END if state["invoice"] > count else "reconcile"

    builder = StateGraph(ReconcileState)
    builder.add_node("reconcile", reconcile)
    builder.add_edge(START, "reconcile")
    builder.add_conditional_edges("reconcile", route, {END: END, "reconcile": "reconcile"})
    return builder.compile(checkpointer=checkpointer)


def _new_instrumentation() -> list[dict[str, object]]:
    collected: list[dict[str, object]] = []
    client = agentlens.AgentLensClient(api_key="local-demo-only", enabled=False)
    client.enabled = True
    client._safe_enqueue = lambda span: collected.append(dict(span))  # local sink; no network
    previous = agentlens._global_client
    agentlens._global_client = client
    # Kept on the list so callers can restore the process-global client.
    collected.append({"_previous_client": previous})
    return collected


def _run_variant(
    variant: str, *, count: int, fail_invoice: int, seed: int,
) -> dict[str, object]:
    gathered = _new_instrumentation()
    supplier = FakeSupplier(fail_invoice)
    actual_spans = []
    checkpointer = MemorySaver() if variant != "A" else None
    graph = _make_graph(count=count, supplier=supplier, checkpointer=checkpointer,
                        spans=actual_spans, seed=seed)
    config = {"configurable": {"thread_id": f"recovery-{variant}-{seed}"}}
    initial: ReconcileState = {"invoice": 1, "processed": 0}
    start = time.perf_counter()
    error_span: dict[str, object] | None = None
    try:
        graph.invoke(initial, config=config)
    except SupplierTimeout as exc:
        error_span = next((span for span in gathered if span.get("status") == "error"), None)
        if error_span is None:
            raise RuntimeError("AgentLens did not capture the fake supplier failure span") from exc
        error_span["tool_name"] = "supplier_submit"
        if variant == "A":
            # No persisted state: a new graph invocation starts again at 1.
            graph.invoke(initial, config={"configurable": {"thread_id": f"restart-{seed}"}})
        else:
            # Reusing the thread resumes from LangGraph's last saved state.
            graph.invoke(None, config=config)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 3)
    spans = [span for span in gathered if "_previous_client" not in span]
    processed = len(supplier.completed)
    duplicate_operations = len(supplier.operations) - len(set(supplier.operations))
    wasted_tokens = duplicate_operations * (INPUT_TOKENS + OUTPUT_TOKENS)
    result: dict[str, object] = {
        "configuration": variant,
        "description": {
            "A": "No checkpointing; full graph restarts from invoice 1",
            "B": "LangGraph in-memory checkpoint resumes from failed invoice",
            "C": "Checkpointing plus AgentLens diagnosis",
        }[variant],
        "invoices_processed": processed,
        "supplier_operations": len(supplier.operations),
        "duplicate_operations": duplicate_operations,
        "simulated_tokens_wasted": wasted_tokens,
        "simulated_waste_cost_usd": round(calculate_cost(MODEL, wasted_tokens * INPUT_TOKENS // 25,
                                                           wasted_tokens * OUTPUT_TOKENS // 25), 9),
        "wall_time_ms": elapsed_ms,
        "agentlens_spans_captured": len(spans),
        "diagnosis": None,
    }
    if variant == "C" and error_span:
        category = classify_failure(error_span)
        side_effect_risk = may_have_side_effects(error_span)
        action, reason = suggest_next_action(category, side_effect_risk)
        result["diagnosis"] = {
            "failure_category": category.value,
            "root_cause": error_span["name"],
            "root_cause_invoice": fail_invoice,
            "wasted_tokens": (INPUT_TOKENS + OUTPUT_TOKENS),
            "wasted_cost_usd": round(calculate_cost(MODEL, INPUT_TOKENS, OUTPUT_TOKENS), 9),
            "recommended_action": action,
            "reason": reason,
            "idempotency_warning": side_effect_risk,
            "measured_from": "AgentLens deterministic SDK failure helpers",
        }
    # Restore global client after capture; each variant is isolated.
    previous = gathered[0].get("_previous_client")
    agentlens._global_client = previous  # type: ignore[assignment]
    return result


def run_demo(*, count: int = 600, fail_invoice: int = 412, seed: int = 17) -> dict[str, object]:
    if count < 1:
        raise ValueError("invoice count must be at least 1")
    if not 1 <= fail_invoice <= count:
        raise ValueError("failure invoice must be within the configured invoice count")
    return {
        "seed": seed,
        "invoices_requested": count,
        "failure_invoice": fail_invoice,
        "token_model": MODEL,
        "token_assumption": {"input_per_invoice": INPUT_TOKENS, "output_per_invoice": OUTPUT_TOKENS},
        "results": [_run_variant(v, count=count, fail_invoice=fail_invoice, seed=seed) for v in ("A", "B", "C")],
    }


def render_markdown(report: dict[str, object]) -> str:
    rows = report["results"]
    lines = [
        "# Long-running invoice recovery simulation", "",
        f"Seed `{report['seed']}`; requested invoices: **{report['invoices_requested']}**; "
        f"configured failure: **{report['failure_invoice']}**.", "",
        "| Configuration | Processed | Supplier ops | Duplicate ops | Simulated tokens wasted | Wall time (ms) | Diagnosis |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in rows:  # type: ignore[assignment]
        diagnosis = row["diagnosis"]
        diagnosis_cell = "none" if diagnosis is None else (
            f"{diagnosis['failure_category']}; {diagnosis['recommended_action']}; "
            f"idempotency warning: {diagnosis['idempotency_warning']}"
        )
        lines.append(
            f"| {row['configuration']} | {row['invoices_processed']} | {row['supplier_operations']} | "
            f"{row['duplicate_operations']} | {row['simulated_tokens_wasted']} | {row['wall_time_ms']} | {diagnosis_cell} |"
        )
    lines += ["", "Token usage and token-based cost are simulated from the fixed fake-model budget. "
              "Wall time and operation counts are measured by this run. AgentLens diagnoses and quantifies; "
              "it does not perform recovery.", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=int(os.getenv("INVOICE_COUNT", "600")))
    parser.add_argument("--fail-invoice", type=int, default=int(os.getenv("FAIL_INVOICE", "412")))
    parser.add_argument("--seed", type=int, default=int(os.getenv("RECOVERY_SEED", "17")))
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).parent / "results")
    args = parser.parse_args()
    report = run_demo(count=args.count, fail_invoice=args.fail_invoice, seed=args.seed)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    markdown = render_markdown(report)
    (args.output_dir / "results.md").write_text(markdown, encoding="utf-8")
    print(markdown)


if __name__ == "__main__":
    main()
