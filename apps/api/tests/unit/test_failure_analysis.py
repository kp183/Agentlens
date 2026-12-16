from datetime import datetime, timedelta, timezone

import pytest

from app.services.failure_analysis import FailureCategory, analyze_failure, classify_span


@pytest.mark.parametrize(
    ("span", "category"),
    [
        ({"status": "error", "error_type": "TimeoutError"}, FailureCategory.TIMEOUT),
        ({"status": "error", "metadata": {"status_code": 429}}, FailureCategory.RATE_LIMIT),
        ({"status": "error", "error_type": "ValidationError"}, FailureCategory.INVALID_TOOL_ARGS),
        ({"status": "error", "span_type": "llm"}, FailureCategory.MODEL_ERROR),
        ({"status": "stopped"}, FailureCategory.STOPPED),
        ({"status": "error", "span_type": "tool", "metadata": {"http_status": 503}}, FailureCategory.EXTERNAL_DEPENDENCY),
        ({"status": "error"}, FailureCategory.UNKNOWN),
    ],
)
def test_classifier_uses_explicit_evidence(span, category):
    assert classify_span(span) == category


def _span(id, name, status="success", **kwargs):
    started = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=id)
    return {
        "id": str(id), "name": name, "span_type": kwargs.pop("span_type", "tool"),
        "status": status, "started_at": started,
        "ended_at": started + timedelta(seconds=1), "duration_ms": 1000,
        **kwargs,
    }


def test_repeated_tool_calls_quantify_waste_and_find_last_success():
    spans = [
        _span(1, "lookup", input={"invoice": 1}, cost_usd=0.2, input_tokens=20),
        _span(2, "lookup", input={"invoice": 1}, cost_usd=0.2, input_tokens=20),
        _span(3, "lookup", input={"invoice": 1}, cost_usd=0.2, input_tokens=20),
        _span(4, "failure", "error", span_type="custom", error_message="unknown"),
    ]
    report = analyze_failure(spans)
    assert report["category"] == "REPEATED_TOOL_CALL"
    assert report["last_successful_span_id"] == "3"
    assert report["wasted_cost_usd"] == 0.4
    assert report["wasted_tokens"] == 40
    assert report["repeated_operations"] == 2
    assert report["evidence_span_ids"] == ["4", "1", "2", "3"]


def test_repeated_calls_without_explicit_error_are_classified():
    report = analyze_failure([_span(i, "lookup", input={"a": 1}) for i in range(1, 4)])
    assert report["category"] == "REPEATED_TOOL_CALL"


def test_repeating_span_cycle_is_classified():
    report = analyze_failure([_span(i, name) for i, name in enumerate(["plan", "fetch", "plan", "fetch"], 1)])
    assert report["category"] == "LOOP_DETECTED"


def test_successful_trace_has_no_failure_report():
    assert analyze_failure([_span(1, "done", span_type="custom")]) is None


def test_autopsy_warns_before_retrying_side_effecting_tool():
    from app.services.failure_analysis import build_failure_report

    cause = _span(2, "submit_invoice", "error", span_type="tool", error_type="TimeoutError", input={"invoice": 3, "method": "POST"})
    report = build_failure_report(analyze_failure([cause]), [cause])
    assert report["side_effect_risk"] is True
    assert report["suggested_action"] == "HUMAN_REVIEW"
    assert "idempotency" in report["suggested_action_reason"]


def test_markdown_export_has_incident_summary_and_empty_state():
    from app.services.failure_analysis import build_failure_report, failure_report_markdown

    prior_success = _span(1, "shipment_lookup_invoice_412", "success", span_type="tool")
    cause = _span(2, "llm", "error", span_type="llm", error_type="ProviderError", error_message="provider rejected request")
    report = build_failure_report(analyze_failure([prior_success, cause]), [prior_success, cause])
    assert report["root_cause_span_name"] == "llm"
    assert report["last_successful_span_name"] == "shipment_lookup_invoice_412"
    assert report["root_cause_span"]["id"] == "2"
    assert report["last_successful_span"] == {"id": "1", "name": "shipment_lookup_invoice_412"}

    markdown = failure_report_markdown({"id": "trace-1", "name": "Invoice run"}, report)
    assert "Failure autopsy" in markdown
    assert "Invoice run" in markdown
    assert "- Root cause: llm (`2`)" in markdown
    assert "- Last successful span: shipment_lookup_invoice_412 (`1`)" in markdown
    assert "## Suggested action: RETRY" in markdown
    assert "no recorded failure" in failure_report_markdown({"id": "trace-2"}, None)

    no_success_report = build_failure_report(analyze_failure([cause]), [cause])
    assert no_success_report["last_successful_span_name"] is None
    assert "- Last successful span: none" in failure_report_markdown({"id": "trace-3", "name": "No success"}, no_success_report)
