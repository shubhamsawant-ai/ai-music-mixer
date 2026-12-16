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


def _write_wav(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        wf.writeframes(struct.pack("<" + "h" * 1000, *([500] * 1000)))
    return path


def test_permanent_delete_removes_all_related_versions_of_versions_and_preserves_unrelated_files(tmp_path: Path):
    output_dir = tmp_path / "output"
    lyrics_dir = tmp_path / "lyrics"
    vocal_dir = tmp_path / "vocal"
    lyrics_dir.mkdir(parents=True, exist_ok=True)
    vocal_dir.mkdir(parents=True, exist_ok=True)

    # Seed target track with:
    #   1) Nested versions v1 & v2 under output/neon_thunder/
    #   2) A version-of-a-version folder under output/neon_thunder_v2/neon_thunder_v2_v1/
    #   3) A legacy flat version folder output/neon_thunder_v3/
    #   4) Matching lyrics files
    _write_wav(output_dir / "neon_thunder" / "neon_thunder_v1" / "neon_thunder_v1_master.wav")
    _write_wav(output_dir / "neon_thunder" / "neon_thunder_v2" / "neon_thunder_v2_master.wav")
    (output_dir / "neon_thunder" / "neon_thunder_v2" / "seo_kit.json").write_text(
        json.dumps({"title": "Neon Thunder v2"}), encoding="utf-8"
    )
    _write_wav(output_dir / "neon_thunder_v2" / "neon_thunder_v2_v1" / "neon_thunder_v2_v1_master.wav")
    _write_wav(output_dir / "neon_thunder_v3" / "neon_thunder_v3_master.wav")
    (lyrics_dir / "neon_thunder.txt").write_text("[Verse 1]\nThunder", encoding="utf-8")
    (lyrics_dir / "neon_thunder_v2.txt").write_text("[Verse 1]\nThunder v2", encoding="utf-8")

    # Seed unrelated track & reusable vocal source that MUST survive untouched
    keep_wav = _write_wav(output_dir / "keep_me" / "keep_me_v1" / "keep_me_v1_master.wav")
    keep_vocal = _write_wav(vocal_dir / "neon_thunder_source_vocal.wav")

    router = RuntimeLLMRouter(settings_path=tmp_path / "llm_settings.json", auto_detect=False)
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
        lyrics_dir=lyrics_dir,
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
        # Create two related runs (original + versioned regen) + one unrelated run
        for tid, slug, title in (
            ("perm_del_v1", "neon_thunder", "Neon Thunder"),
            ("perm_del_v2", "neon_thunder_v2", "Neon Thunder v2"),
            ("keep_run_1", "keep_me", "Keep Me"),
        ):
            r = client.post(
                "/api/runs?wait=true",
                json={
                    "user_intent": f"{title} 134 BPM bass anthem",
                    "auto_approve": False,
                    "pause_after_render": True,
                    "thread_id": tid,
                    "initial_spec": {
                        "slug": slug,
                        "title": title,
                        "style": "desi_dj_club",
                        "bpm": 134,
                        "key": "A minor",
                    },
                },
            )
            assert r.status_code == 200

        # Permanently delete from the child/versioned run -> must sweep v1, v2, v2_v1, v3 & parent thread
        res = client.delete("/api/runs/perm_del_v2/permanent")
        assert res.status_code == 200
        body = res.json()
        assert body["deleted"] is True
        assert "neon_thunder" in body["root_slugs"]
        assert "perm_del_v1" in body["deleted_thread_ids"]
        assert "perm_del_v2" in body["deleted_thread_ids"]

        # Verify ALL related version folders and lyrics files are gone from disk
        assert not (output_dir / "neon_thunder").exists()
        assert not (output_dir / "neon_thunder_v2").exists()
        assert not (output_dir / "neon_thunder_v3").exists()
        assert not (lyrics_dir / "neon_thunder.txt").exists()
        assert not (lyrics_dir / "neon_thunder_v2.txt").exists()

        # Verify unrelated track and vocal/ source survived untouched
        assert keep_wav.is_file()
        assert keep_vocal.is_file()

        # Trigger catalog backfill and verify NO deleted run or ghost disk_* entry reappears
        if hasattr(app.state.catalog, "backfill"):
            app.state.catalog.backfill(output_dir)

        listed = client.get("/api/runs").json()
        items = listed.get("runs", listed) if isinstance(listed, dict) else listed
        tids_left = {str(x.get("thread_id") or "") for x in items}
        assert "perm_del_v1" not in tids_left
        assert "perm_del_v2" not in tids_left
        assert not any("neon_thunder" in t for t in tids_left)
        assert "keep_run_1" in tids_left
    finally:
        app.state.catalog.close()
        orch.close()
