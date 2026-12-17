"""Constants used by studio.services.track_creation_service."""

from __future__ import annotations

from typing import Dict, Tuple

LANGUAGE_ALIASES: Dict[str, Tuple[str, str, str]] = {
    "sa": (
        "sa",
        "Sanskrit",
        "Write authentic Sanskrit mantras/shlokas/chants (using Romanized Sanskrit or Devanagari) with clear syllabic rhythm; do NOT write English sentences.",
    ),
    "sanskrit": (
        "sa",
        "Sanskrit",
        "Write authentic Sanskrit mantras/shlokas/chants (using Romanized Sanskrit or Devanagari) with clear syllabic rhythm; do NOT write English sentences.",
    ),
    "sankirt": (
        "sa",
        "Sanskrit",
        "Write authentic Sanskrit mantras/shlokas/chants (using Romanized Sanskrit or Devanagari) with clear syllabic rhythm; do NOT write English sentences.",
    ),
    "sanskirt": (
        "sa",
        "Sanskrit",
        "Write authentic Sanskrit mantras/shlokas/chants (using Romanized Sanskrit or Devanagari) with clear syllabic rhythm; do NOT write English sentences.",
    ),
    "hi": (
        "hi",
        "Hindi",
        "Write lyrics in Hindi (Devanagari or Romanized Hindi) matching the mood and beat.",
    ),
    "hinglish": (
        "hinglish",
        "Hinglish (Hindi + English)",
        "Write lyrics naturally blended in Hinglish (Hindi + English) matching the groove.",
    ),
    "pa": ("pa", "Punjabi", "Write lyrics in Punjabi matching the rhythm and hook energy."),
    "punglish": (
        "punglish",
        "Punglish (Punjabi + English)",
        "Write lyrics in Punglish (Punjabi + English) with strong rhythmic hooks.",
    ),
    "ta": ("ta", "Tamil", "Write lyrics in Tamil matching the rhythm and hook cadence."),
    "te": ("te", "Telugu", "Write lyrics in Telugu matching the rhythm and hook cadence."),
    "mr": ("mr", "Marathi", "Write lyrics in Marathi matching the rhythm and hook cadence."),
    "bn": ("bn", "Bengali", "Write lyrics in Bengali matching the rhythm and hook cadence."),
    "gu": ("gu", "Gujarati", "Write lyrics in Gujarati matching the rhythm and hook cadence."),
    "bho": ("bho", "Bhojpuri", "Write lyrics in Bhojpuri matching the rhythm and hook cadence."),
    "hr": ("hr", "Haryanvi", "Write lyrics in Haryanvi matching the rhythm and hook cadence."),
    "es": ("es", "Spanish", "Write lyrics in Spanish matching the rhythm and phrasing."),
    "ar": ("ar", "Arabic", "Write lyrics in Arabic matching the rhythm and phrasing."),
    "ja": ("ja", "Japanese", "Write lyrics in Japanese matching the rhythm and phrasing."),
    "ko": ("ko", "Korean", "Write lyrics in Korean matching the rhythm and phrasing."),
    "en": ("en", "English", "Write lyrics in English matching the mood, tempo, and arrangement."),
}
