from pathlib import Path
import json
import numpy as np
from scipy.io import wavfile

from studio.models.agent_state import TrackSpec
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.trend_service import TrendResearchService


def _write_test_wav(path: Path, strong_bass: bool = True) -> Path:
    sr = 22050
    t = np.linspace(0, 5.0, int(sr * 5.0), endpoint=False)
    beat_env = 0.5 + 0.5 * np.sin(2 * np.pi * (148.0 / 60.0) * t)
    if strong_bass:
        sig = 0.45 * np.sin(2 * np.pi * 65.0 * t) * beat_env + 0.15 * np.sin(2 * np.pi * 880.0 * t) * (beat_env ** 4)
    else:
        # Thin high-only tone -> triggers low sub_bass_ratio failure on post-judge
        sig = 0.35 * np.sin(2 * np.pi * 3200.0 * t)
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(path), sr, (sig * 32767).astype(np.int16))
    return path


def _make_orchestrator(tmp_path: Path, render_fn, llm_fn=None) -> MusicOrchestrator:
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=llm_fn),
        llm_fn=llm_fn,
        render_audio_fn=render_fn,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=tmp_path / "output",
        max_spec_retries=2,
        max_audio_retries=1,
    )
    return MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")


def test_auto_approve_end_to_end_creates_track_json(tmp_path: Path):
    def fake_render(spec: TrackSpec, lyrics_path: Path):
        wav = _write_test_wav(tmp_path / "output" / spec.slug / f"{spec.slug}_master.wav", strong_bass=True)
        return {"master_wav": str(wav)}

    orch = _make_orchestrator(tmp_path, fake_render)
    try:
        result = orch.start_run(
            user_intent="Fast Om Mangalam shamanic psytrance phonk",
            auto_approve=True,
            thread_id="thread_auto_1",
        )
        assert result["status"] == "completed"
        assert result["pre_verdict"]["passed"] is True
        assert result["post_verdict"]["passed"] is True
        track_json = Path(result["artifacts"]["track_json"])
        assert track_json.exists()
        saved = json.loads(track_json.read_text(encoding="utf-8"))
        assert saved["thread_id"] == "thread_auto_1"
        assert "thread_auto_1" in orch.list_threads()
    finally:
        orch.close()


def test_hitl_interrupt_and_resume_with_human_edit(tmp_path: Path):
    seen_titles = []

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        seen_titles.append(spec.title)
        wav = _write_test_wav(tmp_path / "output" / spec.slug / f"{spec.slug}_master.wav", strong_bass=True)
        return {"master_wav": str(wav)}

    orch = _make_orchestrator(tmp_path, fake_render)
    try:
        paused = orch.start_run(
            user_intent="Sanatani Om mantra psytrance",
            auto_approve=False,
            thread_id="thread_hitl_1",
        )
        assert "__interrupt__" in paused
        assert seen_titles == []  # Must NOT render before approval

        state_before = orch.get_state("thread_hitl_1")
        assert len(state_before["interrupts"]) == 1

        resumed = orch.resume_run(
            "thread_hitl_1",
            {"action": "edit", "spec": {"title": "Om Mangalam (Human Approved Cut)"}},
        )
        assert resumed["status"] == "completed"
        assert seen_titles == ["Om Mangalam (Human Approved Cut)"]
    finally:
        orch.close()


def test_pre_judge_retry_loop_self_heals_bad_llm_draft(tmp_path: Path):
    calls = {"draft": 0}

    def mock_llm(system_prompt: str, user_payload: str) -> str:
        if "music trend analyst" in system_prompt:
            return json.dumps({
                "query": "om phonk",
                "reference_tracks": ["Sanatani phonk"],
                "target_bpm_range": [144, 150],
                "dominant_subgenres": ["shamanic_psy_mantra"],
                "vocal_cadence_notes": "fast staccato chant",
                "drop_structure_notes": "heavy sub drop",
                "hook_motifs": ["rolling sub bass"],
            })
        if "drafting a TrackSpec" in system_prompt:
            calls["draft"] += 1
            bad_prompt = (
                "fast psytrance, 148 BPM, no slow ambient pads"
                if calls["draft"] == 1
                else "fast relentless shamanic psytrance phonk, 148 BPM, Eb minor, rolling sub bass"
            )
            return json.dumps({
                "mode": "create",
                "slug": "om_retry_test",
                "title": "Om Retry Test",
                "style": "shamanic_psy_mantra",
                "bpm": 148,
                "key": "Eb minor",
                "voice": "fast staccato male chant",
                "prompt": bad_prompt,
                "lyrics_text": "[Intro]\n[Instrumental]\n\n[Verse 1]\nOm Mangalam Ta-ka-di-mi\n",
                "video_mode": "psy_vortex",
            })
        return json.dumps({"score": 8.8, "issues": [], "fix_instructions": ""})

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        wav = _write_test_wav(tmp_path / "output" / spec.slug / f"{spec.slug}_master.wav", strong_bass=True)
        return {"master_wav": str(wav)}

    orch = _make_orchestrator(tmp_path, fake_render, llm_fn=mock_llm)
    try:
        result = orch.start_run(
            user_intent="Fast Om phonk",
            auto_approve=True,
            thread_id="thread_retry_1",
        )
        assert calls["draft"] == 2
        assert result["spec_retries"] == 1
        assert result["pre_verdict"]["passed"] is True
        assert result["status"] == "completed"
    finally:
        orch.close()


def test_post_judge_bounded_retry_caps_at_max_audio_retries(tmp_path: Path):
    render_count = {"n": 0}

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        render_count["n"] += 1
        # Attempt 1 has weak bass, attempt 2 succeeds
        wav = _write_test_wav(
            tmp_path / "output" / spec.slug / f"{spec.slug}_master.wav",
            strong_bass=(render_count["n"] >= 2),
        )
        return {"master_wav": str(wav)}

    orch = _make_orchestrator(tmp_path, fake_render)
    try:
        result = orch.start_run(
            user_intent="Aggressive Om psytrance",
            auto_approve=True,
            thread_id="thread_audio_retry_1",
        )
        assert render_count["n"] == 2
        assert result["audio_retries"] == 1
        assert result["post_verdict"]["passed"] is True
        assert result["status"] == "completed"
    finally:
        orch.close()
