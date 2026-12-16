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
from studio.services.trend_service import TrendResearchService


def _write_test_wav(path: Path, duration_sec: float = 4.0, sr: int = 44100) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(duration_sec * sr)
    t = np.linspace(0.0, duration_sec, n, endpoint=False, dtype=np.float32)
    wave_l = 0.22 * np.sin(2.0 * np.pi * 220.0 * t)
    wave_r = 0.22 * np.sin(2.0 * np.pi * 330.0 * t)
    sf.write(str(path), np.stack([wave_l, wave_r], axis=1).astype(np.float32), sr, subtype="PCM_16")
    return path


def test_full_studio_v2_lifecycle_release_sync_and_permanent_delete(tmp_path: Path):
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

    gate = app.state.studio_gate_service
    gate.fx_engine = fx_eng
    gate.flow_engine.fx_engine = fx_eng
    gate.base_generator_fn = lambda m, r: _write_test_wav(tmp_path / "gen" / f"{m.base_slug}.wav", 4.0)
    client = TestClient(app)

    try:
        # 1. Built multi-page React Cockpit is served cleanly at /app/
        ui_res = client.get("/app/")
        assert ui_res.status_code == 200
        assert "<div id=\"root\"" in ui_res.text

        # 2. Brand-new original idea -> Analyze -> Judge -> AI Update -> Approve -> Render v1
        c_res = client.post(
            "/api/sessions",
            json={
                "concept": "Warm Punjabi Bhangra EDM celebration with dholak and heartfelt hook, 124 BPM, F minor",
                "target_duration_sec": 30,
                "allow_network": False,
            },
        )
        assert c_res.status_code == 200
        sess = c_res.json()
        sid = sess["session_id"]
        slug = sess["base_slug"]

        assert client.post(f"/api/sessions/{sid}/approve", json={"apply_ai_patch": True}).status_code == 200
        r1 = client.post(f"/api/sessions/{sid}/render", json={"stretch_to_target": True})
        assert r1.status_code == 200
        assert r1.json()["artifacts"]["version"] == 1

        # 3. Release Desk bridge: disk_<slug> loads cleanly with bound SEO & Metadata
        disk_tid = f"disk_{slug}"
        rel_run = client.get(f"/api/runs/{disk_tid}")
        assert rel_run.status_code == 200

        seo_res = client.get(f"/api/runs/{disk_tid}/seo?version=1")
        assert seo_res.status_code == 200
        seo_body = seo_res.json()
        seo_kit = (
            seo_body.get("seo_kit")
            or seo_body.get("seo_report")
            or seo_body.get("seo")
            or seo_body
        )
        assert isinstance(seo_kit, dict) and "seo_score" in seo_kit, f"Unexpected /seo payload: {seo_body}"
        assert seo_kit["seo_score"]["total_score"] >= 70

        meta_res = client.get(f"/api/runs/{disk_tid}/metadata?version=1")
        assert meta_res.status_code == 200
        assert meta_res.json()["metadata"]["title"]

        # 4. Permanent Delete wipes session.json, cache/, v1, and removes session from /api/sessions
        del_res = client.delete(f"/api/runs/{disk_tid}/permanent")
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True
        assert not (output_dir / slug).exists()

        remaining = client.get("/api/sessions").json()["sessions"]
        assert all(s["session_id"] != sid for s in remaining)
    finally:
        set_default_registry_path(Path("data/music_registry.json"))
        set_default_fx_registry_path(Path("data/fx_registry.json"))
        app.state.catalog.close()
        orch.close()
