"""Deterministic failure classification and trace cost analysis."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from enum import StrEnum
from typing import Any, Iterable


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


def _get(span: Any, key: str, default: Any = None) -> Any:
    if isinstance(span, dict):
        return span.get(key, default)
    return getattr(span, "metadata_" if key == "metadata" else key, default)


def _http_status(span: Any) -> int | None:
    values = (_get(span, "metadata", {}), _get(span, "output", {}), _get(span, "input", {}))
    for value in values:
        if isinstance(value, dict):
            for key in ("http_status", "status_code", "http_status_code"):
                try:
                    if value.get(key) is not None:
                        return int(value[key])
                except (TypeError, ValueError):
                    pass
    return None


def classify_span(span: Any) -> FailureCategory:
    """Classify explicit span evidence; ambiguous failures remain UNKNOWN."""
    status = _get(span, "status")
    if status == "stopped":
        return FailureCategory.STOPPED
    if status != "error":
        return FailureCategory.UNKNOWN

    error_type = str(_get(span, "error_type", "") or "").lower()
    message = str(_get(span, "error_message", "") or "").lower()
    combined = f"{error_type} {message}"
    http_status = _http_status(span)

    if any(word in combined for word in ("timeout", "timed out", "deadline exceeded")):
        return FailureCategory.TIMEOUT
    if http_status == 429 or any(word in combined for word in ("rate limit", "ratelimit", "too many requests", "http 429")):
        return FailureCategory.RATE_LIMIT
    if any(word in combined for word in ("validationerror", "invalidtoolargs", "invalid tool argument", "invalid arguments", "schema validation")):
        return FailureCategory.INVALID_TOOL_ARGS
    if http_status is not None and http_status >= 500 and _get(span, "span_type") == "tool":
        return FailureCategory.EXTERNAL_DEPENDENCY
    if any(word in combined for word in ("connectionerror", "connection reset", "network error", "service unavailable")) and _get(span, "span_type") == "tool":
        return FailureCategory.EXTERNAL_DEPENDENCY
    if _get(span, "span_type") == "llm":
        return FailureCategory.MODEL_ERROR
    return FailureCategory.UNKNOWN


def _normalized(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        return str(value)


def _detect_repeats(spans: list[Any], threshold: int, cycle_threshold: int) -> tuple[list[str], list[str]]:
    tool_calls: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for span in spans:
        if _get(span, "span_type") == "tool":
            name = _get(span, "tool_name") or _get(span, "name") or ""
            tool_calls[(str(name), _normalized(_get(span, "input")))].append(span)
    repeated_ids = [
        str(_get(item, "id"))
        for calls in tool_calls.values() if len(calls) >= threshold
        for item in calls[1:]
    ]

    sequence = [str(_get(s, "name") or "") for s in spans]
    cycle_ids: list[str] = []
    cycle_threshold = max(2, cycle_threshold)
    for size in range(1, min(4, len(sequence) // cycle_threshold + 1)):
        if len(sequence) < size * cycle_threshold:
            continue
        tail = sequence[-size:]
        if sequence[-size * cycle_threshold:-size] == tail * (cycle_threshold - 1):
            cycle_ids = [str(_get(s, "id")) for s in spans[-size * cycle_threshold:]]
            break
    return repeated_ids, cycle_ids


def _epoch(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if value.tzinfo is None:
        from datetime import timezone

        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def analyze_failure(
    spans: Iterable[Any], *, repeat_threshold: int = 3, cycle_repeat_threshold: int = 2
) -> dict[str, Any] | None:
    """Analyze a failed/stopped trace without external or model calls."""
    ordered = sorted(list(spans), key=lambda s: (_epoch(_get(s, "started_at")) or 0, str(_get(s, "id"))))
    if not ordered:
        return None
    terminal = [s for s in ordered if _get(s, "status") in ("error", "stopped")]
    repeated_ids, cycle_ids = _detect_repeats(
        ordered, max(2, repeat_threshold), max(2, cycle_repeat_threshold)
    )
    if not terminal and not repeated_ids and not cycle_ids:
        return None

    cause = terminal[0] if terminal else next((s for s in ordered if str(_get(s, "id")) in (repeated_ids or cycle_ids)), ordered[-1])
    category = classify_span(cause)
    if category == FailureCategory.UNKNOWN:
        if repeated_ids:
            category = FailureCategory.REPEATED_TOOL_CALL
        elif cycle_ids:
            category = FailureCategory.LOOP_DETECTED

    cutoff = _get(cause, "ended_at") or _get(cause, "started_at")
    cutoff_epoch = _epoch(cutoff)
    prior = [s for s in ordered if cutoff_epoch is None or (_epoch(_get(s, "started_at")) or 0) <= cutoff_epoch]
    repeated_set = set(repeated_ids)
    wasted = [s for s in ordered if str(_get(s, "id")) in repeated_set]
    cost = lambda s: float(_get(s, "cost_usd") or 0)
    tokens = lambda s: int(_get(s, "input_tokens") or 0) + int(_get(s, "output_tokens") or 0)
    return {
        "category": category.value,
        "root_cause_span_id": str(_get(cause, "id")),
        "evidence_span_ids": list(dict.fromkeys([str(_get(cause, "id")), *repeated_ids, *cycle_ids])),
        "last_successful_span_id": next((str(_get(s, "id")) for s in reversed(prior) if _get(s, "status") == "success"), None),
        "tokens_spent": sum(tokens(s) for s in prior),
        "cost_spent_usd": round(sum(cost(s) for s in prior), 6),
        "wasted_tokens": sum(tokens(s) for s in wasted),
        "wasted_cost_usd": round(sum(cost(s) for s in wasted), 6),
        "time_elapsed_ms": max(0, int(((cutoff_epoch or 0) - (_epoch(_get(ordered[0], "started_at")) or cutoff_epoch or 0)) * 1000)),
        "repeated_operations": len(repeated_ids),
        "repeat_threshold": max(2, repeat_threshold),
        "cycle_repeat_threshold": max(2, cycle_repeat_threshold),
    }
