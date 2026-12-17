"""Constants used by studio.orchestrator.style_normalizer."""

from __future__ import annotations

from typing import Tuple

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
