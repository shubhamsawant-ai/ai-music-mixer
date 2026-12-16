import json
from pathlib import Path
import numpy as np
from fastapi.testclient import TestClient
from scipy.io import wavfile

from studio.cockpit.api import create_app
from studio.models.agent_state import TrackSpec
from studio.orchestrator import llm_client
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.services.trend_service import TrendResearchService


def _write_wav(path: Path) -> Path:
    sr = 22050
    t = np.linspace(0, 4.0, int(sr * 4.0), endpoint=False)
    beat_env = 0.5 + 0.5 * np.sin(2 * np.pi * (148.0 / 60.0) * t)
    sig = 0.45 * np.sin(2 * np.pi * 65.0 * t) * beat_env + 0.15 * np.sin(2 * np.pi * 880.0 * t) * (beat_env ** 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(path), sr, (sig * 32767).astype(np.int16))
    return path


def _build_client(tmp_path: Path):
    renders = []

    def fake_render(spec: TrackSpec, lyrics_path: Path):
        renders.append(spec.model_dump())
        wav = _write_wav(tmp_path / "output" / spec.slug / f"{spec.slug}_master.wav")
        return {"master_wav": str(wav)}

    router = RuntimeLLMRouter(
        settings_path=tmp_path / "llm_settings.json",
        auto_detect=False,
    )
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(
            cache_path=tmp_path / "trend_cache.json",
            llm_fn=router,
        ),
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
    return TestClient(app), orch, router, renders


def test_options_and_live_llm_switcher_without_restart(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        llm_client,
        "probe_ollama_models",
        lambda base_url="http://127.0.0.1:11434", timeout=1.0: (True, ["qwen3.5:4b", "gemma4:e4b"]),
    )

    def fake_ollama_builder(model="qwen3.5:4b", base_url="http://127.0.0.1:11434", **kwargs):
        def _call(system_prompt: str, user_payload: str) -> str:
            return json.dumps({
                "lyrics_text": f"[Intro]\n[Instrumental]\n\n[Verse 1]\nLive from {model}\nTight beat pulse\n",
                "voice_suggestion": f"punchy vocal via {model}",
                "hook_options": [f"Hook {model}", "Drop now!", "Push higher!"],
            })
        return _call

    monkeypatch.setattr(llm_client, "build_ollama_callable", fake_ollama_builder)

    client, orch, _, _ = _build_client(tmp_path)
    try:
        # 1. Studio options endpoint
        opt = client.get("/api/options")
        assert opt.status_code == 200
        opt_body = opt.json()
        assert "shamanic_psy_mantra" in opt_body["styles"]
        assert "Eb minor" in opt_body["keys"]
        assert "psy_vortex" in opt_body["video_modes"]

        # 2. Initially offline -> lyrics assist returns 503
        r0 = client.post("/api/assist/lyrics", json={"mood": "dark psytrance"})
        assert r0.status_code == 503

        # 3. Inspect discovered models
        models_resp = client.get("/api/llm/models").json()
        ollama_entry = [p for p in models_resp["providers"] if p["id"] == "ollama"][0]
        assert ollama_entry["reachable"] is True
        assert "gemma4:e4b" in ollama_entry["models"]

        # 4. Live-switch to local Ollama gemma4:e4b (no restart)
        sw = client.post("/api/llm/select", json={"provider": "ollama", "model": "gemma4:e4b"})
        assert sw.status_code == 200
        assert sw.json()["provider"] == "ollama"
        assert sw.json()["model"] == "gemma4:e4b"
        assert (tmp_path / "llm_settings.json").is_file()

        # 5. Assist endpoint immediately uses gemma4:e4b
        r1 = client.post("/api/assist/lyrics", json={"mood": "dark psytrance"})
        assert r1.status_code == 200
        assert "Live from gemma4:e4b" in r1.json()["lyrics_text"]

        # 6. Switch back to offline
        sw_off = client.post("/api/llm/select", json={"provider": "none"})
        assert sw_off.status_code == 200
        assert client.post("/api/assist/lyrics", json={"mood": "dark psytrance"}).status_code == 503
    finally:
        orch.close()


def test_regenerate_history_disk_track_and_ollama_memory_unload(tmp_path: Path, monkeypatch):
    unloaded = []
    monkeypatch.setattr(
        llm_client,
        "probe_ollama_models",
        lambda base_url="http://127.0.0.1:11434", timeout=1.0: (True, ["qwen3.5:4b"]),
    )
    monkeypatch.setattr(
        llm_client,
        "unload_ollama_model",
        lambda model, base_url="http://127.0.0.1:11434", timeout=2.0: unloaded.append(model),
    )

    def fake_ollama_builder(model="qwen3.5:4b", base_url="http://127.0.0.1:11434", **kwargs):
        def _call(system_prompt: str, user_payload: str) -> str:
            if "drafting a TrackSpec" in system_prompt:
                return json.dumps({
                    "mode": "create",
                    "slug": "shamanic_legacy_v3",
                    "title": "Shamanic Legacy AI Redraft",
                    "style": "drift_phonk_aggressive",
                    "bpm": 150,
                    "key": "F minor",
                    "lang": "hi",
                    "voice_type": "male",
                    "voice": "rapid staccato male chant",
                    "prompt": "aggressive drift phonk mantra, 150 BPM, F minor, heavy rolling sub bass",
                    "lyrics_text": "[Intro]\n[Instrumental]\n\n[Verse 1]\nAgni tej raat mein\nBeat chale saath mein\n\n[Drop 1]\n[Instrumental]\n",
                    "video_mode": "psy_vortex",
                })
            return json.dumps({"score": 8.6, "issues": [], "fix_instructions": ""})
        return _call

    monkeypatch.setattr(llm_client, "build_ollama_callable", fake_ollama_builder)

    # Seed a legacy disk_<slug> track on disk (not in SQLite checkpoints)
    legacy_dir = tmp_path / "output" / "shamanic_legacy"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    _write_wav(legacy_dir / "shamanic_legacy_master.wav")
    (legacy_dir / "track.json").write_text(
        json.dumps({
            "status": "completed",
            "user_intent": "Shamanic legacy mantra",
            "spec": {
                "mode": "create",
                "slug": "shamanic_legacy",
                "title": "Shamanic Legacy",
                "style": "shamanic_psy_mantra",
                "bpm": 146,
                "key": "Eb minor",
                "prompt": "fast shamanic psytrance, 146 BPM, Eb minor, rolling sub bass",
                "video_mode": "psy_vortex",
            },
        }),
        encoding="utf-8",
    )

    client, orch, _, renders = _build_client(tmp_path)
    try:
        # Activate local Ollama model so unload hook is exercised
        assert client.post("/api/llm/select", json={"provider": "ollama", "model": "qwen3.5:4b"}).status_code == 200

        # 1. Audio-only regeneration from legacy disk_shamanic_legacy with edited BPM/prompt
        r_audio = client.post(
            "/api/runs/disk_shamanic_legacy/regenerate?wait=true",
            json={
                "scope": "audio_only",
                "spec": {"bpm": 152, "prompt": "fast shamanic psytrance, 152 BPM, Eb minor, heavier kick"},
                "new_version": True,
                "auto_approve": True,
                "pause_after_render": False,
                "thread_id": "regen_audio_v2",
            },
        )
        assert r_audio.status_code == 200
        d_audio = r_audio.json()
        assert d_audio["status"] == "completed"
        assert d_audio["state"]["parent_thread_id"] == "disk_shamanic_legacy"
        assert d_audio["state"]["spec"]["slug"] == "shamanic_legacy"
        assert d_audio["state"]["current_version"] == 2
        assert d_audio["state"]["spec"]["bpm"] == 152
        # Original disk track remains untouched while v2 gets its own directory
        assert (legacy_dir / "track.json").is_file()
        assert (tmp_path / "output" / "shamanic_legacy" / "shamanic_legacy_v2" / "track.json").is_file()
        # Local Ollama memory was unloaded before render_audio
        assert "qwen3.5:4b" in unloaded
        assert len(renders) == 1

        # 2. Spec-only regeneration from regen_audio_v2 -> drafts fresh AI spec & pauses at Pre-HITL
        r_spec = client.post(
            "/api/runs/regen_audio_v2/regenerate?wait=true",
            json={
                "scope": "spec_only",
                "instruction": "Make it darker drift phonk at 150 BPM",
                "new_version": True,
                "auto_approve": False,
                "pause_after_render": True,
                "thread_id": "regen_spec_v3",
            },
        )
        assert r_spec.status_code == 200
        d_spec = r_spec.json()
        assert d_spec["status"] == "awaiting_hitl"
        assert d_spec["interrupts"][0]["type"] == "spec_review"
        assert d_spec["state"]["parent_thread_id"] == "regen_audio_v2"
        assert d_spec["state"]["spec"]["slug"] == "shamanic_legacy"
        assert d_spec["state"]["spec"]["style"] == "drift_phonk_aggressive"
        assert "Agni tej" in d_spec["state"]["spec"]["lyrics_text"]
    finally:
        orch.close()


def test_regenerate_failed_run_without_spec_recovers_cleanly(tmp_path: Path):
    client, orch, _, _ = _build_client(tmp_path)
    try:
        # Simulate a run that errored after trend_scout (before spec_drafter wrote a spec)
        cfg = orch._config("failed_no_spec")
        orch.graph.update_state(
            cfg,
            {
                "thread_id": "failed_no_spec",
                "user_intent": "Aggressive cyber phonk workout",
                "mode": "create",
                "status": "trend_researched",
            },
            as_node="trend_scout",
        )

        # 1. audio_only with blank UI fields returns clean 400 (not 500)
        r_bad = client.post(
            "/api/runs/failed_no_spec/regenerate?wait=true",
            json={
                "scope": "audio_only",
                "spec": {"title": "", "style": "", "bpm": 148, "key": "Eb minor", "prompt": ""},
            },
        )
        assert r_bad.status_code == 400
        assert "Full Re-Generate" in r_bad.json()["detail"]

        # 2. full regeneration recovers cleanly from user_intent and reaches Pre-HITL
        r_full = client.post(
            "/api/runs/failed_no_spec/regenerate?wait=true",
            json={
                "scope": "full",
                "spec": {"title": "", "style": "", "bpm": 148, "key": "Eb minor", "prompt": ""},
                "auto_approve": False,
                "pause_after_render": True,
                "thread_id": "recovered_full_run",
            },
        )
        assert r_full.status_code == 200
        d_full = r_full.json()
        assert d_full["status"] == "awaiting_hitl"
        assert d_full["state"]["parent_thread_id"] == "failed_no_spec"
        assert d_full["state"]["spec"]["slug"] == "aggressive_cyber_phonk_workout"
    finally:
        orch.close()


def test_style_normalizer_splits_llm_eq_notes_into_prompt():
    from studio.orchestrator.studio_adapter import StudioAdapter
    from studio.orchestrator.style_utils import normalize_style

    style, extra = normalize_style("drift_phonk_aggressive, air boost 10kHz")
    assert style == "drift_phonk_aggressive"
    assert extra == "air boost 10kHz"

    spec = TrackSpec(
        mode="create",
        slug="gym_test",
        title="Gym Test",
        style="drift_phonk_aggressive, air boost 10kHz",
        bpm=150,
        key="G minor",
        prompt="hardstyle gym anthem, 150 BPM",
    )
    cmd = StudioAdapter().build_audio_command(spec)
    assert cmd[cmd.index("--style") + 1] == "drift_phonk_aggressive"
    assert "air boost 10kHz" in cmd[cmd.index("--prompt") + 1]


def test_dirty_style_auto_cleaned_before_pre_judge_and_mode_scoped(tmp_path: Path):
    from studio.orchestrator.style_utils import get_valid_styles, normalize_style

    # Create mode excludes remix-only presets and maps hardstyle_gym -> hardstyle_pr
    assert "hardstyle_gym" not in get_valid_styles(mode="create")
    assert normalize_style("hardstyle_gym", mode="create")[0] == "hardstyle_pr"

    client, orch, _, _ = _build_client(tmp_path)
    try:
        r = client.post(
            "/api/runs?wait=true",
            json={
                "user_intent": "Aggressive gym phonk",
                "auto_approve": False,
                "pause_after_render": False,
                "thread_id": "dirty_style_run",
                "initial_spec": {
                    "style": "drift_phonk_aggressive, air boost 10kHz",
                    "bpm": 148,
                },
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["state"]["spec"]["style"] == "drift_phonk_aggressive"
        assert "air boost 10kHz" in body["state"]["spec"]["prompt"]
        pre_issues = body["state"]["pre_verdict"]["issues"]
        assert not any("Unknown style" in i for i in pre_issues)
    finally:
        orch.close()
