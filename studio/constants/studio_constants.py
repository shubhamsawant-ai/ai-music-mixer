from __future__ import annotations

from typing import Dict, Set, Tuple

DEFAULT_SAMPLE_RATE: int = 44100
AUDIO_EXTENSIONS: Set[str] = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac"}

AGGRESSIVE_CUES: Set[str] = {
    "aggressive",
    "heavy",
    "distorted",
    "raw",
    "hard",
    "intense",
    "high-energy",
    "phonk",
    "hardstyle",
    "techno",
    "tandav",
    "hype",
    "gym",
}

LANGUAGE_ALIASES: Dict[str, Tuple[str, str, str]] = {
    "sa": ("sa", "Sanskrit", "Write authentic Sanskrit mantras/shlokas/chants with clear syllabic rhythm; do NOT write English sentences."),
    "sanskrit": ("sa", "Sanskrit", "Write authentic Sanskrit mantras/shlokas/chants with clear syllabic rhythm; do NOT write English sentences."),
    "sankirt": ("sa", "Sanskrit", "Write authentic Sanskrit mantras/shlokas/chants with clear syllabic rhythm; do NOT write English sentences."),
    "sanskirt": ("sa", "Sanskrit", "Write authentic Sanskrit mantras/shlokas/chants with clear syllabic rhythm; do NOT write English sentences."),
    "hi": ("hi", "Hindi", "Write lyrics in Hindi matching the mood and beat."),
    "hinglish": ("hinglish", "Hinglish (Hindi + English)", "Write lyrics naturally blended in Hinglish matching the groove."),
    "pa": ("pa", "Punjabi", "Write lyrics in Punjabi matching the rhythm and hook energy."),
    "punglish": ("punglish", "Punglish (Punjabi + English)", "Write lyrics in Punglish with strong rhythmic hooks."),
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

NOTE_TO_PITCH_CLASS: Dict[str, int] = {
    "C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3,
    "E": 4, "F": 5, "F#": 6, "GB": 6, "G": 7, "G#": 8,
    "AB": 8, "A": 9, "A#": 10, "BB": 10, "B": 11,
}
