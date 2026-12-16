from __future__ import annotations

import re

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from studio.config.presets import VOICE_PRESETS


def resolve_voice_description(
    voice: Optional[str],
    voice_type: Optional[str],
    lang: str,
    preset: Dict[str, Any],
) -> str:
    """Resolves explicit --voice, --voice-type shortcut, or preset default."""
    if voice:
        return voice

    if voice_type and voice_type in VOICE_PRESETS:
        lang_key = "hi" if (lang or "").lower() == "hi" else "default"
        return VOICE_PRESETS[voice_type].get(lang_key, VOICE_PRESETS[voice_type]["default"])

    return preset.get("default_voice", "soaring emotional EDM lead vocal")


def resolve_lyrics_and_prompt(
    custom_prompt: Optional[str],
    inline_lyrics: Optional[str],
    lyrics_file: Optional[Path],
    voice: Optional[str],
    voice_type: Optional[str],
    lang: str,
    preset: Dict[str, Any],
) -> Tuple[str, str, bool]:
    """Builds final (prompt, lyrics, has_custom_lyrics) with automatic instrumental stripping."""
    prompt = custom_prompt or preset["prompt"]
    has_custom_lyrics = bool(lyrics_file or inline_lyrics)

    if lyrics_file:
        if not lyrics_file.exists():
            raise FileNotFoundError(f"Lyrics file not found: {lyrics_file}")
        lyrics = lyrics_file.read_text(encoding="utf-8").strip()
    elif inline_lyrics is not None:
        lyrics = inline_lyrics
    else:
        lyrics = preset["structure"]

    voice_desc = resolve_voice_description(voice, voice_type, lang, preset)
    explicit_voice = bool(voice or voice_type)

    if has_custom_lyrics or explicit_voice:
        prompt = re.sub(r"\binstrumental\b", "", prompt, flags=re.IGNORECASE)
        prompt = re.sub(r"\s*,\s*,+", ", ", prompt)
        prompt = re.sub(r"^\s*,\s*|\s*,\s*$", "", prompt).strip()
        if voice_desc and voice_desc.lower() not in prompt.lower():
            prompt = f"{prompt}, {voice_desc}" if prompt else voice_desc

    return prompt, lyrics, has_custom_lyrics
