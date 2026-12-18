from __future__ import annotations

from pathlib import Path

from studio.services.ai_metadata_seo_service import generate_ai_release_package
from studio.services.language_style_registry import MusicRegistryService
from studio.services.reference_intake_service import (
    build_three_minute_arrangement,
    infer_musical_cues_from_text,
)


def test_registry_intake_and_release_package(
    music_registry: MusicRegistryService,
    tmp_path: Path,
) -> None:
    assert len(music_registry.list_languages()) > 0
    assert len(music_registry.list_styles()) > 0

    custom_lang = music_registry.upsert_language({"code": "custom_skt", "label": "Custom Sanskrit"})
    assert custom_lang.code == "custom_skt"

    custom_style = music_registry.upsert_style({
        "label": "High Voltage Rave",
        "bpm_min": 130,
        "bpm_max": 160,
        "default_bpm": 148,
    })
    assert custom_style.default_bpm == 148

    cues = infer_musical_cues_from_text("aggressive hardstyle 150 bpm", registry=music_registry)
    assert cues["bpm"] == 150.0

    sections = build_three_minute_arrangement(bpm=128.0, target_duration_sec=180)
    assert len(sections) >= 5
    assert abs(sections[-1].end_sec - 180.0) < 1.0

    ver_dir = tmp_path / "output" / "demo_track" / "demo_track_v1"
    pkg = generate_ai_release_package(
        spec_dict={
            "title": "Demo Track",
            "slug": "demo_track",
            "style": "hard_techno_industrial",
            "bpm": 150,
            "key": "F minor",
            "lang": "en",
        },
        workflow_mode="create",
        output_dir=tmp_path / "output",
        base_slug="demo_track",
        version_dir=ver_dir,
        version=1,
        embed_into_files=False,
    )
    assert "seo_report" in pkg and "metadata_record" in pkg
