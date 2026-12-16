"""Deterministic failure classification and trace cost analysis."""

from __future__ import annotations

import json
import re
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


def _detect_repeats(
    spans: list[Any], threshold: int, cycle_threshold: int
) -> tuple[list[str], list[str], list[str]]:
    tool_calls: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for span in spans:
        if _get(span, "span_type") == "tool":
            name = _get(span, "tool_name") or _get(span, "name") or ""
            tool_calls[(str(name), _normalized(_get(span, "input")))].append(span)
    repeated_groups = [calls for calls in tool_calls.values() if len(calls) >= threshold]
    repeated_ids = [str(item_id) for calls in repeated_groups for item_id in (_get(s, "id") for s in calls[1:])]
    repeated_evidence_ids = [str(_get(s, "id")) for calls in repeated_groups for s in calls]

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
    return repeated_ids, cycle_ids, repeated_evidence_ids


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
    repeated_ids, cycle_ids, repeated_evidence_ids = _detect_repeats(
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
        "evidence_span_ids": list(dict.fromkeys([str(_get(cause, "id")), *repeated_evidence_ids, *cycle_ids])),
        "last_successful_span_id": next((str(_get(s, "id")) for s in reversed(prior) if _get(s, "status") == "success"), None),
        "tokens_spent": sum(tokens(s) for s in prior),
        "cost_spent_usd": round(sum(cost(s) for s in prior), 6),
        "wasted_tokens": sum(tokens(s) for s in wasted),
        "wasted_cost_usd": round(sum(cost(s) for s in wasted), 6),
        "time_lost_ms": sum(int(_get(s, "duration_ms") or 0) for s in wasted),
        "time_elapsed_ms": max(0, int(((cutoff_epoch or 0) - (_epoch(_get(ordered[0], "started_at")) or cutoff_epoch or 0)) * 1000)),
        "repeated_operations": len(repeated_ids),
        "repeat_threshold": max(2, repeat_threshold),
        "cycle_repeat_threshold": max(2, cycle_repeat_threshold),
    }


def _may_have_side_effects(span: Any) -> bool:
    if _get(span, "span_type") != "tool":
        return False
    name = str(_get(span, "tool_name") or _get(span, "name") or "").lower()
    input_data = _get(span, "input")
    method = ""
    if isinstance(input_data, dict):
        method = str(input_data.get("method", "")).upper()
    if method in {"POST", "PUT", "PATCH", "DELETE"}:
        return True
    if any(word in name for word in ("write", "create", "update", "delete", "insert", "post", "put", "patch", "send", "submit", "purchase", "charge", "transfer", "commit", "execute")):
        return True
    if any(word in name for word in ("read", "get", "list", "search", "fetch", "lookup", "query")):
        return False
    # A tool with no explicit read-only signal may have performed a side effect.
    return True


def _is_idempotency_key_name(key: Any) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
    return normalized in {"idempotencykey", "xidempotencykey"}


def _has_non_empty_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _has_idempotency_key(span: Any) -> bool:
    if _get(span, "span_type") != "tool":
        return False
    input_data = _get(span, "input")
    if not isinstance(input_data, dict):
        return False
    for key, value in input_data.items():
        if _is_idempotency_key_name(key) and _has_non_empty_value(value):
            return True
        if isinstance(value, dict):
            for nested_key, nested_value in value.items():
                if _is_idempotency_key_name(nested_key) and _has_non_empty_value(nested_value):
                    return True
    return False


def _suggest_action(
    category: str, side_effect_risk: bool, idempotency_key_present: bool = False
) -> tuple[str, str]:
    if category == FailureCategory.STOPPED.value:
        reason = "A guardrail deliberately stopped this run; review its reason before starting a new run."
        if side_effect_risk:
            if idempotency_key_present:
                reason += " A retry using the same idempotency key is likely safe if the supplier honors idempotency keys; verify the outcome first."
            else:
                reason += " Verify idempotency before repeating the tool action."
        return "STOP", reason
    if category in {FailureCategory.REPEATED_TOOL_CALL.value, FailureCategory.LOOP_DETECTED.value}:
        return "STOP", "The trace contains a repeated call or span cycle; stop and correct the loop before resuming."
    if side_effect_risk:
        if idempotency_key_present:
            return (
                "HUMAN_REVIEW",
                "A retry using the same idempotency key is likely safe if the supplier honors idempotency keys; verify the outcome first.",
            )
        return "HUMAN_REVIEW", "The failing tool may have changed external state; verify its outcome and idempotency before any retry."
    if category == FailureCategory.INVALID_TOOL_ARGS.value:
        return "FIX_INPUT", "Correct the recorded tool arguments or schema before rerunning the step."
    if category in {FailureCategory.TIMEOUT.value, FailureCategory.RATE_LIMIT.value, FailureCategory.EXTERNAL_DEPENDENCY.value}:
        return "WAIT_FOR_DEPENDENCY", "Wait for the dependency or rate limit to clear, then resume from a verified checkpoint."
    if category == FailureCategory.MODEL_ERROR.value:
        return "RETRY", "Retry the model request after confirming earlier tool effects will not be replayed."
    return "HUMAN_REVIEW", "The available evidence does not identify a safe automatic next step."


def build_failure_report(analysis: dict[str, Any] | None, spans: Iterable[Any]) -> dict[str, Any] | None:
    """Enrich the calculation with root-cause details and conservative guidance."""
    if analysis is None:
        return None
    spans_by_id = {str(_get(span, "id")): span for span in spans}
    cause = spans_by_id.get(analysis["root_cause_span_id"])
    if cause is None:
        return analysis

    category = analysis["category"]
    side_effect_risk = _may_have_side_effects(cause)
    idempotency_key_present = _has_idempotency_key(cause)
    action, action_reason = _suggest_action(category, side_effect_risk, idempotency_key_present)
    evidence = []
    repeated_ids = set(analysis["evidence_span_ids"]) - {analysis["root_cause_span_id"]}
    for span_id in analysis["evidence_span_ids"]:
        span = spans_by_id.get(span_id)
        if span is None:
            continue
        if span_id == analysis["root_cause_span_id"]:
            message = _get(span, "error_message") or _get(span, "error_type") or f"Root cause category: {category}"
            description = str(message)
        elif span_id in repeated_ids and _get(span, "span_type") == "tool":
            description = f"Repeated {(_get(span, 'tool_name') or _get(span, 'name') or 'tool')} call with identical arguments."
        else:
            description = "Included in the repeating span sequence."
        evidence.append({"span_id": span_id, "name": _get(span, "name"), "description": description})

    last_success = spans_by_id.get(analysis["last_successful_span_id"])
    return {
        **analysis,
        "root_cause_span_name": _get(cause, "name"),
        "root_cause_span": {
            "id": analysis["root_cause_span_id"],
            "name": _get(cause, "name"),
            "span_type": _get(cause, "span_type"),
            "status": _get(cause, "status"),
            "error_type": _get(cause, "error_type"),
            "error_message": _get(cause, "error_message"),
        },
        "last_successful_span_name": _get(last_success, "name") if last_success is not None else None,
        "last_successful_span": (
            {"id": analysis["last_successful_span_id"], "name": _get(last_success, "name")}
            if last_success is not None
            else None
        ),
        "evidence": evidence,
        "side_effect_risk": side_effect_risk,
        "idempotency_key_present": idempotency_key_present,
        "suggested_action": action,
        "suggested_action_reason": action_reason,
    }


def _format_span_ref(name: str | None, span_id: str | None) -> str:
    if not span_id:
        return "none"
    if name:
        return f"{name} (`{span_id}`)"
    return f"`{span_id}`"


def failure_report_markdown(trace: Any, report: dict[str, Any] | None) -> str:
    """Render an autopsy as a concise Markdown incident report."""
    if report is None:
        return f"# Failure autopsy\n\nTrace `{_get(trace, 'id')}` has no recorded failure.\n"
    root_name = (report.get("root_cause_span") or {}).get("name") or report.get("root_cause_span_name")
    last_success_name = (report.get("last_successful_span") or {}).get("name") or report.get("last_successful_span_name")
    lines = [
        "# Failure autopsy",
        "",
        f"- Trace: `{_get(trace, 'id')}`",
        f"- Name: {_get(trace, 'name') or 'Untitled trace'}",
        f"- Category: **{report['category']}**",
        f"- Root cause: {_format_span_ref(root_name, report['root_cause_span_id'])}",
        f"- Last successful span: {_format_span_ref(last_success_name, report.get('last_successful_span_id'))}",
        f"- Tokens spent before failure: {report['tokens_spent']}",
        f"- Cost spent before failure: ${report['cost_spent_usd']:.6f}",
        f"- Wasted tokens: {report['wasted_tokens']}",
        f"- Wasted cost: ${report['wasted_cost_usd']:.6f}",
        f"- Time elapsed: {report['time_elapsed_ms']} ms",
        f"- Time lost to repeated operations: {report['time_lost_ms']} ms",
        f"- Repeated operations: {report['repeated_operations']}",
        f"- Idempotency key present: {str(bool(report.get('idempotency_key_present', False))).lower()}",
        "",
        f"## Suggested action: {report['suggested_action']}",
        "",
        report["suggested_action_reason"],
        "",
        "## Evidence",
    ]
    lines.extend(f"- `{item['span_id']}` **{item['name']}** — {item['description']}" for item in report["evidence"])
    return "\n".join(lines) + "\n"
