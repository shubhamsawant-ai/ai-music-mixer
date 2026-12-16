from __future__ import annotations

from typing import Sequence


def compute_auto_mashup_duration_sec(
    durations_sec: Sequence[float],
    *,
    crossfade_allowance_sec: float = 6.0,
) -> float:
    """Calculates composite mashup length automatically from source durations."""
    valid = [float(d) for d in durations_sec if d is not None and float(d) > 1.0]
    if not valid:
        return 180.0
    if len(valid) == 1:
        return round(valid[0], 2)
    mean_sec = sum(valid) / float(len(valid))
    bridge_sec = min(18.0, max(0.0, (len(valid) - 1) * (crossfade_allowance_sec / 2.0)))
    return round(mean_sec + bridge_sec, 2)


def format_duration_label(seconds: float) -> str:
    """Formats seconds into a human-readable mm:ss string."""
    total = max(0, int(round(float(seconds))))
    return f"{total // 60}m {total % 60:02d}s"
