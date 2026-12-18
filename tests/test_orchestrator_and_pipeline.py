from __future__ import annotations

from pathlib import Path

import numpy as np

from studio.models.agent_state import TrackSpec
from studio.orchestrator.category_blueprints import detect_category, get_category_blueprint, list_categories
from studio.helpers.workflow_nodes_helpers import default_draft_spec, sanitize_spec_dict
from studio.orchestrator.quality_evaluators import validate_track_spec
from studio.pipeline.audio_analysis import analyze_audio
from studio.pipeline.audio_io import sanitize_audio
from studio.orchestrator.pipeline_adapter import StudioAdapter
from studio.services.trend_research_service import TrendResearchService


def test_orchestrator_blueprints_evaluators_and_nodes(tmp_path: Path) -> None:
    cats = list_categories()
    assert len(cats) >= 4
    cid = detect_category("gym pr workout motivation")
    bp = get_category_blueprint(cid)
    assert bp["id"] == cid

    brief = TrendResearchService(cache_path=tmp_path / "trend_cache.json").research("gym phonk")
    draft = default_draft_spec("gym phonk", "create", brief, None)
    ok, issues = validate_track_spec(draft)
    assert isinstance(ok, bool) and isinstance(issues, list)

    sanitized = sanitize_spec_dict({"style": "hardstyle_pr", "bpm": 150, "prompt": "punchy kick, no slow pads"})
    assert "no slow" not in sanitized["prompt"].lower()


def test_pipeline_audio_sanitizer_and_analyzer() -> None:
    sr = 22050
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
    stereo = np.stack([0.3 * np.sin(2 * np.pi * 110 * t), 0.3 * np.sin(2 * np.pi * 110 * t)], axis=0)
    clean = sanitize_audio(stereo)
    assert clean.shape == (2, sr * 2)
    dna = analyze_audio(clean, sr)
    assert dna.duration_sec > 1.5


def test_video_adapter_renders_the_requested_version(tmp_path: Path, monkeypatch) -> None:
    output_dir = tmp_path / "output"
    slug = "versioned_track"
    v1_dir = output_dir / slug / f"{slug}_v1"
    v2_dir = output_dir / slug / f"{slug}_v2"
    v1_dir.mkdir(parents=True)
    v2_dir.mkdir(parents=True)
    v1_wav = v1_dir / f"{slug}_master.wav"
    v2_wav = v2_dir / f"{slug}_master.wav"
    v1_wav.write_bytes(b"v1")
    v2_wav.write_bytes(b"v2")

    adapter = StudioAdapter(project_root=tmp_path, output_dir=output_dir)

    def fake_run_cmd(command: list[str]) -> str:
        cover_path = Path(command[command.index("--cover") + 1])
        assert cover_path.is_file()
        output_path = Path(command[command.index("--out") + 1])
        output_path.write_bytes(b"video")
        return "rendered"

    monkeypatch.setattr(adapter, "_run_cmd", fake_run_cmd)
    rendered = adapter.render_video(slug=slug, version=1, mode="radial")

    assert rendered["master_wav"] == str(v1_wav.resolve())
    assert Path(rendered["video_mp4"]).parent == v1_dir.resolve()
    assert Path(rendered["cover_path"]).is_file()
