"""Shared failure categories and deterministic operation fingerprinting."""

from __future__ import annotations

import json
from enum import StrEnum
from typing import Any


class FailureCategory(StrEnum):
    TIMEOUT = "TIMEOUT"
    RATE_LIMIT = "RATE_LIMIT"
    INVALID_TOOL_ARGS = "INVALID_TOOL_ARGS"
    MODEL_ERROR = "MODEL_ERROR"
    LOOP_DETECTED = "LOOP_DETECTED"
    REPEATED_TOOL_CALL = "REPEATED_TOOL_CALL"
    EXTERNAL_DEPENDENCY = "EXTERNAL_DEPENDENCY"
    STOPPED = "STOPPED"
    UNKNOWN = "UNKNOWN"


def normalize_arguments(value: Any) -> str:
    """Serialize JSON-like arguments consistently for repeat detection."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def classify_failure(span: dict[str, Any]) -> FailureCategory:
    """Classify a span using explicit fields, never an LLM or a guess."""
    status = span.get("status")
    if status == "stopped":
        return FailureCategory.STOPPED
    if status != "error":
        return FailureCategory.UNKNOWN
    metadata = span.get("metadata") or {}
    output = span.get("output") or {}
    http_status = next(
        (metadata.get(key, output.get(key)) for key in ("http_status", "status_code", "http_status_code")
         if metadata.get(key, output.get(key)) is not None),
        None,
    )
    try:
        http_status = int(http_status) if http_status is not None else None
    except (TypeError, ValueError):
        http_status = None
    error_type = str(span.get("error_type") or "").lower()
    message = str(span.get("error_message") or "").lower()
    evidence = f"{error_type} {message}"
    if any(pattern in evidence for pattern in ("timeout", "timed out", "deadline exceeded")):
        return FailureCategory.TIMEOUT
    if http_status == 429 or any(pattern in evidence for pattern in ("rate limit", "ratelimit", "too many requests", "http 429")):
        return FailureCategory.RATE_LIMIT
    if any(pattern in evidence for pattern in ("validationerror", "invalidtoolargs", "invalid tool argument", "invalid arguments", "schema validation")):
        return FailureCategory.INVALID_TOOL_ARGS
    if span.get("span_type") == "tool" and http_status is not None and http_status >= 500:
        return FailureCategory.EXTERNAL_DEPENDENCY
    if span.get("span_type") == "tool" and any(pattern in evidence for pattern in ("connectionerror", "connection reset", "network error", "service unavailable")):
        return FailureCategory.EXTERNAL_DEPENDENCY
    if span.get("span_type") == "llm":
        return FailureCategory.MODEL_ERROR
    return FailureCategory.UNKNOWN


def may_have_side_effects(span: dict[str, Any]) -> bool:
    """Return true for mutating tools and tools without a clear read-only name."""
    if span.get("span_type") != "tool":
        return False
    name = str(span.get("tool_name") or span.get("name") or "").lower()
    tool_input = span.get("input") or {}
    method = str(tool_input.get("method", "")).upper() if isinstance(tool_input, dict) else ""
    if method in {"POST", "PUT", "PATCH", "DELETE"}:
        return True
    if any(word in name for word in ("write", "create", "update", "delete", "insert", "post", "put", "patch", "send", "submit", "purchase", "charge", "transfer", "commit", "execute")):
        return True
    if any(word in name for word in ("read", "get", "list", "search", "fetch", "lookup", "query")):
        return False
    return True


def suggest_next_action(category: FailureCategory, side_effect_risk: bool) -> tuple[str, str]:
    """Choose a cautious next action, including an idempotency check when needed."""
    if category is FailureCategory.STOPPED:
        reason = "A guardrail deliberately stopped this run; review its reason before starting a new run."
        if side_effect_risk:
            reason += " Verify idempotency before repeating the tool action."
        return "STOP", reason
    if category in {FailureCategory.REPEATED_TOOL_CALL, FailureCategory.LOOP_DETECTED}:
        return "STOP", "The trace contains a repeated call or span cycle; stop and correct the loop before resuming."
    if side_effect_risk:
        return "HUMAN_REVIEW", "The failing tool may have changed external state; verify its outcome and idempotency before any retry."
    if category is FailureCategory.INVALID_TOOL_ARGS:
        return "FIX_INPUT", "Correct the recorded tool arguments or schema before rerunning the step."
    if category in {FailureCategory.TIMEOUT, FailureCategory.RATE_LIMIT, FailureCategory.EXTERNAL_DEPENDENCY}:
        return "WAIT_FOR_DEPENDENCY", "Wait for the dependency or rate limit to clear, then resume from a verified checkpoint."
    if category is FailureCategory.MODEL_ERROR:
        return "RETRY", "Retry the model request after confirming earlier tool effects will not be replayed."
    return "HUMAN_REVIEW", "The available evidence does not identify a safe automatic next step."
