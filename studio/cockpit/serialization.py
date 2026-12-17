"""JSON serialisation helpers for API payloads."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def to_json_safe(obj: Any) -> Any:
    """Recursively converts LangGraph Interrupt/Path/Pydantic objects to plain JSON types."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "model_dump"):
        return to_json_safe(obj.model_dump())
    if hasattr(obj, "value") and not isinstance(obj, dict):
        return to_json_safe(getattr(obj, "value"))
    if isinstance(obj, dict):
        return {str(k): to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_json_safe(v) for v in obj]
    return str(obj)
