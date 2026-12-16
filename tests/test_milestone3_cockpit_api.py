from pathlib import Path
import numpy as np
from fastapi.testclient import TestClient
from scipy.io import wavfile

from studio.cockpit.api import create_app
from studio.models.agent_state import TrackSpec
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.trend_service import TrendResearchService


def _write_test_wav(path: Path) -> Path:
    sr = 22050
    t = np.linspace(0, 4.0, int(sr * 4.0), endpoint=False)
    beat_env = 0.5 + 0.5 * np.sin(2 * np.pi * (148.0 / 60.0) * t)
    sig = 0.45 * np.sin(2 * np.pi * 65.0 * t) * beat_env + 0.15 * np.sin(2 * np.pi * 880.0 * t) * (beat_env ** 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(path), sr, (sig * 32767).astype(np.int16))
    return path


def _build_test_client(tmp_path: Path):
    rendered_videos = []

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        wav = _write_test_wav(tmp_path / "output" / spec.slug / f"{spec.slug}_master.wav")
        return {"master_wav": str(wav)}

    def fake_video(slug: str, mode: str, vertical: bool, fps: int, cover_path):
        rendered_videos.append((slug, mode, vertical, fps))
        mp4 = tmp_path / "output" / slug / f"{slug}_{mode}.mp4"
        mp4.parent.mkdir(parents=True, exist_ok=True)
        mp4.write_bytes(b"fake-mp4-bytes")
        return {"slug": slug, "mode": mode, "vertical": vertical, "video_mp4": str(mp4)}

    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json"),
        render_audio_fn=fake_render,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=tmp_path / "output",
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    app = create_app(
        orchestrator=orch,
        video_render_fn=fake_video,
        output_dir=tmp_path / "output",
        cover_dir=tmp_path / "cover_image",
    )
    return TestClient(app), orch, rendered_videos


def test_health_endpoint(tmp_path: Path):
    client, orch, _ = _build_test_client(tmp_path)
    try:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert "psy_vortex" in body["valid_video_modes"]
    finally:
        orch.close()


def test_hitl_pause_and_resume_via_api(tmp_path: Path):
    client, orch, _ = _build_test_client(tmp_path)
    try:
        # 1. Start with auto_approve=False -> pauses at HITL gate
        r1 = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Fast Om Mangalam shamanic psytrance",
                "mode": "create",
                "auto_approve": False,
                "thread_id": "api_hitl_1",
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["status"] == "awaiting_hitl"
        assert len(d1["interrupts"]) == 1

        # 2. Resume with human title edit -> completes render & track.json
        r2 = client.post(
            "/api/runs/api_hitl_1/resume?wait=true",
            json={"action": "edit", "spec": {"title": "Om Mangalam Cockpit Cut"}},
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["status"] == "completed"
        assert d2["state"]["spec"]["title"] == "Om Mangalam Cockpit Cut"
        assert d2["state"]["post_verdict"]["passed"] is True

        # 3. Verify run listing includes scores
        runs = client.get("/api/runs").json()
        match = [r for r in runs if r["thread_id"] == "api_hitl_1"][0]
        assert match["status"] == "completed"
        assert match["post_score"] >= 7.0
    finally:
        orch.close()


def test_sse_stream_media_serving_and_video_rerender(tmp_path: Path):
    client, orch, rendered_videos = _build_test_client(tmp_path)
    try:
        r1 = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Aggressive drift phonk workout",
                "auto_approve": True,
                "thread_id": "api_auto_1",
            },
        )
        assert r1.status_code == 200
        slug = r1.json()["state"]["spec"]["slug"]

        # 1. SSE stream replays recorded node_update & run_finished events
        sse = client.get("/api/runs/api_auto_1/stream")
        assert sse.status_code == 200
        assert "text/event-stream" in sse.headers["content-type"]
        assert "event: node_update" in sse.text
        assert "event: run_finished" in sse.text

        # 2. Media endpoint serves WAV and rejects traversal
        wav_resp = client.get(f"/api/media/{slug}/{slug}_master.wav")
        assert wav_resp.status_code == 200
        assert len(wav_resp.content) > 1000

        bad_resp = client.get("/api/media/..%2F..%2Fetc/passwd")
        assert bad_resp.status_code in (400, 404)

        # 3. Video re-render endpoint works without re-running ACE-Step
        vid_resp = client.post(
            f"/api/tracks/{slug}/video",
            json={"mode": "psy_vortex", "vertical": True, "fps": 30},
        )
        assert vid_resp.status_code == 200
        assert rendered_videos == [(slug, "psy_vortex", True, 30)]
    finally:
        orch.close()


def test_video_rerender_forwards_optional_duration(tmp_path: Path):
    captured = {}

    def fake_video_with_duration(slug, mode, vertical, fps, cover_path, duration=None):
        captured.update(
            slug=slug, mode=mode, vertical=vertical, fps=fps, cover_path=cover_path, duration=duration
        )
        return {"slug": slug, "mode": mode, "duration": duration, "video_mp4": f"output/{slug}/{slug}_{mode}.mp4"}

    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json"),
        lyrics_dir=tmp_path / "lyrics",
        output_dir=tmp_path / "output",
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    app = create_app(
        orchestrator=orch,
        video_render_fn=fake_video_with_duration,
        output_dir=tmp_path / "output",
        cover_dir=tmp_path / "cover_image",
        static_dir=Path("studio/cockpit/static"),
    )
    client = TestClient(app)
    try:
        # 1. Explicit 45s Shorts cut
        r1 = client.post(
            "/api/tracks/demo_track/video",
            json={"mode": "psy_vortex", "vertical": True, "fps": 30, "duration": 45},
        )
        assert r1.status_code == 200
        assert captured["duration"] == 45

        # 2. Blank / None -> full audio length
        r2 = client.post(
            "/api/tracks/demo_track/video",
            json={"mode": "psy_vortex", "vertical": False, "fps": 30, "duration": None},
        )
        assert r2.status_code == 200
        assert captured["duration"] is None

        # 3. UI exposes #vizDuration
        assert 'id="vizDuration"' in client.get("/").text
        assert "vizDuration" in client.get("/static/js/cockpit.js").text
    finally:
        app.state.catalog.close()
        orch.close()
