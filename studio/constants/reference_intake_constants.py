"""Constants used by studio.services.reference_intake_service."""

from __future__ import annotations

import re
from typing import List, Tuple

YT_URL_RE = re.compile(
    r"(https?://(?:www\.|m\.|music\.)?(?:youtube\.com/(?:watch\?[^\s]+|shorts/[^\s]+)|youtu\.be/[^\s]+))",
    flags=re.IGNORECASE,
)


ANY_URL_RE = re.compile(r"https?://\S+", flags=re.IGNORECASE)


BPM_RE = re.compile(r"\b(6\d|7\d|8\d|9\d|1\d\d|200)\s*bpm\b", flags=re.IGNORECASE)


KEY_RE = re.compile(r"\b([A-G][#b]?)\s*(major|minor|maj|min)\b", flags=re.IGNORECASE)


DURATION_MIN_RE = re.compile(r"\b([1-6](?:\.\d)?)\s*(?:min|mins|minute|minutes)\b", flags=re.IGNORECASE)


STYLE_KEYWORDS: List[Tuple[str, str]] = [
    ("bollywood", "bollywood_club_mashup"),
    ("bhangra", "punjabi_bhangra_edm"),
    ("punjabi", "punjabi_bhangra_edm"),
    ("sufi", "sufi_deep_house"),
    ("deep house", "sufi_deep_house"),
    ("lofi", "lofi_vocal_flip"),
    ("lo-fi", "lofi_vocal_flip"),
    ("slowed", "lofi_vocal_flip"),
    ("phonk", "dark_brazilian_phonk"),
    ("trance", "uplifting_vocal_trance"),
    ("afro", "afro_desi_groove"),
    ("hip hop", "hinglish_hiphop_hustle"),
    ("hip-hop", "hinglish_hiphop_hustle"),
    ("rap", "hinglish_hiphop_hustle"),
    ("synthwave", "synthwave_vocal_remix"),
    ("retro", "synthwave_vocal_remix"),
    ("bhakti", "bhakti_ambient_chill"),
    ("mantra", "bhakti_ambient_chill"),
    ("meditation", "bhakti_ambient_chill"),
    ("devotional", "bhakti_ambient_chill"),
    ("hardstyle", "hardstyle_vocal_anthem"),
    ("hard techno", "hardstyle_vocal_anthem"),
    ("techno", "hardstyle_vocal_anthem"),
    ("aggressive", "dark_brazilian_phonk"),
    ("gym", "hardstyle_vocal_anthem"),
    ("trap", "desi_bass_trap"),
    ("desi bass", "desi_bass_trap"),
]


LANG_KEYWORDS: List[Tuple[str, str]] = [
    ("hinglish", "hinglish"),
    ("punglish", "punglish"),
    ("punjabi", "pa"),
    ("hindi", "hi"),
    ("bhojpuri", "bho"),
    ("tamil", "ta"),
    ("telugu", "te"),
    ("marathi", "mr"),
    ("bengali", "bn"),
    ("gujarati", "gu"),
    ("haryanvi", "hr"),
    ("sanskrit", "sa"),
    ("sankirt", "sa"),
    ("sanskirt", "sa"),
    ("spanish", "es"),
    ("arabic", "ar"),
    ("japanese", "ja"),
    ("korean", "ko"),
    ("instrumental", "instrumental"),
    ("english", "en"),
]
