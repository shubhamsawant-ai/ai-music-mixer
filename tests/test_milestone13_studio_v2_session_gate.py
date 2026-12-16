from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.music_registry import set_default_registry_path
from studio.services.trend_service import TrendResearchService


def test_studio_v2_new_idea_youtube_intake_partial_edit_and_strict_gate(tmp_path: Path):
    set_default_registry_path(tmp_path / "data" / "music_registry.json")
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

    # Inject lightweight stub renderer to test the strict approval -> render flow deterministically
    def _stub_render(manifest, req):
        ver_dir = output_dir / manifest.base_slug / f"{manifest.base_slug}_v1"
        ver_dir.mkdir(parents=True, exist_ok=True)
        master = ver_dir / f"{manifest.base_slug}_v1_master.wav"
        master.write_bytes(b"RIFF0000WAVE")
        return {"artifacts": {"track_dir": str(ver_dir), "master_wav": str(master)}}

    app.state.studio_gate_service.render_fn = _stub_render
    client = TestClient(app)

    try:
        # 1. Brand-new original idea (no YouTube URL!) -> 3-min arrangement + Analyze->Judge->AI Update
        c_res = client.post(
            "/api/sessions",
            json={
                "concept": "Soulful midnight rain Hinglish Sufi deep house anthem about chasing dreams, 122 BPM, D minor",
                "target_duration_sec": 180,
                "allow_network": False,
            },
        )
        assert c_res.status_code == 200
        sess = c_res.json()
        sid = sess["session_id"]
        assert sess["intake"]["intake_type"] == "new_idea"
        assert sess["spec"]["language"] == "hinglish"
        assert sess["spec"]["style"] == "sufi_deep_house"
        assert sess["spec"]["master_bpm"] == 122.0
        assert sess["spec"]["master_key"] == "D minor"
        assert sess["gate_stage"] == "awaiting_approval"
        assert sess["approved_for_render"] is False
        assert len(sess["sections"]) == 7
        assert sess["ai_patch"] is not None
        assert sess["ai_patch"]["projected_passed"] is True

        # 2. Strict pre-render gate: render MUST fail with 409 before human approval
        blocked = client.post(f"/api/sessions/{sid}/render", json={})
        assert blocked.status_code == 409

        # 3. Partial timeframe section edit (stretch Drop 1 + update mood) -> re-analyzes & stays awaiting_approval
        p_res = client.patch(
            f"/api/sessions/{sid}",
            json={
                "section_patches": [
                    {
                        "id": "drop_1",
                        "bars": 20,
                        "energy": 0.96,
                        "mood_note": "Lush bansuri flute lift over warm sub bass",
                    }
                ]
            },
        )
        assert p_res.status_code == 200
        patched = p_res.json()
        drop1 = next(s for s in patched["sections"] if s["id"] == "drop_1")
        assert drop1["bars"] == 20
        assert patched["gate_stage"] == "awaiting_approval"
        assert patched["approved_for_render"] is False

        # 4. Free-hand Director Bar command -> patches spec/section & runs Analyze->Judge->AI Update
        d_res = client.post(
            f"/api/sessions/{sid}/director",
            json={
                "instruction": "Make breakdown more intimate and quiet, keep 120 BPM at -11.5 LUFS",
            },
        )
        assert d_res.status_code == 200
        directed = d_res.json()
        assert directed["spec"]["master_bpm"] == 120.0
        assert directed["spec"]["target_lufs"] == -11.5
        assert directed["gate_stage"] == "awaiting_approval"

        # 5. Approve with AI patch applied -> unlocks render -> creates master artifact in Single Source of Truth
        a_res = client.post(
            f"/api/sessions/{sid}/approve",
            json={"apply_ai_patch": True, "override": False, "note": "Sounds heartfelt, go ahead"},
        )
        assert a_res.status_code == 200
        approved = a_res.json()
        assert approved["approved_for_render"] is True
        assert approved["gate_stage"] == "approved"
        assert approved["judge"]["passed"] is True

        r_res = client.post(f"/api/sessions/{sid}/render", json={})
        assert r_res.status_code == 200
        rendered = r_res.json()
        assert rendered["gate_stage"] == "rendered"
        assert Path(rendered["artifacts"]["master_wav"]).is_file()

        # Verify Single Source of Truth file on disk
        s_file = output_dir / rendered["base_slug"] / "session.json"
        assert s_file.is_file()
        reloaded = client.get(f"/api/sessions/{sid}").json()
        assert reloaded["gate_stage"] == "rendered"

        # 6. YouTube URL pasted directly into concept -> never pollutes title/slug + exposes vibe/stem options
        yt_preview = client.post(
            "/api/sessions/intake/preview",
            json={
                "concept": "https://www.youtube.com/watch?v=dQw4w9WgXcQ dark punjabi bass flip",
                "allow_network": False,
            },
        )
        assert yt_preview.status_code == 200
        yp = yt_preview.json()
        assert yp["intake"]["intake_type"] == "youtube_url"
        assert "vibe_reference" in yp["intake"]["available_modes"]
        assert "extract_stems" in yp["intake"]["available_modes"]
        assert "youtube" not in yp["suggested_spec"]["slug"].lower()
        assert "https" not in yp["suggested_spec"]["title"].lower()
    finally:
        set_default_registry_path(Path("data/music_registry.json"))
        app.state.catalog.close()
        orch.close()
