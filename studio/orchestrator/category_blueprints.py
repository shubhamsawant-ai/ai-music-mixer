from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from studio.constants.category_blueprints_constants import CATEGORY_BLUEPRINTS


def list_categories() -> List[Dict[str, Any]]:
    """Returns UI-friendly metadata for all supported production categories."""
    return [
        {
            "id": bp["id"],
            "label": bp["label"],
            "description": bp["description"],
            "default_style": bp["default_style"],
            "bpm_range": list(bp["bpm_range"]),
            "default_bpm": bp["default_bpm"],
            "target_lufs": bp["target_lufs"],
            "recommended_video_mode": bp["recommended_video_mode"],
        }
        for bp in CATEGORY_BLUEPRINTS.values()
    ]


def detect_category(
    intent: str = "",
    style: str = "",
    explicit_category: Optional[str] = None,
) -> str:
    """Resolves the best-matching category id from explicit selection, style preset, or intent keywords."""
    if explicit_category and explicit_category.strip().lower() in CATEGORY_BLUEPRINTS:
        return explicit_category.strip().lower()

    style_norm = str(style or "").strip().lower()
    for cid, bp in CATEGORY_BLUEPRINTS.items():
        if style_norm and (style_norm == bp["default_style"] or style_norm in bp["alt_styles"]):
            return cid

    text = f"{intent or ''} {style or ''}".lower()
    scores: List[Tuple[int, str]] = []
    for cid, bp in CATEGORY_BLUEPRINTS.items():
        hits = sum(1 for kw in bp["keywords"] if kw in text)
        if hits > 0:
            scores.append((hits, cid))
    if scores:
        scores.sort(key=lambda pair: pair[0], reverse=True)
        return scores[0][1]

    return "cinematic_motivation"


def get_category_blueprint(
    category: Optional[str] = None,
    intent: str = "",
    style: str = "",
) -> Dict[str, Any]:
    cid = detect_category(intent=intent, style=style, explicit_category=category)
    return CATEGORY_BLUEPRINTS[cid]


def build_script_template_from_steps(
    blueprint: Dict[str, Any],
    title: str = "",
    custom_steps: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Converts a category's build steps into an ACE-Step 1.5 structured lyrics/script scaffold."""
    steps = custom_steps or blueprint["build_steps"]
    blocks: List[str] = []
    for st in steps:
        sec = str(st.get("section") or "[Section]").strip()
        if "->" in sec:
            parts = [p.strip() for p in sec.split("->")]
            for idx, part in enumerate(parts):
                cue = st.get("script_cue") if idx == 0 else "[Instrumental]"
                blocks.append(f"{part}\n{cue}")
        else:
            cue = str(st.get("script_cue") or "[Instrumental]").strip()
            blocks.append(f"{sec}\n{cue}")
    return "\n\n".join(blocks).strip() + "\n"
