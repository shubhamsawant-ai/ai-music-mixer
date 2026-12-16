from __future__ import annotations

from pathlib import Path

import numpy as np

from studio.models.agent_state import TrackSpec
from studio.orchestrator.category_blueprints import detect_category, get_category_blueprint, list_categories
from studio.orchestrator.evaluators import validate_track_spec
from studio.orchestrator.nodes import _default_draft_spec, _sanitize_spec_dict
from studio.pipeline.analyzer import analyze_audio
from studio.pipeline.audio_io import sanitize_audio
from studio.services.trend_service import TrendResearchService


def test_orchestrator_blueprints_evaluators_and_nodes(tmp_path: Path) -> None:
    cats = list_categories()
    assert len(cats) >= 4
    cid = detect_category("gym pr workout motivation")
    bp = get_category_blueprint(cid)
    assert bp["id"] == cid

    brief = TrendResearchService(cache_path=tmp_path / "trend_cache.json").research("gym phonk")
    draft = _default_draft_spec("gym phonk", "create", brief, None)
    ok, issues = validate_track_spec(draft)
    assert isinstance(ok, bool) and isinstance(issues, list)

    sanitized = _sanitize_spec_dict({"style": "hardstyle_pr", "bpm": 150, "prompt": "punchy kick, no slow pads"})
    assert "no slow" not in sanitized["prompt"].lower()


def test_pipeline_audio_sanitizer_and_analyzer() -> None:
    sr = 22050
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
    stereo = np.stack([0.3 * np.sin(2 * np.pi * 110 * t), 0.3 * np.sin(2 * np.pi * 110 * t)], axis=0)
    clean = sanitize_audio(stereo)
    assert clean.shape == (2, sr * 2)
    dna = analyze_audio(clean, sr)
    assert dna.duration_sec > 1.5
