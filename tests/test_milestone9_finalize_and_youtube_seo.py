from __future__ import annotations

import json
import struct
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.trend_service import TrendResearchService


def _write_test_wav(path: Path, duration_sec: float = 1.0, sr: int = 22050) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n_frames = int(duration_sec * sr)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack("<" + "h" * n_frames, *([1200] * n_frames)))
    return path


def _make_seeded_client(tmp_path: Path, video_render_fn, static_llm_fn=None):
    output_dir = tmp_path / "output"
    slug = "bandwidth_full_hai"
    vdir = output_dir / slug / f"{slug}_v2"
    _write_test_wav(vdir / f"{slug}_v2_master.wav")

    router = RuntimeLLMRouter(
        settings_path=tmp_path / "llm_settings.json",
        static_llm_fn=static_llm_fn,
        auto_detect=False,
    )
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
        lyrics_dir=tmp_path / "lyrics",
        output_dir=output_dir,
    )
    orch = MusicOrchestrator(deps=deps, db_path=tmp_path / "checkpoints.sqlite")
    app = create_app(
        orchestrator=orch,
        video_render_fn=video_render_fn,
        output_dir=output_dir,
        cover_dir=tmp_path / "cover_image",
        static_dir=Path("studio/cockpit/static"),
    )
    client = TestClient(app)

    # Seed a run thread referencing slug
    r = client.post(
        "/api/runs?wait=true",
        json={
            "user_intent": "High energy desi club anthem Bandwidth Full Hai 132 BPM",
            "auto_approve": False,
            "pause_after_render": True,
            "thread_id": "seo_fin_run",
            "initial_spec": {
                "slug": slug,
                "title": "Bandwidth Full Hai",
                "style": "desi_dj_club",
                "bpm": 132,
                "duration": 180,
                "key": "F minor",
                "lang": "hi",
                "video_mode": "neon_wave",
                "cover_path": "cover_image/bandwidth_cover.png",
            },
        },
    )
    assert r.status_code == 200
    return client, app, orch, output_dir, slug, vdir


def test_finalize_fails_loudly_when_video_render_fails_and_succeeds_with_mp4_and_seo(tmp_path: Path):
    calls = []

    def failing_video(slug, mode, vertical, fps, cover_path, duration=None, version=1, **kwargs):
        calls.append({"slug": slug, "mode": mode, "version": version, "fail": True})
        raise RuntimeError("ffmpeg crashed on missing codec")

    client, app, orch, output_dir, slug, vdir = _make_seeded_client(tmp_path, failing_video)
    try:
        # 1. Failing video render MUST return 500 and NOT mark completed
        bad = client.post(
            "/api/runs/seo_fin_run/finalize",
            json={"version": 2, "video_mode": "neon_wave", "fps": 30},
        )
        assert bad.status_code == 500
        assert "ffmpeg crashed" in bad.json()["detail"]
        still = client.get("/api/runs/seo_fin_run").json()
        assert still["status"] != "completed"
    finally:
        app.state.catalog.close()
        orch.close()

    # 2. Working video render creates non-empty .mp4 and marks completed with scored SEO kit
    ok_calls = []

    def working_video(slug, mode, vertical, fps, cover_path, duration=None, version=1, **kwargs):
        ok_calls.append({"slug": slug, "mode": mode, "version": version, "fps": fps})
        mp4 = Path(kwargs.get("output_dir") or (tmp_path / "ok_case" / "output" / slug / f"{slug}_v{version}")) / f"{slug}_v{version}_{mode}.mp4"
        mp4.parent.mkdir(parents=True, exist_ok=True)
        mp4.write_bytes(b"\x00\x00\x00\x20ftypmp42" + b"0" * 512)
        return {"slug": slug, "mode": mode, "video_mp4": str(mp4)}

    client2, app2, orch2, output_dir2, slug2, vdir2 = _make_seeded_client(tmp_path / "ok_case", working_video)
    try:
        fin = client2.post(
            "/api/runs/seo_fin_run/finalize",
            json={"version": 2, "video_mode": "neon_wave", "fps": 30},
        )
        assert fin.status_code == 200
        body = fin.json()
        assert body["status"] == "completed"
        assert body["interrupt"] is None
        assert len(ok_calls) == 1 and ok_calls[0]["version"] == 2 and ok_calls[0]["mode"] == "neon_wave"
        assert body["state"]["artifacts"]["video_mp4"].endswith(".mp4")
        assert body["state"]["artifacts"]["video_url"].startswith("/api/output-file/")

        seo = body["state"]["seo_report"]
        assert seo["title"]
        assert seo["seo_score"]["total_score"] >= 70
        assert seo["seo_score"]["packaging_score"] >= 14  # video + cover present
        assert (vdir2 / "seo_kit.json").is_file()

        # Sidebar Runs & History list must also show status == "completed"
        listed = client2.get("/api/runs").json()
        items = listed.get("runs", listed) if isinstance(listed, dict) else listed
        row = next((r for r in items if r.get("thread_id") == "seo_fin_run"), None)
        assert row is not None and row["status"] == "completed"
    finally:
        app2.state.catalog.close()
        orch2.close()


def test_seo_generate_persists_to_disk_and_save_recalculates_score(tmp_path: Path):
    def fake_llm(system_prompt: str, user_payload: str) -> str:
        if "YouTube Music SEO" not in system_prompt:
            return json.dumps(
                {
                    "slug": "bandwidth_full_hai",
                    "title": "Bandwidth Full Hai",
                    "style": "desi_dj_club",
                    "bpm": 132,
                    "duration": 180,
                    "key": "F minor",
                    "lang": "hi",
                    "prompt": "high-energy desi dj club anthem, 132 BPM, F minor, punchy sub-bass",
                    "lyrics_text": "[Intro]\n[Instrumental]\n\n[Drop 1]\nBandwidth full hai!\n\n[Outro]\n[Instrumental Fade Out]",
                }
            )
        return json.dumps(
            {
                "title": "Bandwidth Full Hai | 132 BPM Desi Club Bass Anthem [MFX]",
                "alternate_titles": [
                    "Bandwidth Full Hai (132 BPM Desi DJ Club Mix)",
                    "Desi Club Anthem: Bandwidth Full Hai | 132 BPM",
                    "Bandwidth Full Hai — High Energy Hinglish Bass Drop",
                ],
                "description": (
                    "Turn up Bandwidth Full Hai — a 132 BPM desi dj club anthem in F minor built for non-stop club energy "
                    "and late-night focus. Engineered with punchy sub-bass, crisp claps, and bold Hinglish hooks.\n\n"
                    "0:00 Intro\n0:30 Verse 1\n1:00 Build-Up 1\n1:20 Drop 1\n2:30 Outro\n\n"
                    "Subscribe to MFX, like this track, and save it to your party playlist!\n\n"
                    "#MFX #DesiDJClub #132BPM #HinglishMusic"
                ),
                "tags": [
                    "bandwidth full hai",
                    "desi dj club",
                    "132 bpm",
                    "hinglish rap",
                    "indian edm",
                    "desi bass drop",
                    "club anthem 2026",
                    "MFX",
                    "party mix",
                    "corporate hustle rap",
                    "bass boosted",
                    "workout music",
                    "night drive mix",
                    "hindi club mix",
                    "high energy dj mix",
                ],
                "hashtags": ["#MFX", "#DesiDJClub", "#132BPM", "#HinglishMusic"],
                "chapters": ["0:00 Intro", "0:30 Verse 1", "1:20 Drop 1", "2:30 Outro"],
                "thumbnail_hook": "BANDWIDTH FULL HAI",
                "thumbnail_badge": "132 BPM · DESI CLUB",
            }
        )

    def noop_video(slug, mode, vertical, fps, cover_path, duration=None, **kwargs):
        return {}

    client, app, orch, output_dir, slug, vdir = _make_seeded_client(
        tmp_path, noop_video, static_llm_fn=fake_llm
    )
    try:
        # 1. Generate SEO via dedicated endpoint
        gen = client.post(
            "/api/runs/seo_fin_run/seo/generate",
            json={"version": 2, "search_query": "desi dj club 132 bpm hinglish anthem"},
        )
        assert gen.status_code == 200
        kit = gen.json()["seo_report"]
        assert kit["source"] == "llm+search"
        assert kit["seo_score"]["total_score"] >= 80
        assert (vdir / "seo_kit.json").is_file()
        assert (output_dir / slug / "seo_kit.json").is_file()

        # 2. Reload via GET /api/runs/{tid} and GET /api/runs/{tid}/seo?version=2
        reloaded = client.get("/api/runs/seo_fin_run").json()
        assert reloaded["state"]["seo_report"]["title"] == kit["title"]
        fetched = client.get("/api/runs/seo_fin_run/seo?version=2").json()
        assert fetched["seo_report"]["seo_score"]["total_score"] == kit["seo_score"]["total_score"]

        # 3. Manual save with >500 tag chars triggers live score drop & issue warning
        huge_tags = [f"very long youtube search keyword tag number {i}" for i in range(25)]
        saved = client.post(
            "/api/runs/seo_fin_run/seo/save",
            json={
                "version": 2,
                "title": "Short",
                "description": "Too short",
                "tags": huge_tags,
                "hashtags": [],
            },
        )
        assert saved.status_code == 200
        updated = saved.json()["seo_report"]
        assert updated["title"] == "Short"
        assert updated["seo_score"]["tag_char_count"] > 500
        assert updated["seo_score"]["total_score"] < kit["seo_score"]["total_score"]
        assert any("500-character limit" in iss for iss in updated["seo_score"]["issues"])

        # Persisted to disk
        on_disk = json.loads((vdir / "seo_kit.json").read_text(encoding="utf-8"))
        assert on_disk["title"] == "Short"
    finally:
        app.state.catalog.close()
        orch.close()
