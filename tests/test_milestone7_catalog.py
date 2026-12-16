import json
from pathlib import Path
import numpy as np
from fastapi.testclient import TestClient
from scipy.io import wavfile

from studio.cockpit.api import create_app
from studio.models.agent_state import TrackSpec
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.trend_service import TrendResearchService


def _write_wav(path: Path, bass_gain: float = 0.45) -> Path:
    sr = 22050
    t = np.linspace(0, 4.0, int(sr * 4.0), endpoint=False)
    beat_env = 0.5 + 0.5 * np.sin(2 * np.pi * (148.0 / 60.0) * t)
    sig = bass_gain * np.sin(2 * np.pi * 65.0 * t) * beat_env + 0.15 * np.sin(2 * np.pi * 880.0 * t) * (beat_env ** 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(path), sr, (sig * 32767).astype(np.int16))
    return path


def test_catalog_backfill_autosync_compare_and_delete_run(tmp_path: Path):
    # Seed a legacy track on disk before app startup to verify automatic backfill
    legacy_dir = tmp_path / "output" / "legacy_mantra"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    _write_wav(legacy_dir / "legacy_mantra_master.wav", bass_gain=0.25)
    (legacy_dir / "track.json").write_text(
        json.dumps({
            "status": "completed",
            "spec": {
                "mode": "create",
                "slug": "legacy_mantra",
                "title": "Legacy Mantra",
                "style": "shamanic_psy_mantra",
                "bpm": 144,
                "key": "Eb minor",
                "duration": 120,
            },
            "audio_metrics": {
                "duration_sec": 4.0,
                "detected_bpm": 144.0,
                "bpm_delta": 0.0,
                "onset_density_per_sec": 3.0,
                "sub_bass_ratio": 0.20,
                "vocal_mid_ratio": 0.30,
                "high_air_ratio": 0.10,
                "rms_db": -10.5,
                "crest_factor_db": 8.2,
                "max_silence_gap_sec": 0.2,
                "drop_to_verse_sub_contrast": 1.2,
            },
            "post_verdict": {"score": 7.5, "passed": True},
        }),
        encoding="utf-8",
    )

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        wav = _write_wav(tmp_path / "output" / spec.slug / f"{spec.slug}_master.wav", bass_gain=0.55)
        return {"master_wav": str(wav)}

    router = RuntimeLLMRouter(settings_path=tmp_path / "llm_settings.json", auto_detect=False)
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
        render_audio_fn=fake_render,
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
        # 1. Legacy track is automatically backfilled into SQLite catalog
        cat1 = client.get("/api/catalog?style=shamanic_psy_mantra&min_bpm=140").json()
        assert len(cat1) == 1
        assert cat1[0]["slug"] == "legacy_mantra"

        # 2. Regenerate v2 from legacy_mantra -> auto-syncs into catalog
        r_v2 = client.post(
            "/api/runs/disk_legacy_mantra/regenerate?wait=true",
            json={
                "scope": "audio_only",
                "spec": {"bpm": 148, "duration": 150, "prompt": "fast shamanic psytrance, 148 BPM, heavier sub"},
                "new_version": True,
                "auto_approve": True,
                "pause_after_render": False,
                "thread_id": "cat_v2_thread",
            },
        )
        assert r_v2.status_code == 200
        assert r_v2.json()["status"] == "completed"

        # 3. Compare legacy_mantra_v2 against legacy_mantra
        cmp_resp = client.get("/api/catalog/legacy_mantra_v2/compare")
        assert cmp_resp.status_code == 200
        cmp_body = cmp_resp.json()
        assert cmp_body["baseline"]["slug"] == "legacy_mantra"
        assert cmp_body["target"]["slug"] == "legacy_mantra_v2"
        assert cmp_body["metric_deltas"]["sub_bass_ratio"] is not None

        # 4. Delete checkpoint thread cleanly
        del_resp = client.delete("/api/runs/cat_v2_thread")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True
        assert client.delete("/api/runs/cat_v2_thread").status_code == 404
    finally:
        app.state.catalog.close()
        orch.close()
