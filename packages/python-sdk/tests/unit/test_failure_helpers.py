from agentlens.failure import (
    FailureCategory,
    classify_failure,
    may_have_side_effects,
    suggest_next_action,
)


def test_classify_failure_uses_explicit_evidence_and_unknown_fallback() -> None:
    assert classify_failure({"status": "stopped"}) is FailureCategory.STOPPED
    assert classify_failure({
        "status": "error", "error_type": "TimeoutError", "error_message": "request timed out"
    }) is FailureCategory.TIMEOUT
    assert classify_failure({
        "status": "error", "span_type": "tool", "metadata": {"status_code": 429}
    }) is FailureCategory.RATE_LIMIT
    assert classify_failure({"status": "error", "error_type": "Opaque"}) is FailureCategory.UNKNOWN


def test_side_effecting_failure_requires_human_review() -> None:
    failed_post = {"span_type": "tool", "name": "supplier_submit", "input": {"method": "POST"}}
    assert may_have_side_effects(failed_post)
    action, reason = suggest_next_action(FailureCategory.TIMEOUT, True)
    assert action == "HUMAN_REVIEW"
    assert "idempotency" in reason
    assert not may_have_side_effects({"span_type": "tool", "name": "shipment_lookup"})
