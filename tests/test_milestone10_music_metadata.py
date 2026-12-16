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
        wf.writeframes(struct.pack("<" + "h" * n_frames, *([900] * n_frames)))
    return path


def test_music_metadata_inspect_review_and_embed_roundtrip(tmp_path: Path):
    output_dir = tmp_path / "output"
    slug = "neon_ghats"
    vdir = output_dir / slug / f"{slug}_v1"
    _write_test_wav(vdir / f"{slug}_v1_master.wav")

    def fake_llm(system_prompt: str, user_payload: str) -> str:
        if "Audio Metadata Optimizer" in system_prompt:
            return json.dumps(
                {
                    "llm_notes": "Clean up the slug title and include BPM/genre keywords for stronger YouTube search alignment.",
                    "suggested_patch": {
                        "title": "Neon Ghats | 124 BPM Shamanic Desi Garage Mix [MFX]",
                        "genre": "Shamanic Psy Mantra",
                    },
                }
            )
        return json.dumps(
            {
                "slug": slug,
                "title": "Neon Ghats",
                "style": "shamanic_psy_mantra",
                "bpm": 124,
                "duration": 140,
                "key": "F# minor",
                "lang": "en",
                "prompt": "desi bass future garage 124 bpm F# minor sitar plucks",
                "lyrics_text": "[Verse 1]\nMidnight in the alleyways",
            }
        )

    router = RuntimeLLMRouter(
        settings_path=tmp_path / "llm_settings.json",
        static_llm_fn=fake_llm,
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
        output_dir=output_dir,
        cover_dir=tmp_path / "cover_image",
        static_dir=Path("studio/cockpit/static"),
    )
    client = TestClient(app)
    try:
        r = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Neon Ghats 124 BPM future garage desi bass",
                "auto_approve": False,
                "pause_after_render": True,
                "thread_id": "meta_test_run",
                "initial_spec": {
                    "slug": slug,
                    "title": "Neon Ghats",
                    "style": "shamanic_psy_mantra",
                    "bpm": 124,
                    "key": "F# minor",
                },
            },
        )
        assert r.status_code == 200

        # 1. Inspect metadata + embedded files
        got = client.get("/api/runs/meta_test_run/metadata?version=1")
        assert got.status_code == 200
        g_body = got.json()
        assert g_body["embedded_files"]["master_wav"]["exists"] is True
        assert g_body["youtube_optimized"]["bpm"] == "124"

        # 2. Manual weak metadata -> Verify & Review CTA catches issues and returns LLM+rules patch
        rev = client.post(
            "/api/runs/meta_test_run/metadata/review",
            json={
                "version": 1,
                "use_llm": True,
                "metadata": {
                    "title": "neon_ghats_v1.wav",
                    "artist": "",
                    "album": "",
                    "genre": "shamanic_psy_mantra",
                    "date": "",
                    "bpm": "",
                    "initial_key": "",
                    "comment": "short",
                    "keywords": [],
                    "hashtags": [],
                },
            },
        )
        assert rev.status_code == 200
        review = rev.json()["review"]
        assert review["source"] == "llm+rules"
        assert review["verdict"] == "missing_critical"
        assert review["score"] < 60
        assert "title" in review["suggested_patch"]
        assert "artist" in review["suggested_patch"]
        assert review["llm_notes"]

        # 3. Save YouTube-optimized metadata -> embeds into WAV + saves metadata.json + improves score
        optimized = g_body["youtube_optimized"]
        saved = client.post(
            "/api/runs/meta_test_run/metadata/save",
            json={"version": 1, "metadata": optimized, "embed_files": True},
        )
        assert saved.status_code == 200
        s_body = saved.json()
        assert s_body["review"]["score"] > review["score"]
        assert (vdir / "metadata.json").is_file()
        assert (output_dir / slug / "metadata.json").is_file()

        # Reload verifies persistence + embedded file probe
        reloaded = client.get("/api/runs/meta_test_run/metadata?version=1").json()
        assert reloaded["metadata"]["title"] == optimized["title"]
        assert reloaded["metadata"]["artist"] == "MFX"
    finally:
        app.state.catalog.close()
        orch.close()


def test_dynamic_defaults_and_custom_tags_roundtrip(tmp_path: Path):
    output_dir = tmp_path / "output"
    slug = "vibe_drive"
    vdir = output_dir / slug / f"{slug}_v1"
    _write_test_wav(vdir / f"{slug}_v1_master.wav")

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
        # 1. Update dynamic studio defaults via API (no hardcoded constant)
        d_res = client.post(
            "/api/metadata/defaults",
            json={
                "artist": "Vibe Engine",
                "publisher": "Vibe Engine Records",
                "default_hashtag": "#VibeEngine",
                "custom_tags": {"channel": "Vibe Engine"},
            },
        )
        assert d_res.status_code == 200
        assert d_res.json()["artist"] == "Vibe Engine"

        r = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Vibe Drive 128 BPM midnight trance",
                "auto_approve": False,
                "pause_after_render": True,
                "thread_id": "dyn_meta_run",
                "initial_spec": {
                    "slug": slug,
                    "title": "Vibe Drive",
                    "style": "uplifting_trance",
                    "bpm": 128,
                    "key": "A minor",
                },
            },
        )
        assert r.status_code == 200

        # 2. Track metadata dynamically inherits updated defaults
        got = client.get("/api/runs/dyn_meta_run/metadata?version=1").json()
        assert got["youtube_optimized"]["artist"] == "Vibe Engine"
        assert got["youtube_optimized"]["publisher"] == "Vibe Engine Records"
        assert "#VibeEngine" in got["youtube_optimized"]["hashtags"]
        assert got["youtube_optimized"]["custom_tags"]["channel"] == "Vibe Engine"

        # 3. Save arbitrary dynamic custom_tags and verify persistence
        meta_to_save = dict(got["youtube_optimized"])
        meta_to_save["custom_tags"] = {
            "channel": "Vibe Engine",
            "isrc": "INVE2600042",
            "mood": "midnight drive",
        }
        saved = client.post(
            "/api/runs/dyn_meta_run/metadata/save",
            json={"version": 1, "metadata": meta_to_save, "embed_files": True},
        )
        assert saved.status_code == 200
        assert saved.json()["metadata"]["custom_tags"]["isrc"] == "INVE2600042"
        assert any(c["field"] == "custom_tags" for c in saved.json()["review"]["checks"])

        reloaded = client.get("/api/runs/dyn_meta_run/metadata?version=1").json()
        assert reloaded["metadata"]["custom_tags"]["mood"] == "midnight drive"
    finally:
        app.state.catalog.close()
        orch.close()
