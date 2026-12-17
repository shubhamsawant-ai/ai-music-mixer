"""Constants used by studio.services.thumbnail_service."""

from __future__ import annotations

from typing import Any, Dict

CATEGORY_THEMES: Dict[str, Dict[str, Any]] = {
    "gym": {
        "bg_top": (18, 10, 14),
        "bg_bottom": (8, 10, 18),
        "accent": (255, 84, 32),
        "glow": (0, 212, 255),
        "default_sub": "HEAVY WORKOUT MOTIVATION",
        "default_tag": "BASS BOOSTED",
    },
    "relax": {
        "bg_top": (12, 24, 38),
        "bg_bottom": (8, 14, 24),
        "accent": (88, 214, 198),
        "glow": (124, 156, 255),
        "default_sub": "CALM AMBIENT & STRESS RELIEF",
        "default_tag": "DEEP RELAX",
    },
    "focus": {
        "bg_top": (10, 16, 30),
        "bg_bottom": (6, 10, 18),
        "accent": (56, 189, 248),
        "glow": (129, 140, 248),
        "default_sub": "DEEP FLOW STATE MUSIC",
        "default_tag": "STUDY & CODING",
    },
    "spiritual_mantra": {
        "bg_top": (28, 14, 10),
        "bg_bottom": (10, 8, 18),
        "accent": (255, 174, 52),
        "glow": (224, 88, 255),
        "default_sub": "SHAMANIC PSYTRANCE MANTRA",
        "default_tag": "TRANCE CHANT",
    },
    "club_party": {
        "bg_top": (24, 10, 34),
        "bg_bottom": (8, 10, 20),
        "accent": (244, 63, 94),
        "glow": (56, 189, 248),
        "default_sub": "HIGH ENERGY CLUB MIX",
        "default_tag": "BASS BOOSTED",
    },
    "cinematic_motivation": {
        "bg_top": (14, 16, 32),
        "bg_bottom": (8, 10, 18),
        "accent": (251, 146, 60),
        "glow": (96, 165, 250),
        "default_sub": "UPLIFTING ANTHEM MIX",
        "default_tag": "EPIC SOUND",
    },
}


FONT_CANDIDATES_BOLD = [
    "/System/Library/Fonts/Supplemental/Impact.ttf",
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


FONT_CANDIDATES_REG = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Trebuchet MS Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
