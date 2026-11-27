"""Flatten nested JSON records into dot-path keys with string values."""

from __future__ import annotations

import json
from typing import Any


def stringify(value: Any) -> str | None:
    """Cast any JSON value to a string. null stays None; lists/objects become JSON text."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        return json.dumps(value)
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def flatten(obj: dict[str, Any], prefix: str = "") -> dict[str, str | None]:
    """{"a": {"b": 1}, "c": [1]} -> {"a.b": "1", "c": "[1]"}.

    Non-empty nested objects are expanded into sub-keys; empty objects and
    arrays are kept as JSON-encoded strings under their own key.
    """
    out: dict[str, str | None] = {}
    for key, value in obj.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict) and value:
            out.update(flatten(value, path))
        else:
            out[path] = stringify(value)
    return out
