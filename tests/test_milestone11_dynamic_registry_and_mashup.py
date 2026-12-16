from __future__ import annotations

import base64
import io
import math
import struct
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from studio.cockpit.api import create_app
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.music_registry import set_default_registry_path
from studio.services.trend_service import TrendResearchService


def _make_sine_wav_bytes(freq_hz: float = 220.0, duration_sec: float = 1.2, sr: int = 22050) -> bytes:
    buf = io.BytesIO()
    n_frames = int(duration_sec * sr)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        samples = [int(14000 * math.sin(2.0 * math.pi * freq_hz * i / sr)) for i in range(n_frames)]
        wf.writeframes(struct.pack("<" + "h" * n_frames, *samples))
    return buf.getvalue()


def test_dynamic_languages_styles_and_multi_vocal_mashup_with_seo_binding(tmp_path: Path):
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
    client = TestClient(app)

    try:
        # 1. Built-in expanded languages & vocal-mix styles appear in /api/options
        opts = client.get("/api/options").json()
        for code in ("en", "hi", "hinglish", "pa", "punglish", "ta", "te", "sa"):
            assert code in opts["languages"]
        assert "bollywood_club_mashup" in opts["mashup_styles"]
        assert "punjabi_bhangra_edm" in opts["mashup_styles"]

        # 2. Add custom language & custom vocal-mix style dynamically via API
        r_lang = client.post(
            "/api/registry/languages",
            json={
                "code": "bho",
                "label": "Bhojpuri",
                "seo_keywords": "bhojpuri dj remix, bhojpuri bass mashup",
                "seo_hashtags": "#BhojpuriRemix #DesiDJ",
            },
        )
        assert r_lang.status_code == 200
        assert r_lang.json()["language"]["code"] == "bho"

        r_style = client.post(
            "/api/registry/styles",
            json={
                "label": "Garba Bass House",
                "default_bpm": 126,
                "target_lufs": -9.0,
                "acestep_tags": "garba dholak groove, bass house sub, vocal pocket",
                "seo_keywords": "garba bass house, navratri mashup",
                "modes": ["create", "remix", "mashup"],
            },
        )
        assert r_style.status_code == 200
        assert r_style.json()["style"]["id"] == "garba_bass_house"

        opts2 = client.get("/api/options").json()
        assert "bho" in opts2["languages"]
        assert "garba_bass_house" in opts2["styles"]
        assert "garba_bass_house" in opts2["mashup_styles"]

        # 3. Upload two distinct songs to vocal/
        song_a_b64 = base64.b64encode(_make_sine_wav_bytes(220.0, 1.2)).decode("ascii")
        song_b_b64 = base64.b64encode(_make_sine_wav_bytes(261.6, 1.2)).decode("ascii")
        u1 = client.post(
            "/api/vocals/upload",
            json={"filename": "kesariya_hook.wav", "data_url": f"data:audio/wav;base64,{song_a_b64}"},
        )
        u2 = client.post(
            "/api/vocals/upload",
            json={"filename": "brown_munde_verse.wav", "data_url": f"data:audio/wav;base64,{song_b_b64}"},
        )
        assert u1.status_code == 200 and u2.status_code == 200
        p1 = u1.json()["item"]["path"]
        p2 = u2.json()["item"]["path"]

        # 4. Plan harmonic + tempo-locked mashup
        sources = [
            {
                "source_path": p1,
                "label": "Kesariya Hook",
                "role": "lead_vocal",
                "use_stem": "full",
                "start_sec": 0.0,
                "end_sec": 1.0,
                "target_offset_sec": 0.0,
                "gain_db": 0.0,
                "fade_sec": 0.1,
                "detected_bpm": 120.0,
                "detected_key": "A minor",
                "lyrics_snippet": "Kesariya tera ishq hai piya",
            },
            {
                "source_path": p2,
                "label": "Brown Munde Verse",
                "role": "hook_vocal",
                "use_stem": "full",
                "start_sec": 0.0,
                "end_sec": 1.0,
                "target_offset_sec": 0.8,
                "gain_db": -1.0,
                "fade_sec": 0.1,
                "detected_bpm": 126.0,
                "detected_key": "C major",
                "lyrics_snippet": "Brown munde club beat drop",
            },
        ]
        plan_res = client.post(
            "/api/mashup/plan",
            json={
                "title": "Kesariya x Brown Munde",
                "style": "punjabi_bhangra_edm",
                "language": "punglish",
                "backing_mode": "none",
                "custom_lyrics": "[Drop]\nHands up in the club tonight",
                "sources": sources,
            },
        )
        assert plan_res.status_code == 200
        plan_body = plan_res.json()
        assert plan_body["master_bpm"] == 124.0
        assert len(plan_body["tracks"]) == 2
        # A minor <-> C major are relative keys -> 0 semitones shift & excellent compatibility
        assert plan_body["tracks"][1]["pitch_shift_semitones"] == 0
        assert plan_body["tracks"][1]["harmonic_compatibility"] == "excellent"

        # 5. Render mashup -> produces versioned master WAV + bound YouTube SEO + embedded metadata
        ren = client.post(
            "/api/mashup/render",
            json={
                "title": "Kesariya x Brown Munde",
                "style": "punjabi_bhangra_edm",
                "language": "punglish",
                "backing_mode": "none",
                "custom_lyrics": "[Drop]\nHands up in the club tonight",
                "sources": sources,
                "extract_stems_if_missing": False,
                "auto_generate_seo": True,
                "auto_embed_metadata": True,
            },
        )
        assert ren.status_code == 200
        r_body = ren.json()
        assert Path(r_body["artifacts"]["master_wav"]).is_file()
        assert r_body["seo_report"]["seo_score"]["total_score"] >= 70
        assert "Kesariya Hook x Brown Munde Verse" in r_body["seo_report"]["description"]
        assert r_body["metadata_record"]["metadata"]["custom_tags"]["workflow_mode"] == "mashup"
        assert r_body["metadata_record"]["metadata"]["custom_tags"]["mashup_sources"] == "Kesariya Hook x Brown Munde Verse"

        # Verify persisted seo_kit.json & metadata.json inside version directory
        vdir = Path(r_body["artifacts"]["track_dir"])
        assert (vdir / "seo_kit.json").is_file()
        assert (vdir / "metadata.json").is_file()
        assert (vdir / "mashup_manifest.json").is_file()
    finally:
        set_default_registry_path(Path("data/music_registry.json"))
        app.state.catalog.close()
        orch.close()
