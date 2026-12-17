"""Helper functions used by studio.services.session_gate_service."""

from __future__ import annotations

import re
from typing import List

from studio.models.session import ArrangementSection
from studio.services.reference_intake_service import build_three_minute_arrangement, contains_raw_url


def count_syllables_rough(line: str) -> int:
    clean = re.sub(r"[^a-zA-Z\s]", " ", line).strip()
    if not clean:
        return 0
    total = 0
    for word in clean.split():
        groups = re.findall(r"[aeiouyAEIOUY]+", word)
        total += max(1, len(groups))
    return total


def build_heartfelt_lyrics_scaffold(
    *,
    title: str,
    concept: str,
    language_label: str,
    style_label: str,
    sections: List[ArrangementSection],
) -> str:
    theme = concept.strip() if concept.strip() and not contains_raw_url(concept) else title
    theme_short = " ".join(theme.split()[:10])
    blocks: List[str] = []
    for sec in sections:
        sid = sec.id.lower()
        if "intro" in sid:
            blocks.append(f"[{sec.name}]\n(Soft instrumental breathing space — {sec.mood_note})")
        elif "verse" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"Quiet night lights fading slow as we breathe in {theme_short}\n"
                f"Every heartbeat finds the pocket where the honest story stays\n"
                f"No rush in the melody, let every line feel close and true\n"
                f"Carrying the fire forward till the horizon turns to gold"
            )
        elif "pre" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"Hold the silence for a second, feel the pulse begin to rise\n"
                f"Hands up to the midnight sky, we are ready for the drop"
            )
        elif "drop_1" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"{title} — let the rhythm hit the chest and open wide\n"
                f"Move in one unbroken flow, {language_label} soul alive tonight"
            )
        elif "breakdown" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"Strip the drums back to a whisper, let the warm melody speak\n"
                f"Even in the quiet space, this feeling never lets go"
            )
        elif "drop_2" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"{title} — higher lift, wider chords, every layer locked in sync\n"
                f"Carry the echo past the fade, built to replay from the heart"
            )
        else:
            blocks.append(
                f"[{sec.name}]\n(Warm {style_label.lower()} release fading cleanly on the final bar)"
            )
    return "\n\n".join(blocks)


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
