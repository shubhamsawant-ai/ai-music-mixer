from pathlib import Path
from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.trend_service import TrendResearchService


def test_cockpit_serves_html_css_and_js(tmp_path: Path):
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json"),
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
    client = TestClient(app)
    try:
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        html = resp.text
        assert "MFX Studio Cockpit" in html
        assert "/static/css/style.css" in html
        assert "/static/js/cockpit.js" in html

        css_resp = client.get("/static/css/style.css")
        assert css_resp.status_code == 200

        js_resp = client.get("/static/js/cockpit.js")
        assert js_resp.status_code == 200
        assert "/api/runs" in js_resp.text
        assert "EventSource" in js_resp.text
    finally:
        orch.close()
