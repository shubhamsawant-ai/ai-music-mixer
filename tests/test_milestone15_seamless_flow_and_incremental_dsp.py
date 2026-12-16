from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.fx_engine import set_default_fx_registry_path
from studio.services.music_registry import set_default_registry_path
from studio.services.seamless_flow_engine import extend_to_target_flow, patch_audio_window
from studio.services.trend_service import TrendResearchService


def _write_musical_wav(path: Path, duration_sec: float = 6.0, sr: int = 44100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(duration_sec * sr)
    t = np.linspace(0.0, duration_sec, n, endpoint=False, dtype=np.float32)
    # Kick pulse at 120 BPM (2 Hz) + harmonic chord
    pulse = 0.55 + 0.45 * np.maximum(0.0, np.sin(2.0 * np.pi * 2.0 * t))
    left = (0.18 * np.sin(2.0 * np.pi * 220.0 * t) + 0.12 * np.sin(2.0 * np.pi * 330.0 * t)) * pulse
    right = (0.18 * np.sin(2.0 * np.pi * 220.0 * t + 0.2) + 0.12 * np.sin(2.0 * np.pi * 440.0 * t)) * pulse
    sf.write(str(path), np.stack([left, right], axis=1).astype(np.float32), sr, subtype="PCM_16")
    return path


def test_seamless_three_minute_extension_and_window_patch_math():
    sr = 22050
    n = int(12.0 * sr)
    t = np.linspace(0.0, 12.0, n, endpoint=False, dtype=np.float32)
    base = np.stack([0.25 * np.sin(2 * np.pi * 220 * t), 0.25 * np.sin(2 * np.pi * 330 * t)], axis=1)

    # Extend 12s phrase seamlessly to full 180s (3 minutes)
    extended = extend_to_target_flow(base, sr, bpm=120.0, target_duration_sec=180.0)
    assert extended.shape == (180 * sr, 2)
    assert np.all(np.isfinite(extended))
    assert float(np.sqrt(np.mean(extended ** 2))) > 0.05

    # Partial window splice preserves untouched audio outside [4.0, 8.0]
    replacement = np.zeros((4 * sr, 2), dtype=np.float32)
    patched = patch_audio_window(base, replacement, sr, start_sec=4.0, end_sec=8.0, crossfade_sec=0.1)
    assert np.allclose(patched[: int(3.8 * sr)], base[: int(3.8 * sr)], atol=1e-6)
    assert np.allclose(patched[int(8.2 * sr) :], base[int(8.2 * sr) :], atol=1e-6)
    assert float(np.max(np.abs(patched[int(4.5 * sr) : int(7.5 * sr)]))) < 1e-4


def test_dirty_node_incremental_dsp_partial_patch_and_preview_streaming(tmp_path: Path):
    set_default_registry_path(tmp_path / "data" / "music_registry.json")
    fx_eng = set_default_fx_registry_path(tmp_path / "data" / "fx_registry.json")

    output_dir = tmp_path / "output"
    router = RuntimeLLMRouter(settings_path=tmp_path / "llm_settings.json", auto_detect=False)
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=output_dir,
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    app = create_app(
        orchestrator=orch,
        output_dir=output_dir,
        cover_dir=tmp_path / "cover_image",
        static_dir=Path("studio/cockpit/static"),
    )

    gen_calls = {"count": 0}

    def _stub_base_gen(manifest, req) -> Path:
        gen_calls["count"] += 1
        out_wav = tmp_path / "generated" / f"{manifest.base_slug}_gen_{gen_calls['count']}.wav"
        return _write_musical_wav(out_wav, duration_sec=6.0, sr=44100)

    gate = app.state.studio_gate_service
    gate.fx_engine = fx_eng
    gate.flow_engine.fx_engine = fx_eng
    gate.base_generator_fn = _stub_base_gen
    client = TestClient(app)

    try:
        # 1. Create a fresh original session (36s fast test target; 6s source will seamlessly stretch to 36s)
        c_res = client.post(
            "/api/sessions",
            json={
                "concept": "Soulful midnight rain Hinglish Sufi deep house journey, 120 BPM, A minor",
                "target_duration_sec": 36,
                "allow_network": False,
            },
        )
        assert c_res.status_code == 200
        sid = c_res.json()["session_id"]

        # Dirty status before v1 must recommend full_generate
        ds0 = client.get(f"/api/sessions/{sid}/dirty-status").json()
        assert ds0["recommended_render_mode"] == "full_generate"

        # 2. Approve & render v1 -> executes generator once and seamlessly extends 6s -> 36s
        assert client.post(f"/api/sessions/{sid}/approve", json={"apply_ai_patch": True}).status_code == 200
        r1 = client.post(f"/api/sessions/{sid}/render", json={"stretch_to_target": True})
        assert r1.status_code == 200
        b1 = r1.json()
        assert gen_calls["count"] == 1
        assert b1["artifacts"]["render_mode"] == "full_generate"
        assert b1["artifacts"]["version"] == 1
        assert 35.0 <= float(b1["artifacts"]["duration_sec"]) <= 37.0
        assert len(b1["artifacts"]["waveform_peaks"]) == 200
        assert b1["seo_report"]["seo_score"]["total_score"] >= 70
        assert Path(b1["artifacts"]["master_wav"]).is_file()

        # 3. Attach verified FX pill -> dirty status now recommends incremental_dsp (NOT full_generate!)
        fx_res = client.post(
            f"/api/sessions/{sid}/fx",
            json={
                "target_id": "master",
                "recipe_id": "bollywood_hall_shimmer",
                "scope": "section:drop_1",
            },
        )
        assert fx_res.status_code == 200
        ds1 = client.get(f"/api/sessions/{sid}/dirty-status").json()
        assert ds1["recommended_render_mode"] == "incremental_dsp"
        assert ds1["needs_full_generate"] is False

        # Fast preview clip auditions the FX on drop_1 before committing v2
        prev_res = client.post(
            f"/api/sessions/{sid}/preview",
            json={"section_id": "drop_1", "max_duration_sec": 8.0},
        )
        assert prev_res.status_code == 200
        prev_body = prev_res.json()
        assert prev_body["duration_sec"] > 1.0
        assert len(prev_body["waveform_peaks"]) > 20
        stream_prev = client.get(prev_body["audio_url"])
        assert stream_prev.status_code == 200
        assert len(stream_prev.content) > 1000

        # 4. Approve FX change & render v2 -> skips heavy generator (gen_calls stays 1!)
        assert client.post(f"/api/sessions/{sid}/approve", json={"apply_ai_patch": True}).status_code == 200
        r2 = client.post(f"/api/sessions/{sid}/render", json={"stretch_to_target": True})
        assert r2.status_code == 200
        b2 = r2.json()
        assert gen_calls["count"] == 1
        assert b2["artifacts"]["render_mode"] == "incremental_dsp"
        assert b2["artifacts"]["used_cache"] is True
        assert b2["artifacts"]["version"] == 2

        # 5. Partial timeframe section patch render (breakdown only) -> produces v3 cleanly
        assert client.post(
            f"/api/sessions/{sid}/fx",
            json={"target_id": "master", "recipe_id": "underwater_breakdown", "scope": "section:breakdown"},
        ).status_code == 200
        assert client.post(f"/api/sessions/{sid}/approve", json={"apply_ai_patch": True}).status_code == 200
        r3 = client.post(
            f"/api/sessions/{sid}/render",
            json={"section_id": "breakdown", "stretch_to_target": True},
        )
        assert r3.status_code == 200
        b3 = r3.json()
        assert gen_calls["count"] == 1
        assert b3["artifacts"]["render_mode"] == "partial_section_patch"
        assert b3["artifacts"]["patched_window"] == "section:breakdown"
        assert b3["artifacts"]["version"] == 3

        # 6. A/B revision audio streaming works for v1 and v3
        a1 = client.get(f"/api/sessions/{sid}/audio?rev=1")
        a3 = client.get(f"/api/sessions/{sid}/audio?rev=3")
        assert a1.status_code == 200 and len(a1.content) > 1000
        assert a3.status_code == 200 and len(a3.content) > 1000
    finally:
        set_default_registry_path(Path("data/music_registry.json"))
        set_default_fx_registry_path(Path("data/fx_registry.json"))
        app.state.catalog.close()
        orch.close()
