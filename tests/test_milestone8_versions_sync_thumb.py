from pathlib import Path
import numpy as np
from PIL import Image
from fastapi.testclient import TestClient
from scipy.io import wavfile

from studio.cockpit.api import create_app
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.orchestrator.studio_adapter import StudioAdapter
from studio.orchestrator.version_utils import normalize_cover_filename, strip_version_suffix
from studio.models.agent_state import TrackSpec
from studio.services.trend_service import TrendResearchService


def _write_test_wav(path: Path) -> Path:
    sr = 22050
    t = np.linspace(0, 3.0, int(sr * 3.0), endpoint=False)
    sig = 0.35 * np.sin(2 * np.pi * 65.0 * t) + 0.2 * np.sin(2 * np.pi * 220.0 * t)
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(path), sr, (sig * 32767).astype(np.int16))
    return path


def test_subdir_versioning_same_thread_sync_judge_and_youtube_thumb(tmp_path: Path):
    output_dir = tmp_path / "output"
    cover_dir = tmp_path / "cover_image"
    cover_dir.mkdir(parents=True, exist_ok=True)

    # Create a real cover image in cover_image/
    Image.new("RGB", (512, 512), (40, 20, 60)).save(cover_dir / "gym_bg.png")

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        base = strip_version_suffix(spec.slug)
        vdir = output_dir / base / f"{base}_v{spec.version}"
        wav = _write_test_wav(vdir / f"{base}_v{spec.version}_master.wav")
        return {
            "track_dir": str(vdir),
            "master_wav": str(wav),
            "raw_wav": str(wav),
            "mp3": "",
            "base_slug": base,
            "version": spec.version,
            "version_label": f"v{spec.version}",
        }

    router = RuntimeLLMRouter(settings_path=tmp_path / "llm_settings.json", auto_detect=False)
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
        render_audio_fn=fake_render,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=output_dir,
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    app = create_app(
        orchestrator=orch,
        output_dir=output_dir,
        cover_dir=cover_dir,
        static_dir=Path("studio/cockpit/static"),
    )
    client = TestClient(app)

    try:
        # 1. Start run (auto_approve=True completes v1 into output/<slug>/v1/)
        r1 = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Hardstyle gym anthem",
                "auto_approve": True,
                "pause_after_render": False,
                "thread_id": "single_thread_gym",
                "initial_spec": {
                    "slug": "gym_power",
                    "style": "hardstyle_pr",
                    "bpm": 150,
                    "cover_path": "gym_bg.png",
                },
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["thread_id"] == "single_thread_gym"
        assert d1["state"]["current_version"] == 1
        assert (output_dir / "gym_power" / "gym_power_v1" / "gym_power_v1_master.wav").is_file()

        # 2. Re-generate stays on SAME thread_id and writes to output/gym_power/v2/
        r2 = client.post(
            "/api/runs/single_thread_gym/regenerate?wait=true",
            json={
                "scope": "audio_only",
                "new_version": True,
                "same_thread": True,
                "auto_approve": True,
                "pause_after_render": False,
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["thread_id"] == "single_thread_gym"
        assert d2["state"]["current_version"] == 2
        assert (output_dir / "gym_power" / "gym_power_v2" / "gym_power_v2_master.wav").is_file()
        assert len(d2["state"]["versions"]) == 2

        # Run & History still has ONLY ONE thread for this song
        run_ids = [r["thread_id"] for r in client.get("/api/runs").json()]
        assert run_ids.count("single_thread_gym") == 1

        # 3. Generate 16:9 YouTube thumbnail saved to cover_image/ and bound to run
        th = client.post(
            "/api/thumbnail/generate",
            json={
                "filename": "gym_power_thumb.png",
                "title": "THE HARDEST GYM MUSIC",
                "subtitle": "HEAVY WORKOUT MOTIVATION",
                "accent_tag": "BASS BOOSTED",
                "bpm": 150,
                "category": "gym",
                "cover_path": "gym_bg.png",
                "thread_id": "single_thread_gym",
                "slug": "gym_power",
            },
        )
        assert th.status_code == 200
        th_data = th.json()
        assert th_data["path"] == "cover_image/gym_power_thumb.png"
        assert th_data["width"] == 1280 and th_data["height"] == 720
        assert (cover_dir / "gym_power_thumb.png").is_file()

        # 4. Sync & Judge on v1 + bare cover/thumbnail filenames persists across refresh
        sj = client.post(
            "/api/runs/single_thread_gym/sync-judge",
            json={
                "version": 1,
                "cover_path": "gym_bg.png",
                "thumbnail_path": "gym_power_thumb.png",
            },
        )
        assert sj.status_code == 200
        sj_data = sj.json()
        assert sj_data["state"]["current_version"] == 1
        assert sj_data["state"]["post_verdict"]["stage"] == "post_render"
        assert sj_data["state"]["spec"]["cover_path"] == "cover_image/gym_bg.png"
        assert sj_data["state"]["spec"]["thumbnail_path"] == "cover_image/gym_power_thumb.png"

        # Refresh returns both cover & thumbnail + synced judge
        ref = client.get("/api/runs/single_thread_gym").json()
        assert ref["state"]["spec"]["cover_path"] == "cover_image/gym_bg.png"
        assert ref["state"]["spec"]["thumbnail_path"] == "cover_image/gym_power_thumb.png"

        # 5. StudioAdapter targets output/<base_slug>/v2/ with --output-dir & --name v2
        adapter = StudioAdapter(project_root=tmp_path, output_dir=output_dir)
        cmd = adapter.build_audio_command(
            TrackSpec(
                mode="create",
                slug="gym_power",
                version=2,
                title="Gym Power",
                style="hardstyle_pr",
                bpm=150,
                key="G minor",
                prompt="hardstyle anthem",
                cover_path="gym_bg.png",
            )
        )
        assert cmd[cmd.index("--output-dir") + 1] == str(output_dir / "gym_power")
        assert cmd[cmd.index("--name") + 1] == "gym_power_v2"
        assert cmd[cmd.index("--cover") + 1].endswith("gym_bg.png")
        assert normalize_cover_filename("gym_bg.png") == "cover_image/gym_bg.png"
    finally:
        app.state.catalog.close()
        orch.close()


def test_duration_persists_from_launch_edit_sync_and_cli(tmp_path: Path):
    output_dir = tmp_path / "output"
    cover_dir = tmp_path / "cover_image"
    cover_dir.mkdir(parents=True, exist_ok=True)

    captured_durations = []

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        captured_durations.append(spec.duration)
        base = strip_version_suffix(spec.slug)
        vdir = output_dir / base / f"{base}_v{spec.version}"
        wav = _write_test_wav(vdir / f"{base}_v{spec.version}_master.wav")
        return {
            "track_dir": str(vdir),
            "master_wav": str(wav),
            "base_slug": base,
            "version": spec.version,
            "version_label": f"v{spec.version}",
        }

    router = RuntimeLLMRouter(settings_path=tmp_path / "llm_settings.json", auto_detect=False)
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
        render_audio_fn=fake_render,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=output_dir,
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    app = create_app(
        orchestrator=orch,
        output_dir=output_dir,
        cover_dir=cover_dir,
        static_dir=Path("studio/cockpit/static"),
    )
    client = TestClient(app)

    try:
        # 1. Launch with custom duration=180 -> stays 180 in paused HITL spec
        r1 = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Relaxing ambient evening",
                "auto_approve": False,
                "pause_after_render": False,
                "thread_id": "dur_test_run",
                "initial_spec": {
                    "slug": "dur_ambient",
                    "style": "relaxing_ambient",
                    "bpm": 76,
                    "duration": 180,
                },
            },
        )
        assert r1.status_code == 200
        assert r1.json()["state"]["spec"]["duration"] == 180

        # 2. Resume with human edit duration=95 -> renders with 95 and persists after refresh
        r2 = client.post(
            "/api/runs/dur_test_run/resume?wait=true",
            json={"action": "edit", "spec": {"duration": 95}},
        )
        assert r2.status_code == 200
        assert captured_durations and all(d == 95 for d in captured_durations)
        assert client.get("/api/runs/dur_test_run").json()["state"]["spec"]["duration"] == 95

        # 3. Sync & Judge with edited duration=110 persists across refresh
        sj = client.post(
            "/api/runs/dur_test_run/sync-judge",
            json={"version": 1, "spec": {"duration": 110}},
        )
        assert sj.status_code == 200
        assert client.get("/api/runs/dur_test_run").json()["state"]["spec"]["duration"] == 110
    finally:
        app.state.catalog.close()
        orch.close()


def test_media_endpoint_serves_nested_and_legacy_version_audio(tmp_path: Path):
    output_dir = tmp_path / "output"
    slug = "euphoric_gym_motivation_hardstyle_anthem_150_bpm"
    # Seed both legacy v2/ folder and new <slug>_v3/ folder
    _write_test_wav(output_dir / slug / "v2" / "v2_master.wav")
    _write_test_wav(output_dir / slug / f"{slug}_v3" / f"{slug}_v3_master.wav")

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
    client = TestClient(app)

    try:
        # 1. Previously broken flat URL resolves nested v2/v2_master.wav
        r_legacy = client.get(f"/api/media/{slug}/v2_master.wav")
        assert r_legacy.status_code == 200 and len(r_legacy.content) > 100

        # 2. Library & version endpoints expose both v2 and v3 with playable URLs
        vers = client.get(f"/api/tracks/{slug}/versions").json()
        assert vers["version_count"] == 2
        assert [v["version"] for v in vers["versions"]] == [2, 3]
        for v in vers["versions"]:
            r_play = client.get(v["master_url"])
            assert r_play.status_code == 200 and len(r_play.content) > 100

        lib = client.get("/api/library/tracks").json()
        assert len(lib) == 1 and lib[0]["base_slug"] == slug and lib[0]["version_count"] == 2
    finally:
        app.state.catalog.close()
        orch.close()
