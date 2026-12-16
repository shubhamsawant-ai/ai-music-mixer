from __future__ import annotations

import numpy as np

from studio.helpers.audio_helpers import db_to_gain, ensure_stereo_samples_first, scale_db_to_linear
from studio.helpers.duration_helpers import compute_auto_mashup_duration_sec, format_duration_label
from studio.helpers.text_helpers import clean_slug
from studio.orchestrator.style_utils import get_valid_styles, normalize_style
from studio.orchestrator.version_utils import normalize_cover_filename, strip_version_suffix
from studio.utils.prompt_builder import resolve_lyrics_and_prompt, resolve_voice_description


def test_text_duration_and_audio_helpers() -> None:
    assert clean_slug("  Hello World!! Remix_v2 ") == "hello_world_remix_v2"
    assert compute_auto_mashup_duration_sec([180.0, 240.0]) == 213.0
    assert format_duration_label(195) == "3m 15s"

    assert abs(db_to_gain(0.0) - 1.0) < 1e-6
    assert abs(scale_db_to_linear(6.0) - db_to_gain(6.0)) < 1e-6

    mono = np.ones(16, dtype=np.float32) * 0.5
    stereo = ensure_stereo_samples_first(mono)
    assert stereo.shape == (16, 2)


def test_style_version_and_prompt_utils() -> None:
    styles = get_valid_styles(mode="create")
    assert len(styles) > 0
    norm_style, extra = normalize_style("drift_phonk_aggressive, tight bass", mode="create")
    assert norm_style == "drift_phonk_aggressive"
    assert "tight bass" in extra

    assert strip_version_suffix("my_track_v3") == "my_track"
    assert normalize_cover_filename("cover.png") == "cover_image/cover.png"

    voice = resolve_voice_description(None, "male", "en", {"default_voice": "anthemic vocal"})
    assert len(voice) > 0
    prompt, lyrics, has_custom = resolve_lyrics_and_prompt(
        custom_prompt="driving synth beat",
        inline_lyrics="[Verse 1]\nRise up now",
        lyrics_file=None,
        voice="raspy male vocal",
        voice_type="male",
        lang="en",
        preset={"prompt": "base", "structure": "[Intro]\n[Instrumental]"},
    )
    assert has_custom is True
    assert "raspy male vocal" in prompt
    assert "Rise up now" in lyrics
