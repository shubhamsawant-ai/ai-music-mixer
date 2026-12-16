from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.nodes import OrchestratorDeps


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
    finally:
        orch.close()
