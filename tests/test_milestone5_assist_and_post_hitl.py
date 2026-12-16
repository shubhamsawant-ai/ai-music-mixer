import json
from pathlib import Path
import numpy as np
from fastapi.testclient import TestClient
from scipy.io import wavfile

from studio.cockpit.api import create_app
from studio.models.agent_state import TrackSpec
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.trend_service import TrendResearchService


def _write_wav(path: Path, strong_bass: bool = True) -> Path:
    sr = 22050
    t = np.linspace(0, 4.0, int(sr * 4.0), endpoint=False)
    beat_env = 0.5 + 0.5 * np.sin(2 * np.pi * (148.0 / 60.0) * t)
    sig = (
        0.45 * np.sin(2 * np.pi * 65.0 * t) * beat_env + 0.15 * np.sin(2 * np.pi * 880.0 * t) * (beat_env ** 4)
        if strong_bass
        else 0.3 * np.sin(2 * np.pi * 3000.0 * t)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(path), sr, (sig * 32767).astype(np.int16))
    return path


def _mock_llm(system_prompt: str, user_payload: str) -> str:
    if "music trend analyst" in system_prompt:
        return json.dumps({
            "query": "ai test",
            "reference_tracks": ["Ref A"],
            "target_bpm_range": [144, 150],
            "dominant_subgenres": ["shamanic_psy_mantra"],
            "vocal_cadence_notes": "tight rapid syllables",
            "drop_structure_notes": "hard rolling sub drop",
            "hook_motifs": ["rolling sub bass", "percussive chant"],
        })
    if "song" in system_prompt and "TrackSpec" in system_prompt:
        return json.dumps({
            "spec": {
                "mode": "create",
                "slug": "ai_generated_track",
                "title": "AI Generated Track",
                "style": "shamanic_psy_mantra",
                "bpm": 148,
                "key": "Eb minor",
                "lang": "hi",
                "voice_type": "male",
                "voice": "rapid staccato male chant with unison chorus",
                "prompt": "aggressive shamanic psytrance phonk, 148 BPM, Eb minor, rolling sub bass",
                "lyrics_text": "[Intro]\n[Instrumental]\n\n[Verse 1]\nAgni jaley raat mein\nDhadkan tez saath mein\n\n[Drop 1]\n[Instrumental]\n",
                "video_mode": "psy_vortex",
            },
            "hook_options": ["Agni jaley! (Hey!)", "Tez raftaar! (Go!)", "Shakti pulse!"],
        })
    if "lyricist" in system_prompt:
        return json.dumps({
            "lyrics_text": "[Intro]\n[Instrumental]\n\n[Verse 1]\nUth ja abhi, shor macha\nBeat pe aaj, aag laga\n\n[Drop 1]\n[Instrumental]\n",
            "voice_suggestion": "sharp rapid Hinglish male chant with tight backing shouts",
            "hook_options": ["Shor macha! (Aag!)", "Beat pe vaar!", "Rukna nahi!"],
        })
    return json.dumps({"score": 8.5, "issues": [], "fix_instructions": ""})


def _build_client(tmp_path: Path, llm_fn=None):
    renders = []

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        renders.append((spec.title, spec.bpm, spec.style))
        wav = _write_wav(
            tmp_path / "output" / spec.slug / f"{spec.slug}_master.wav",
            strong_bass=(len(renders) >= 2),
        )
        return {"master_wav": str(wav)}

    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=llm_fn),
        llm_fn=llm_fn,
        render_audio_fn=fake_render,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=tmp_path / "output",
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    app = create_app(
        orchestrator=orch,
        output_dir=tmp_path / "output",
        cover_dir=tmp_path / "cover_image",
        static_dir=Path("studio/cockpit/static"),
    )
    return TestClient(app), orch, renders


def test_assist_returns_503_when_no_llm_configured(tmp_path: Path):
    client, orch, _ = _build_client(tmp_path, llm_fn=None)
    try:
        r = client.post("/api/assist/lyrics", json={"mood": "dark gym phonk"})
        assert r.status_code == 503
        assert "No AI model is connected" in r.json()["detail"]
    finally:
        orch.close()


def test_assist_spec_and_lyrics_use_real_llm(tmp_path: Path):
    client, orch, _ = _build_client(tmp_path, llm_fn=_mock_llm)
    try:
        r_spec = client.post(
            "/api/assist/spec",
            json={
                "mood": "Dark Hinglish gym phonk",
                "current_overrides": {"bpm": 150, "title": "Custom Override Title"},
            },
        )
        assert r_spec.status_code == 200
        body = r_spec.json()
        assert body["source"] == "llm"
        assert body["spec"]["bpm"] == 150
        assert body["spec"]["title"] == "Custom Override Title"
        assert "Agni jaley" in body["spec"]["lyrics_text"]

        r_lyr = client.post(
            "/api/assist/lyrics",
            json={"mood": "Hinglish workout bass", "bpm": 144, "lang": "hi"},
        )
        assert r_lyr.status_code == 200
        lyr = r_lyr.json()
        assert lyr["source"] == "llm"
        assert "Shor macha" in lyr["hook_options"][0]
    finally:
        orch.close()


def test_two_stage_pre_and_post_approval_with_rerender(tmp_path: Path):
    client, orch, renders = _build_client(tmp_path, llm_fn=None)
    try:
        r1 = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Fast Om Mangalam psytrance",
                "auto_approve": False,
                "pause_after_render": True,
                "thread_id": "two_stage_1",
                "initial_spec": {"title": "Pre-Launch Custom Title", "bpm": 148},
            },
        )
        d1 = r1.json()
        assert d1["status"] == "awaiting_hitl"
        assert d1["interrupts"][0]["type"] == "spec_review"
        assert d1["state"]["spec"]["title"] == "Pre-Launch Custom Title"

        r2 = client.post("/api/runs/two_stage_1/resume?wait=true", json={"action": "approve"})
        d2 = r2.json()
        assert d2["status"] == "awaiting_hitl"
        assert d2["interrupts"][0]["type"] == "post_render_review"
        suggestions = d2["state"]["post_suggestions"]
        assert any(s["id"] == "boost_sub_kick" for s in suggestions)

        patch = [s for s in suggestions if s["id"] == "boost_sub_kick"][0]["patch"]
        r3 = client.post(
            "/api/runs/two_stage_1/resume?wait=true",
            json={"action": "rerender", "spec": {**patch, "style": "drift_phonk_aggressive"}},
        )
        d3 = r3.json()
        assert d3["status"] == "awaiting_hitl"
        assert d3["state"]["post_verdict"]["passed"] is True
        assert len(renders) == 2

        r4 = client.post("/api/runs/two_stage_1/resume?wait=true", json={"action": "approve"})
        assert r4.json()["status"] == "completed"
    finally:
        orch.close()
