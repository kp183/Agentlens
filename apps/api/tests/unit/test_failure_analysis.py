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
    assert report["evidence_span_ids"] == ["4", "2", "3"]


def test_repeated_calls_without_explicit_error_are_classified():
    report = analyze_failure([_span(i, "lookup", input={"a": 1}) for i in range(1, 4)])
    assert report["category"] == "REPEATED_TOOL_CALL"


def test_repeating_span_cycle_is_classified():
    report = analyze_failure([_span(i, name) for i, name in enumerate(["plan", "fetch", "plan", "fetch"], 1)])
    assert report["category"] == "LOOP_DETECTED"


def test_successful_trace_has_no_failure_report():
    assert analyze_failure([_span(1, "done", span_type="custom")]) is None
