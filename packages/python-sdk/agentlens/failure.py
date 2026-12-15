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
