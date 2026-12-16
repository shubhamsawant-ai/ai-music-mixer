from __future__ import annotations

import tempfile
from pathlib import Path

from studio.config.presets import CREATE_PRESETS
from studio.utils.prompt_builder import resolve_lyrics_and_prompt


def test_instrumental_uses_preset_structure_for_new_presets() -> None:
    preset = CREATE_PRESETS["brazilian_phonk_slowed"]
    prompt, lyrics, has_custom = resolve_lyrics_and_prompt(
        custom_prompt=None,
        inline_lyrics=None,
        lyrics_file=None,
        voice=None,
        voice_type=None,
        lang="auto",
        preset=preset,
    )
    assert not has_custom
    assert "instrumental" in prompt.lower()
    assert "[Drop 1" in lyrics


def test_custom_hindi_lyrics_strips_instrumental_and_adds_hindi_voice() -> None:
    preset = CREATE_PRESETS["desi_bass_trap"]
    with tempfile.TemporaryDirectory() as tmp:
        lfile = Path(tmp) / "hindi.txt"
        lfile.write_text("[Verse 1]\nअंधेरे में जलता दिया", encoding="utf-8")
        prompt, lyrics, has_custom = resolve_lyrics_and_prompt(
            custom_prompt=None,
            inline_lyrics=None,
            lyrics_file=lfile,
            voice=None,
            voice_type="duet",
            lang="hi",
            preset=preset,
        )
    assert has_custom
    assert "instrumental" not in prompt.lower()
    assert "Hindi pronunciation" in prompt
    assert "अंधेरे" in lyrics


def test_explicit_voice_without_lyrics_strips_instrumental() -> None:
    preset = CREATE_PRESETS["sufi_deep_trance"]
    prompt, _, has_custom = resolve_lyrics_and_prompt(
        custom_prompt=None,
        inline_lyrics=None,
        lyrics_file=None,
        voice=None,
        voice_type="male",
        lang="hi",
        preset=preset,
    )
    assert not has_custom
    assert "instrumental" not in prompt.lower()
    assert "Hindi pronunciation" in prompt
