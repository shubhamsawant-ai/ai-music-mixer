"""Helper functions used by studio.orchestrator.workflow_nodes."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from studio.constants.quality_evaluators_constants import FORBIDDEN_NEGATIVE_PHRASES
from studio.helpers.ai_assistant_helpers import slugify
from studio.models.agent_state import TrackSpec, TrendBrief
from studio.orchestrator.style_normalizer import get_valid_styles, normalize_style


def clean_spec_style(
    spec_dict: Dict[str, Any],
    valid_styles: Optional[Tuple[str, ...]] = None,
) -> Dict[str, Any]:
    """Splits any EQ/mix notes out of style into prompt and enforces a valid CLI preset."""
    mode = str(spec_dict.get("mode") or "create")
    choices = valid_styles or get_valid_styles(mode=mode)
    clean_style, extra_notes = normalize_style(
        spec_dict.get("style"),
        valid_styles=choices,
        mode=mode,
    )
    spec_dict["style"] = clean_style
    if extra_notes:
        prompt = str(spec_dict.get("prompt") or "").strip()
        if extra_notes.lower() not in prompt.lower():
            spec_dict["prompt"] = f"{prompt}, {extra_notes}".strip(" ,")
    return spec_dict


def sanitize_spec_dict(spec_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic self-heal pass for common prompt/lyrics anti-patterns."""
    prompt = str(spec_dict.get("prompt", ""))
    voice = str(spec_dict.get("voice", ""))
    bpm = int(spec_dict.get("bpm", 148))

    for bad in FORBIDDEN_NEGATIVE_PHRASES:
        prompt = re.sub(re.escape(bad), "", prompt, flags=re.IGNORECASE)
        voice = re.sub(re.escape(bad), "", voice, flags=re.IGNORECASE)

    if voice.strip() and voice.strip().lower() in prompt.lower():
        prompt = re.sub(re.escape(voice.strip()), "", prompt, flags=re.IGNORECASE)

    prompt = re.sub(r"\b\d{2,3}\s*bpm\b", f"{bpm} BPM", prompt, flags=re.IGNORECASE)
    prompt = re.sub(r"\s{2,}", " ", prompt).strip(" ,")
    voice = re.sub(r"\s{2,}", " ", voice).strip(" ,")

    lyrics = str(spec_dict.get("lyrics_text", "")).strip()
    if lyrics:
        fixed_lines: List[str] = []
        for line in lyrics.splitlines():
            stripped = line.strip()
            is_header = (
                stripped.startswith("[")
                and stripped.endswith("]")
                and stripped.lower() not in {"[instrumental]", "[instrumental break]"}
            )
            if is_header and fixed_lines and fixed_lines[-1] != "":
                fixed_lines.append("")
            if not stripped.startswith("[") and bpm >= 142:
                words = stripped.split()
                if len(words) > 5:
                    stripped = " ".join(words[:4])
            fixed_lines.append(stripped)
        lyrics = "\n".join(fixed_lines) + "\n"

    spec_dict["prompt"] = prompt
    spec_dict["voice"] = voice
    spec_dict["lyrics_text"] = lyrics
    return clean_spec_style(spec_dict)


def default_draft_spec(
    intent: str,
    mode: str,
    brief: TrendBrief,
    input_audio_path: Optional[str],
) -> TrackSpec:
    """Minimal instrumental scaffold used only in offline/test mode when no LLM is attached."""
    low_bpm, high_bpm = brief.target_bpm_range
    bpm = int(round((low_bpm + high_bpm) / 2))
    style = brief.dominant_subgenres[0] if brief.dominant_subgenres else "shamanic_psy_mantra"
    slug = slugify(intent)
    title = " ".join(w.capitalize() for w in slug.split("_")[:5])
    video_mode = "psy_vortex" if style in {"shamanic_psy_mantra", "psytrance_drive"} else "void_tunnel"

    prompt = (
        f"fast driving {style.replace('_', ' ')} hybrid, {bpm} BPM, F minor, "
        f"hard-hitting punchy kick and rapid rolling 16th-note sub bass, "
        f"{', '.join(brief.hook_motifs[:3]) or 'dark driving synths'}, "
        f"high-energy festival drops, clean club master"
    )

    return TrackSpec(
        mode="remix" if mode == "remix" else "create",
        slug=slug,
        title=title,
        style=style,
        bpm=bpm,
        key="F minor",
        duration=135,
        steps=20,
        target_lufs=-8.0,
        bitrate="320k",
        lang="en",
        voice_type="male",
        voice="",
        prompt=prompt,
        lyrics_text="",
        input_audio_path=input_audio_path,
        cover_path=f"cover_image/{slug}.png",
        video_mode=video_mode,
        vertical=False,
        fps=30,
    )
