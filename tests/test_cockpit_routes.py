from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.models.session import SessionLayer
from studio.orchestrator.pipeline_adapter import StudioAdapter
from studio.orchestrator.workflow_graph import MusicOrchestrator
from studio.orchestrator.workflow_nodes import OrchestratorDeps


def test_cockpit_health_options_and_session_routes(tmp_path: Path) -> None:
    deps = OrchestratorDeps(
        output_dir=tmp_path / "output",
        lyrics_dir=tmp_path / "lyrics",
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    try:
        app = create_app(
            orchestrator=orch,
            output_dir=tmp_path / "output",
            cover_dir=tmp_path / "cover_image",
        )
        client = TestClient(app)

        health_res = client.get("/api/health")
        assert health_res.status_code == 200
        assert health_res.json().get("status") == "ok"

        opts_res = client.get("/api/options")
        assert opts_res.status_code == 200
        assert "styles" in opts_res.json()

        sess_res = client.post(
            "/api/sessions",
            json={
                "concept": "aggressive shiva rudra tandav groove",
                "style": "psy_trance_tandav",
                "language": "sanskirt",
                "master_bpm": 144.0,
                "allow_network": False,
            },
        )
        assert sess_res.status_code == 200
        body = sess_res.json()
        assert body.get("session_id")
        assert body.get("spec", {}).get("language") == "sanskirt"

        gate = app.state.studio_gate_service
        manifest = gate.store.get(body["session_id"])
        assert manifest is not None
        manifest.layers.append(SessionLayer(id="test_vocal", label="Test Vocal", kind="vocal_stem"))
        gate.store.save(manifest)

        channel_res = client.patch(
            f"/api/sessions/{body['session_id']}/daw/channel/test_vocal",
            json={"hpf_hz": 120, "deesser_amount": 0.4, "sends": {"aux_reverb": -12}},
        )
        assert channel_res.status_code == 200
        channel = next(
            layer for layer in channel_res.json()["layers"] if layer["id"] == "test_vocal"
        )
        assert channel["hpf_hz"] == 120
        assert channel["deesser_amount"] == 0.4
        assert channel["sends"]["aux_reverb"] == -12

        bus_res = client.patch(
            f"/api/sessions/{body['session_id']}/daw/bus/bus_instrumental",
            json={"gain_db": -3.0},
        )
        assert bus_res.status_code == 200
        bus = next(bus for bus in bus_res.json()["buses"] if bus["id"] == "bus_instrumental")
        assert bus["gain_db"] == -3.0
    finally:
        orch.close()


def test_finalize_uses_default_video_renderer_and_completes_selected_version(
    tmp_path: Path,
    monkeypatch,
) -> None:
    output_dir = tmp_path / "output"
    slug = "versioned_release"
    root = output_dir / slug
    v1_dir = root / f"{slug}_v1"
    v2_dir = root / f"{slug}_v2"
    v1_dir.mkdir(parents=True)
    v2_dir.mkdir(parents=True)
    v1_wav = v1_dir / f"{slug}_master.wav"
    v2_wav = v2_dir / f"{slug}_master.wav"
    v1_wav.write_bytes(b"v1")
    v2_wav.write_bytes(b"v2")
    (root / "track.json").write_text(
        '{"title":"Versioned Release","spec":{"slug":"versioned_release","title":"Versioned Release","video_mode":"radial"},"artifacts":{}}',
        encoding="utf-8",
    )

    renderer_calls = []

    def fake_render_video(self, **kwargs):
        renderer_calls.append(kwargs)
        video_path = Path(kwargs["output_dir"]) / "finalized.mp4"
        video_path.write_bytes(b"video")
        return {"video_mp4": str(video_path)}

    monkeypatch.setattr(StudioAdapter, "render_video", fake_render_video)
    orchestrator = MusicOrchestrator(
        deps=OrchestratorDeps(output_dir=output_dir),
        db_path=tmp_path / "checkpoints.sqlite",
    )
    try:
        app = create_app(
            orchestrator=orchestrator,
            output_dir=output_dir,
            cover_dir=tmp_path / "cover_image",
        )
        response = TestClient(app).post(
            f"/api/runs/disk_{slug}/finalize",
            json={"version": 1, "force_video": True, "generate_seo": False},
        )

        assert response.status_code == 200, response.text
        assert len(renderer_calls) == 1
        assert renderer_calls[0]["version"] == 1
        assert renderer_calls[0]["master_wav"] == str(v1_wav)
        assert Path(renderer_calls[0]["output_dir"]) == v1_dir
        result = response.json()
        assert result["status"] == "completed"
        assert result["state"]["current_version"] == 1
    finally:
        orchestrator.close()


def test_thumbnail_generation_uses_active_model_for_concept_art_direction(
    tmp_path: Path,
    monkeypatch,
) -> None:
    output_dir = tmp_path / "output"
    cover_dir = tmp_path / "cover_image"
    orchestrator = MusicOrchestrator(
        deps=OrchestratorDeps(output_dir=output_dir),
        db_path=tmp_path / "checkpoints.sqlite",
    )
    model_calls = []

    def selected_model(system_prompt: str, user_payload: str) -> str:
        model_calls.append((system_prompt, json.loads(user_payload)))
        return json.dumps(
            {
                "creative_prompt": "Moonlit blue-green atmosphere with a calm orbital glow.",
                "subtitle": "MIDNIGHT AMBIENT",
                "accent_tag": "SLOW BREATH",
                "category": "relax",
            }
        )

    try:
        app = create_app(
            orchestrator=orchestrator,
            output_dir=output_dir,
            cover_dir=cover_dir,
        )
        monkeypatch.setattr(app.state.llm_router, "active_callable", lambda: selected_model)
        monkeypatch.setattr(
            app.state.llm_router,
            "get_info",
            lambda: {"provider": "ollama", "model": "deepseek-r1:8b"},
        )

        response = TestClient(app).post(
            "/api/thumbnail/generate",
            json={
                "filename": "moonlit_song.png",
                "title": "Moonlit Song",
                "concept": "A late-night journey from loneliness to calm.",
                "style": "ambient electronic",
                "bpm": 92,
                "category": "gym",
            },
        )

        assert response.status_code == 200, response.text
        assert len(model_calls) == 1
        assert "late-night journey" in model_calls[0][1]["concept"]
        result = response.json()
        assert result["prompt_model"] == "ollama/deepseek-r1:8b"
        assert result["creative_prompt"].startswith("Moonlit blue-green")
        assert result["category"] == "relax"
        assert (cover_dir / result["filename"]).is_file()
    finally:
        orchestrator.close()
