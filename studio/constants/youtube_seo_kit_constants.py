"""Constants used by studio.services.youtube_seo_kit_service."""

from __future__ import annotations

import re

SECTION_RE = re.compile(
    r"^\[((?:intro\vert{}verse\vert{}pre-?chorus\vert{}chorus\vert{}hook\vert{}build-?up\vert{}drop\vert{}bridge\vert{}breakdown\vert{}outro\vert{}refrain\vert{}interlude)[^\]]*)\]$",
    flags=re.IGNORECASE,
)


TIMESTAMP_RE = re.compile(r"\b\d{1,2}:\d{2}\b")


HASHTAG_RE = re.compile(r"#[A-Za-z0-9_]+")


HOOK_TRIGGERS = (
    "bpm",
    "mix",
    "anthem",
    "remix",
    "bass",
    "workout",
    "gym",
    "phonk",
    "trance",
    "psytrance",
    "club",
    "dj",
    "chill",
    "ambient",
    "official",
    "beats",
    "rap",
    "hardstyle",
    "focus",
    "motivation",
    "|",
    "[",
)


CTA_WORDS = ("subscribe", "like", "comment", "playlist", "share", "follow", "stream", "save")


STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
    "into",
    "your",
    "music",
    "song",
    "track",
    "audio",
    "video",
    "youtube",
    "official",
    "full",
    "new",
    "best",
    "mix",
    "type",
    "beat",
    "beats",
    "2025",
    "2026",
}
