from __future__ import annotations

from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.models.session import ArrangementSection, FxNode
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.fx_engine import FxEngineService, set_default_fx_registry_path
from studio.services.music_registry import set_default_registry_path
from studio.services.trend_service import TrendResearchService


def test_verified_fx_engine_pre_attach_gate_recipes_and_director_sync(tmp_path: Path):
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
    app.state.studio_gate_service.fx_engine = fx_eng
    client = TestClient(app)

    try:
        # 1. FX catalog exposes atomic plugins + built-in creative recipes
        cat = client.get("/api/fx/catalog").json()
        plug_ids = {p["id"] for p in cat["plugins"]}
        rec_ids = {r["id"] for r in cat["recipes"]}
        assert {"warm_eq", "hall_reverb", "bpm_delay_throw", "filter_sweep", "tape_saturation"}.issubset(plug_ids)
        assert {"telephone_radio_intro", "bollywood_hall_shimmer", "underwater_breakdown"}.issubset(rec_ids)

        # 2. Pre-attach verification rejects out-of-range params & bad scopes
        bad_param = client.post(
            "/api/fx/verify",
            json={"plugin_id": "tape_saturation", "params": {"drive_db": 99.0}},
        )
        assert bad_param.status_code == 200
        assert bad_param.json()["verified"] is False

        bad_scope = client.post(
            "/api/fx/verify",
            json={"plugin_id": "hall_reverb", "scope": "range:50-20"},
        )
        assert bad_scope.status_code == 200
        assert bad_scope.json()["verified"] is False

        # 3. Create & persist a custom verified composable FX recipe
        rec_res = client.post(
            "/api/fx/recipes",
            json={
                "label": "Midnight Monsoon Shimmer",
                "description": "Warm tape + 1/8d echo + lush hall for emotional midnight drops",
                "keywords": "monsoon shimmer, rainy drop",
                "default_scope": "section:breakdown",
                "steps": [
                    {"plugin_id": "tape_saturation", "params": {"drive_db": 3.5, "mix": 0.3}},
                    {"plugin_id": "bpm_delay_throw", "params": {"division": "1/8d", "feedback": 0.35, "mix": 0.25}},
                    {"plugin_id": "hall_reverb", "params": {"room_size": 0.6, "damping": 0.5, "wet_level": 0.24, "width": 0.9}},
                ],
            },
        )
        assert rec_res.status_code == 200
        assert rec_res.json()["recipe"]["id"] == "midnight_monsoon_shimmer"
        assert rec_res.json()["verification"]["verified"] is True
        assert (tmp_path / "data" / "fx_registry.json").is_file()

        # 4. Create a fresh original session and approve it first
        s_res = client.post(
            "/api/sessions",
            json={
                "concept": "Heartfelt midnight Hinglish Sufi deep house journey, 122 BPM, A minor",
                "target_duration_sec": 180,
                "allow_network": False,
            },
        )
        assert s_res.status_code == 200
        sid = s_res.json()["session_id"]

        # Invalid FX attach MUST fail with 400 and not pollute session
        bad_attach = client.post(
            f"/api/sessions/{sid}/fx",
            json={"target_id": "master", "plugin_id": "highpass_filter", "params": {"cutoff_hz": 99999}},
        )
        assert bad_attach.status_code == 400

        # Valid atomic FX attach with range scope -> verified=True & stays awaiting_approval
        ok_attach = client.post(
            f"/api/sessions/{sid}/fx",
            json={
                "target_id": "master",
                "plugin_id": "warm_eq",
                "params": {"low_db": 2.0, "mid_db": -1.5, "high_db": 2.0},
                "scope": "range:45.0-75.0",
            },
        )
        assert ok_attach.status_code == 200
        fx_node = ok_attach.json()["attached_nodes"][0]
        assert fx_node["verified"] is True
        assert fx_node["scope"] == "range:45.0-75.0"
        assert ok_attach.json()["session"]["gate_stage"] == "awaiting_approval"

        # Attach custom recipe scoped to breakdown section
        rec_attach = client.post(
            f"/api/sessions/{sid}/fx",
            json={
                "target_id": "master",
                "recipe_id": "midnight_monsoon_shimmer",
                "scope": "section:breakdown",
            },
        )
        assert rec_attach.status_code == 200
        assert len(rec_attach.json()["attached_nodes"]) == 3

        # Update & reorder FX pills cleanly
        upd = client.patch(
            f"/api/sessions/{sid}/fx/{fx_node['id']}",
            json={"params": {"high_db": 3.0}, "enabled": True},
        )
        assert upd.status_code == 200
        assert upd.json()["node"]["params"]["high_db"] == 3.0

        master_ids = [n["id"] for n in upd.json()["session"]["master_fx"]]
        reord = client.post(
            f"/api/sessions/{sid}/fx/reorder",
            json={"target_id": "master", "ordered_ids": list(reversed(master_ids))},
        )
        assert reord.status_code == 200
        assert [n["id"] for n in reord.json()["session"]["master_fx"]] == list(reversed(master_ids))

        # Free-hand Director Bar instruction attaches verified FX automatically
        dir_fx = client.post(
            f"/api/sessions/{sid}/director",
            json={"instruction": "Add telephone radio intro vibe on intro section"},
        )
        assert dir_fx.status_code == 200
        master_scopes = [n["scope"] for n in dir_fx.json()["master_fx"]]
        assert "section:intro" in master_scopes
        assert all(n["verified"] is True for n in dir_fx.json()["master_fx"])

        # Delete single FX pill
        del_fx = client.delete(f"/api/sessions/{sid}/fx/{fx_node['id']}")
        assert del_fx.status_code == 200
        assert all(n["id"] != fx_node["id"] for n in del_fx.json()["session"]["master_fx"])

        # 5. Live DSP chain check with section + range + full scopes on stereo buffer
        sr = 44100
        t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
        dry = np.stack([0.25 * np.sin(2 * np.pi * 220 * t), 0.25 * np.sin(2 * np.pi * 330 * t)], axis=1)
        sections = [
            ArrangementSection(id="intro", name="Intro", start_sec=0.0, end_sec=0.8, bars=2, energy=0.3),
            ArrangementSection(id="drop_1", name="Drop 1", start_sec=0.8, end_sec=2.0, bars=4, energy=0.9),
        ]
        nodes = [
            FxNode(id="n1", plugin_id="filter_sweep", label="Sweep", params={"start_hz": 400.0, "end_hz": 12000.0}, scope="section:intro", verified=True),
            FxNode(id="n2", plugin_id="bpm_delay_throw", label="Echo", params={"division": "1/8", "feedback": 0.3, "mix": 0.25}, scope="range:0.7-1.4", verified=True),
            FxNode(id="n3", plugin_id="master_limiter", label="Limiter", params={"threshold_db": -1.0, "release_ms": 80.0}, scope="full", verified=True),
        ]
        wet = fx_eng.apply_fx_chain(dry, sr, nodes, bpm=124.0, sections=sections)
        assert wet.shape == dry.shape
        assert np.all(np.isfinite(wet))
        assert float(np.max(np.abs(wet))) <= 1.05
        assert float(np.sqrt(np.mean(wet ** 2))) > 0.01
    finally:
        set_default_registry_path(Path("data/music_registry.json"))
        set_default_fx_registry_path(Path("data/fx_registry.json"))
        app.state.catalog.close()
        orch.close()
