"""Constants used by studio.orchestrator.ai_assistant."""

from __future__ import annotations

import re

ALLOWED_SPEC_PATCH_KEYS = {
    "title",
    "style",
    "bpm",
    "key",
    "duration",
    "steps",
    "target_lufs",
    "lang",
    "voice_type",
    "video_mode",
    "voice",
    "prompt",
    "lyrics_text",
}


PAUSE_PHRASE_RE = re.compile(
    r",?\s*\b(?:abrupt\s+pre-drop\s+pause|pre-drop\s+pause|dramatic\s+pause|silent\s+pause|long\s+pause|extended\s+silence)\b",
    flags=re.IGNORECASE,
)


BPM_CLAUSE_RE = re.compile(r"^\d{2,3}\s*bpm$", flags=re.IGNORECASE)


KEY_CLAUSE_RE = re.compile(r"^[A-G](?:#|b)?\s+(?:major|minor)$", flags=re.IGNORECASE)


META_ACTION_RE = re.compile(
    r"^(?:eliminate|fix|correct|update|remove|reduce|increase|adjust|push|tune|make)\s+",
    flags=re.IGNORECASE,
)


RELAX_CONFLICT_RE = re.compile(
    r"\b(?:hardstyle|distorted|reverse bass|gated kick|aggressive|phonk|rave|stadium festival|snare rolls?|club master|gym|workout)\b",
    flags=re.IGNORECASE,
)
