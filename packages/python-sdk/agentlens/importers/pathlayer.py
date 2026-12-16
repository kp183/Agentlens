"""After-the-fact importer for durable Pathlayer scopes."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agentlens.failure import FailureCategory

_TRACE_NAMESPACE = uuid.UUID("c6609251-e82f-5f59-b0db-83a795f45d21")


@dataclass(frozen=True)
class PathlayerImportResult:
    """Stable AgentLens trace and spans generated from one Pathlayer scope."""

    trace_id: str
    scope_id: str
    spans: tuple[dict[str, Any], ...]


def _timestamp(value: float) -> str:
    return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value)).upper()


def _event_failure(event: Any) -> tuple[str | None, str | None, dict[str, Any]]:
    metadata = dict(getattr(event, "metadata", None) or {})
    result = getattr(event, "result", None)
    if isinstance(result, BaseException):
        return type(result).__name__, str(result), metadata
    if isinstance(result, dict):
        metadata.update({k: result[k] for k in ("http_status", "status_code") if k in result})
        error_type = result.get("error_type")
        error_message = result.get("error_message") or result.get("error")
    else:
        error_type = metadata.get("error_type")
        error_message = metadata.get("error_message") or metadata.get("error")
    if metadata.get("error") is True and not error_type:
        error_type = "PathlayerEventError"
    return (str(error_type) if error_type else None, str(error_message) if error_message else None, metadata)


def _error_category(
    error_type: str | None,
    error_message: str | None,
    metadata: dict[str, Any],
    span_type: str,
) -> str:
    text = f"{error_type or ''} {error_message or ''}".lower()
    if "timeout" in text or "timed out" in text:
        return FailureCategory.TIMEOUT.value
    if metadata.get("http_status", metadata.get("status_code")) == 429 or "rate limit" in text:
        return FailureCategory.RATE_LIMIT.value
    if any(part in text for part in ("validationerror", "invalid arguments", "invalid tool")):
        return FailureCategory.INVALID_TOOL_ARGS.value
    status_code = metadata.get("http_status", metadata.get("status_code"))
    if status_code is not None and int(status_code) >= 500:
        return FailureCategory.EXTERNAL_DEPENDENCY.value
    if any(part in text for part in ("connectionerror", "connection reset", "network error", "service unavailable")):
        return FailureCategory.EXTERNAL_DEPENDENCY.value
    if span_type == "llm" or any(part in text for part in ("modelerror", "providererror", "llm error")):
        return FailureCategory.MODEL_ERROR.value
    return FailureCategory.UNKNOWN.value


def _store_for(state_db: Path):
    try:
        from pathlayer.store import SQLiteStateStore
    except ImportError as exc:
        raise ImportError(
            "Pathlayer import requires the optional dependency; install it with `pip install agentlens-py[pathlayer]`."
        ) from exc
    return SQLiteStateStore(state_db)


def import_pathlayer_state(
    state_db: str | Path,
    scope_id: str,
    *,
    client: Any | None = None,
    enqueue: bool = True,
) -> PathlayerImportResult:
    """Read one Pathlayer ``state.db`` scope and enqueue stable AgentLens spans.

    The Pathlayer event stream is read once after the run. Re-importing produces
    identical trace/span IDs, allowing AgentLens ingestion's ID conflict handling
    to make the operation idempotent.
    """
    db_path = Path(state_db)
    store = _store_for(db_path)
    try:
        snapshot = store.read_scope(scope_id)
    finally:
        store.close()

    trace_id = str(uuid.uuid5(_TRACE_NAMESPACE, f"pathlayer:{snapshot.state_key}"))
    root_id = str(uuid.uuid5(uuid.UUID(trace_id), "root"))
    ticks = sorted(snapshot.ticks, key=lambda tick: (tick.ts, tick.index))
    first_ts = ticks[0].ts if ticks else 0.0
    last_ts = ticks[-1].ts if ticks else first_ts
    stop_seen = snapshot.status == "stopped" or any(
        _enum_value(tick.emitted_action) == "STOP" for tick in ticks
    )

    spans: list[dict[str, Any]] = [
        {
            "id": root_id,
            "trace_id": trace_id,
            "parent_span_id": None,
            "name": f"Pathlayer scope: {snapshot.state_key}",
            "span_type": "agent",
            "status": "stopped" if stop_seen else "success" if snapshot.complete else "running",
            "started_at": _timestamp(first_ts),
            "ended_at": _timestamp(last_ts) if snapshot.complete else None,
            "duration_ms": max(0, int((last_ts - first_ts) * 1000)),
            "tags": ["pathlayer", f"pathlayer_scope:{snapshot.state_key}"],
            "metadata": {"pathlayer_scope_id": snapshot.state_key, "pathlayer_revision": snapshot.revision},
        }
    ]

    for tick in ticks:
        event = tick.event
        event_id = tick.event_id or f"tick:{tick.index}"
        span_id = str(uuid.uuid5(uuid.UUID(trace_id), event_id))
        kind = _enum_value(event.kind)
        span_type = "llm" if "LLM" in kind else "tool" if "TOOL" in kind or bool(event.tool) else "custom"
        error_type, error_message, metadata = _event_failure(event)
        action = _enum_value(tick.emitted_action)
        status = "stopped" if action == "STOP" else "error" if error_type or error_message else "success"
        if action == "STOP":
            error_type = error_type or "PathlayerStop"
            error_message = error_message or tick.reason or "Pathlayer guardrail stopped the run"
        if error_type or error_message:
            metadata["failure_category"] = _error_category(error_type, error_message, metadata, span_type)
        if tick.reason:
            metadata["pathlayer_decision_reason"] = tick.reason
        metadata.update({"pathlayer_scope_id": snapshot.state_key, "pathlayer_tick_index": tick.index})
        span = {
            "id": span_id,
            "trace_id": trace_id,
            "parent_span_id": root_id,
            "name": event.tool or kind.title().replace("_", " "),
            "span_type": span_type,
            "status": status,
            "started_at": _timestamp(tick.ts),
            "ended_at": _timestamp(tick.ts),
            "duration_ms": 0,
            "input": event.args,
            "output": event.result if isinstance(event.result, (dict, list, str, int, float, bool, type(None))) else {"result": str(event.result)},
            "cost_usd": float(getattr(event, "cost_usd", 0) or 0),
            "metadata": metadata,
            "tags": ["pathlayer", f"pathlayer_scope:{snapshot.state_key}", f"pathlayer_action:{action.lower()}"],
        }
        if error_type:
            span["error_type"] = error_type
        if error_message:
            span["error_message"] = error_message
        spans.append(span)

    result = PathlayerImportResult(trace_id, snapshot.state_key, tuple(spans))
    if enqueue:
        if client is None:
            import agentlens

            client = agentlens._global_client
        if client is None:
            raise RuntimeError("Initialize AgentLens with al.init(...) before importing a Pathlayer scope.")
        for span in result.spans:
            client._safe_enqueue(span)
    return result
