"""Helper functions used by studio.services.session_gate_service."""

from __future__ import annotations

import re
from typing import List

from studio.models.session import ArrangementSection
from studio.services.reference_intake_service import build_three_minute_arrangement


def count_syllables_rough(line: str) -> int:
    clean = re.sub(r"[^a-zA-Z\s]", " ", line).strip()
    if not clean:
        return 0
    total = 0
    for word in clean.split():
        groups = re.findall(r"[aeiouyAEIOUY]+", word)
        total += max(1, len(groups))
    return total


def normalize_sections_timeline(
    sections: List[ArrangementSection],
    bpm: float,
    target_duration_sec: int,
) -> List[ArrangementSection]:
    """Re-chains section start/end timestamps seamlessly with zero gaps or overlaps."""
    if not sections:
        return build_three_minute_arrangement(bpm=bpm, target_duration_sec=target_duration_sec)
    bar_sec = (60.0 / max(60.0, min(190.0, float(bpm or 124.0)))) * 4.0
    out: List[ArrangementSection] = []
    cursor = 0.0
    for idx, sec in enumerate(sections):
        s_copy = sec.model_copy(deep=True)
        desired_dur = max(4.0, round(max(2, s_copy.bars) * bar_sec, 2))
        s_copy.start_sec = round(cursor, 2)
        s_copy.end_sec = round(cursor + desired_dur, 2)
        cursor = s_copy.end_sec
        out.append(s_copy)
    return out
