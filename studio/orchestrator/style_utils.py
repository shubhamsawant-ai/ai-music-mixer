from __future__ import annotations

import importlib
import re
from typing import Iterable, List, Optional, Tuple

KNOWN_CREATE_STYLES: Tuple[str, ...] = (
    "garrix_trance",
    "uplifting_trance",
    "chill_deep_house",
    "motivational_anthem",
    "workout_hype",
    "psytrance_drive",
    "melodic_techno",
    "desi_trance",
    "night_drive_synth",
    "brazilian_phonk_slowed",
    "drift_phonk_aggressive",
    "cyber_ronin",
    "hardstyle_pr",
    "hard_techno_rave",
    "desi_bass_trap",
    "sufi_deep_trance",
    "shamanic_psy_mantra",
    "neuro_dnb_focus",
    "phonk_house",
    "desi_dj_club",
    "relaxing_ambient",
)

KNOWN_REMIX_STYLES: Tuple[str, ...] = (
    "acoustic",
    "deep_house",
    "lofi",
    "cinematic",
    "hardstyle_gym",
    "desi_trap_bass",
    "afro_house",
    "liquid_dnb",
    "cyberpunk_midtempo",
    "hard_techno",
    "sufi_ambient_chill",
)

STYLE_ALIASES = {
    "deep_house": "chill_deep_house",
    "hardstyle": "hardstyle_pr",
    "hardstyle_gym": "hardstyle_pr",
    "hard_techno": "hard_techno_rave",
    "desi_trap_bass": "desi_bass_trap",
    "sufi_ambient_chill": "sufi_deep_trance",
    "liquid_dnb": "neuro_dnb_focus",
    "cyberpunk_midtempo": "cyber_ronin",
    "gym": "hardstyle_pr",
    "workout": "workout_hype",
    "motivation": "motivational_anthem",
    "phonk": "drift_phonk_aggressive",
    "brazilian_phonk": "brazilian_phonk_slowed",
    "psytrance": "psytrance_drive",
    "mantra": "shamanic_psy_mantra",
    "shamanic": "shamanic_psy_mantra",
    "trance": "uplifting_trance",
    "techno": "hard_techno_rave",
    "dnb": "neuro_dnb_focus",
    "drum_and_bass": "neuro_dnb_focus",
    "sufi": "sufi_deep_trance",
    "trap": "desi_bass_trap",
    "synthwave": "night_drive_synth",
    "relax": "relaxing_ambient",
    "relaxing": "relaxing_ambient",
    "relaxing_music": "relaxing_ambient",
    "ambient": "relaxing_ambient",
    "meditation": "relaxing_ambient",
    "sleep": "relaxing_ambient",
    "calm": "relaxing_ambient",
    "lofi_relax": "relaxing_ambient",
    "chill": "relaxing_ambient",
}


def _extract_attr_keys(attrs: Tuple[str, ...]) -> List[str]:
    found: List[str] = []
    for mod_name in ("studio.config.presets", "studio.config.settings"):
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            continue
        for attr in attrs:
            val = getattr(mod, attr, None)
            if isinstance(val, dict):
                found.extend(str(k).strip() for k in val.keys() if str(k).strip())
            elif isinstance(val, (list, tuple, set)):
                found.extend(str(k).strip() for k in val if str(k).strip())
    return list(dict.fromkeys(found))


def get_valid_styles(mode: Optional[str] = "create") -> Tuple[str, ...]:
    """
    Returns CLI-verified + dynamic registry style presets scoped by workflow mode:
    - 'create': CREATE_PRESETS + registry create styles
    - 'remix': REMIX_PRESETS / STYLE_PRESETS + registry remix styles
    - 'mashup': registry mashup styles
    - None / 'all': combined deduplicated list
    """
    from studio.services.music_registry import get_default_registry

    reg = get_default_registry()

    if mode == "create":
        found = _extract_attr_keys(("CREATE_PRESETS",)) or list(KNOWN_CREATE_STYLES)
        reg_styles = [s.id for s in reg.list_styles(mode="create")]
        return tuple(dict.fromkeys([*found, *reg_styles]))

    if mode == "remix":
        found = _extract_attr_keys(("REMIX_PRESETS", "STYLE_PRESETS")) or list(KNOWN_REMIX_STYLES)
        reg_styles = [s.id for s in reg.list_styles(mode="remix")]
        return tuple(dict.fromkeys([*found, *reg_styles]))

    if mode == "mashup":
        reg_styles = [s.id for s in reg.list_styles(mode="mashup")]
        found_remix = _extract_attr_keys(("REMIX_PRESETS", "STYLE_PRESETS")) or list(KNOWN_REMIX_STYLES)
        return tuple(dict.fromkeys([*reg_styles, *found_remix]))

    create_keys = _extract_attr_keys(("CREATE_PRESETS",)) or list(KNOWN_CREATE_STYLES)
    remix_keys = _extract_attr_keys(("REMIX_PRESETS", "STYLE_PRESETS")) or list(KNOWN_REMIX_STYLES)
    reg_all = [s.id for s in reg.list_styles()]
    return tuple(dict.fromkeys([*create_keys, *remix_keys, *reg_all]))



def normalize_style(
    raw_style: Optional[str],
    valid_styles: Optional[Iterable[str]] = None,
    mode: Optional[str] = "create",
    default: str = "shamanic_psy_mantra",
) -> Tuple[str, str]:
    """
    Validates raw_style against allowed CLI choices for the given mode.
    Returns (valid_style, extra_prompt_notes).

    Example:
      'drift_phonk_aggressive, air boost 10kHz'
      -> ('drift_phonk_aggressive', 'air boost 10kHz')
    """
    choices = tuple(valid_styles) if valid_styles else get_valid_styles(mode=mode)
    choice_map = {c.lower(): c for c in choices}
    fallback = choice_map.get(default.lower(), choices[0])

    raw = str(raw_style or "").strip()
    if not raw:
        return fallback, ""

    # 1. Exact match
    if raw.lower() in choice_map:
        return choice_map[raw.lower()], ""

    # 2. Split on delimiter (comma / pipe / semicolon / slash) to rescue valid preset + EQ/mix tail
    parts = [p.strip() for p in re.split(r"[,;|/]+", raw) if p.strip()]
    if parts:
        first_slug = re.sub(r"[^a-z0-9]+", "_", parts[0].lower()).strip("_")
        extra = ", ".join(parts[1:]).strip()
        if parts[0].lower() in choice_map:
            return choice_map[parts[0].lower()], extra
        if first_slug in choice_map:
            return choice_map[first_slug], extra
        if first_slug in STYLE_ALIASES and STYLE_ALIASES[first_slug] in choice_map:
            return choice_map[STYLE_ALIASES[first_slug]], extra

    # 3. Substring match against known valid presets (longest match wins)
    raw_lower = raw.lower()
    raw_slug = re.sub(r"[^a-z0-9]+", "_", raw_lower).strip("_")
    for preset in sorted(choices, key=len, reverse=True):
        if preset.lower() in raw_lower or preset.lower() in raw_slug:
            remainder = re.sub(re.escape(preset), "", raw, flags=re.IGNORECASE).strip(" ,;|-/()")
            return preset, remainder

    # 4. Alias fallback (also maps remix-only names like hardstyle_gym -> hardstyle_pr in create mode)
    for alias, target in STYLE_ALIASES.items():
        if alias in raw_slug and target in choice_map:
            extra = "" if raw_slug == alias else raw
            return choice_map[target], extra

    return fallback, raw
