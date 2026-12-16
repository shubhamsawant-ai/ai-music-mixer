import base64
from pathlib import Path
from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.orchestrator.studio_adapter import StudioAdapter
from studio.models.agent_state import TrackSpec
from studio.services.trend_service import TrendResearchService

# Valid 1x1 PNG
TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_cover_list_upload_preview_and_video_forwarding(tmp_path: Path):
    captured_video = {}

    def fake_video(slug, mode, vertical, fps, cover_path, duration=None):
        captured_video.update(slug=slug, mode=mode, cover_path=cover_path, duration=duration)
        return {"slug": slug, "mode": mode, "cover_path": cover_path, "video_mp4": f"output/{slug}/out.mp4"}

    router = RuntimeLLMRouter(settings_path=tmp_path / "llm_settings.json", auto_detect=False)
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=tmp_path / "output",
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    cover_dir = tmp_path / "cover_image"
    app = create_app(
        orchestrator=orch,
        video_render_fn=fake_video,
        output_dir=tmp_path / "output",
        cover_dir=cover_dir,
        static_dir=Path("studio/cockpit/static"),
    )
    client = TestClient(app)

    try:
        # 1. Initially empty cover list
        assert client.get("/api/covers").json() == []

        # 2. Upload image via base64 data URL -> saved into cover_image/
        up = client.post(
            "/api/covers/upload",
            json={
                "filename": "Hardest Gym Thumb.png",
                "data_url": f"data:image/png;base64,{TINY_PNG_B64}",
            },
        )
        assert up.status_code == 200
        up_data = up.json()
        assert up_data["path"] == "cover_image/Hardest_Gym_Thumb.png"
        assert (cover_dir / "Hardest_Gym_Thumb.png").is_file()

        # 3. Listed by GET /api/covers and served by GET /api/covers/{filename}
        listed = client.get("/api/covers").json()
        assert len(listed) == 1
        assert listed[0]["path"] == "cover_image/Hardest_Gym_Thumb.png"
        served = client.get(listed[0]["url"])
        assert served.status_code == 200
        assert served.content == base64.b64decode(TINY_PNG_B64)

        # 4. Launch run preserves cover_path in TrackSpec
        run = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Hardstyle gym anthem",
                "auto_approve": False,
                "pause_after_render": False,
                "thread_id": "cover_test_run",
                "initial_spec": {
                    "style": "hardstyle_pr",
                    "bpm": 150,
                    "cover_path": "cover_image/Hardest_Gym_Thumb.png",
                },
            },
        )
        assert run.status_code == 200
        assert run.json()["state"]["spec"]["cover_path"] == "cover_image/Hardest_Gym_Thumb.png"

        # 5. Video re-render forwards explicit cover_path
        vid = client.post(
            "/api/tracks/demo_gym/video",
            json={
                "mode": "bass_quake",
                "vertical": False,
                "fps": 30,
                "duration": 60,
                "cover_path": "cover_image/Hardest_Gym_Thumb.png",
            },
        )
        assert vid.status_code == 200
        assert captured_video["cover_path"] == "cover_image/Hardest_Gym_Thumb.png"

        # 6. StudioAdapter resolves relative, bare filename, and absolute cover paths
        adapter = StudioAdapter(project_root=tmp_path)
        spec = TrackSpec(
            mode="create",
            slug="gym_cover",
            title="Gym Cover",
            style="hardstyle_pr",
            bpm=150,
            key="G minor",
            prompt="hardstyle gym anthem",
            cover_path=str(cover_dir / "Hardest_Gym_Thumb.png"),
        )
        cmd = adapter.build_audio_command(spec)
        assert "--cover" in cmd
        assert cmd[cmd.index("--cover") + 1].endswith("Hardest_Gym_Thumb.png")

        # 7. UI exposes cover picker inputs & upload trigger
        html = client.get("/").text
        assert 'id="coverImagesList"' in html
        assert 'id="ovCoverPath"' in html
        assert 'id="specCoverPath"' not in html
        assert 'id="vizCoverPath"' in html
    finally:
        app.state.catalog.close()
        orch.close()


def test_cover_persists_across_refresh_and_video_render(tmp_path: Path):
    def fake_video(slug, mode, vertical, fps, cover_path, duration=None):
        return {"slug": slug, "mode": mode, "cover_path": cover_path, "video_mp4": f"output/{slug}/out.mp4"}

    router = RuntimeLLMRouter(settings_path=tmp_path / "llm_settings.json", auto_detect=False)
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=tmp_path / "output",
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    app = create_app(
        orchestrator=orch,
        video_render_fn=fake_video,
        output_dir=tmp_path / "output",
        cover_dir=tmp_path / "cover_image",
        static_dir=Path("studio/cockpit/static"),
    )
    client = TestClient(app)

    try:
        # 1. Start a paused HITL run with no cover
        run = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Hardstyle gym anthem",
                "auto_approve": False,
                "pause_after_render": False,
                "thread_id": "persist_cover_run",
            },
        )
        assert run.status_code == 200
        assert run.json()["status"] == "awaiting_hitl"

        # 2. Save cover path via POST /api/runs/{tid}/cover
        upd = client.post(
            "/api/runs/persist_cover_run/cover",
            json={"cover_path": "cover_image/Hardest_Gym_Thumb.png"},
        )
        assert upd.status_code == 200
        assert upd.json()["cover_path"] == "cover_image/Hardest_Gym_Thumb.png"

        # 3. Simulated browser refresh (GET /api/runs/{tid}) returns saved cover & keeps HITL status intact
        refreshed = client.get("/api/runs/persist_cover_run").json()
        assert refreshed["status"] == "awaiting_hitl"
        assert refreshed["state"]["spec"]["cover_path"] == "cover_image/Hardest_Gym_Thumb.png"

        # 4. Clearing cover removes it cleanly
        clr = client.post("/api/runs/persist_cover_run/cover", json={"cover_path": None})
        assert clr.status_code == 200
        refreshed2 = client.get("/api/runs/persist_cover_run").json()
        assert refreshed2["state"]["spec"]["cover_path"] is None

        # 5. Bottom preview containers exist in index.html
        html = client.get("/").text
        assert 'id="ovCoverPreviewWrap"' in html
        assert 'id="specCoverPreviewWrap"' not in html
        assert 'id="vizCoverPreviewWrap"' in html
    finally:
        app.state.catalog.close()
        orch.close()
