import json
from pathlib import Path
import numpy as np
from fastapi.testclient import TestClient
from scipy.io import wavfile

from studio.cockpit.api import create_app
from studio.models.agent_state import TrackSpec
from studio.orchestrator.evaluators import evaluate_post_render
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.orchestrator.studio_adapter import StudioAdapter
from studio.orchestrator.style_utils import get_valid_styles, normalize_style
from studio.services.trend_service import TrendResearchService


def _write_gentle_ambient_wav(path: Path) -> Path:
    """Soft mid-frequency pad chord (low sub-bass, low onset density) mimicking relaxing music."""
    sr = 22050
    t = np.linspace(0, 4.0, int(sr * 4.0), endpoint=False)
    env = 0.7 + 0.3 * np.sin(2 * np.pi * 0.25 * t)
    sig = (
        0.04 * np.sin(2 * np.pi * 65.0 * t)
        + 0.25 * np.sin(2 * np.pi * 261.6 * t)
        + 0.20 * np.sin(2 * np.pi * 329.6 * t)
        + 0.15 * np.sin(2 * np.pi * 392.0 * t)
    ) * env
    path.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(path), sr, (sig * 32767).astype(np.int16))
    return path


def test_relaxing_ambient_preset_and_category_aware_judge(tmp_path: Path):
    # 1. relaxing_ambient exists in create styles and maps relax aliases
    create_styles = get_valid_styles(mode="create")
    assert "relaxing_ambient" in create_styles
    assert normalize_style("relaxing music", mode="create")[0] == "relaxing_ambient"

    # 2. StudioAdapter builds valid CLI command with --style relaxing_ambient
    relax_spec = TrackSpec(
        mode="create",
        slug="calm_evening_relax",
        title="Calm Evening Relax",
        style="relaxing_ambient",
        bpm=76,
        key="C major",
        target_lufs=-13.0,
        prompt="soothing relaxing ambient chill, 76 BPM, C major, warm pads, felt piano",
    )
    cmd = StudioAdapter().build_audio_command(relax_spec)
    assert cmd[cmd.index("--style") + 1] == "relaxing_ambient"

    # 3. Category-aware Post-Render Judge does NOT penalize gentle relax audio for lacking club sub-bass
    wav = _write_gentle_ambient_wav(tmp_path / "relax_master.wav")
    _, verdict = evaluate_post_render(wav, relax_spec, llm_judge=None)
    assert not any("sub_bass" in i for i in verdict.issues)


def test_judge_fix_endpoint_and_category_plan_api(tmp_path: Path):
    def fake_llm(system_prompt: str, user_payload: str) -> str:
        return json.dumps({
            "relatability_summary": "Switched to relaxing_ambient at 76 BPM with warm felt piano and gentle dynamics.",
            "build_steps": [
                {
                    "step": 1,
                    "section": "[Intro]",
                    "goal": "Set calm breathing pace",
                    "music_cue": "Warm pad swell and rain texture",
                    "script_cue": "[Instrumental]",
                },
                {
                    "step": 2,
                    "section": "[Verse 1]",
                    "goal": "Introduce soothing felt piano",
                    "music_cue": "76 BPM felt piano arpeggios",
                    "script_cue": "Breathe in slow, let the noise fade away",
                },
            ],
            "fix_suggestions": [
                {
                    "id": "make_relaxing",
                    "label": "Tune Mix for Deep Relaxation",
                    "reason": "Replaces aggressive club cues with warm relaxing ambient palette.",
                    "recommended_action": "rerender",
                    "patch": {
                        "style": "relaxing_ambient, gentle warm EQ",
                        "bpm": 76,
                        "target_lufs": -13.0,
                        "prompt": "soothing relaxing ambient chill, 76 BPM, C major, felt piano, warm pads",
                    },
                }
            ],
        })

    router = RuntimeLLMRouter(
        settings_path=tmp_path / "llm_settings.json",
        static_llm_fn=fake_llm,
        auto_detect=False,
    )
    deps = OrchestratorDeps(
        trend_service=TrendResearchService(cache_path=tmp_path / "trend_cache.json", llm_fn=router),
        llm_router=router,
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
        # 1. /api/options exposes categories including gym & relax + relaxing_ambient style
        opts = client.get("/api/options").json()
        cat_ids = [c["id"] for c in opts["categories"]]
        assert "gym" in cat_ids and "relax" in cat_ids
        assert "relaxing_ambient" in opts["styles"]

        # 2. /api/categories/relax/plan returns 6 build steps + script template
        plan = client.get("/api/categories/relax/plan").json()
        assert plan["default_style"] == "relaxing_ambient"
        assert len(plan["build_steps"]) >= 5
        assert "[Intro]" in plan["script_template"]

        # 3. POST /api/assist/judge-fix sanitizes style EQ notes into prompt and returns build steps
        res = client.post(
            "/api/assist/judge-fix",
            json={
                "user_intent": "Relaxing meditation music after work",
                "category": "relax",
                "spec": {
                    "title": "Evening Calm",
                    "style": "hardstyle_pr",
                    "bpm": 150,
                    "key": "G minor",
                    "prompt": "loud hardstyle gym anthem",
                },
                "post_verdict": {"score": 5.5, "issues": ["Too aggressive for relaxing music"]},
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["source"] == "llm"
        assert body["category"] == "relax"
        patch = body["fix_suggestions"][0]["patch"]
        assert patch["style"] == "relaxing_ambient"
        assert "gentle warm EQ" in patch["prompt"]
        assert patch["bpm"] == 76
        assert patch["target_lufs"] == -13.0

        # 4. UI exposes judge fix controls & category selector
        html = client.get("/").text
        assert 'id="runCategory"' in html
        assert 'id="judgeFixBtn"' in html
        assert 'id="categoryBuildStepsBox"' in html
    finally:
        app.state.catalog.close()
        orch.close()


def test_prompt_amendment_preserves_existing_details_and_lyrics_aliases():
    from studio.orchestrator.assist import _sanitize_suggestion_patch

    base_spec = TrackSpec(
        mode="create",
        slug="hardstyle_gym",
        title="Gym Anthem",
        style="hardstyle_pr",
        bpm=150,
        key="G minor",
        target_lufs=-8.0,
        prompt="hardstyle gym anthem, 150 BPM, G minor, orchestral strings, abrupt pre-drop pause, soaring supersaw lead",
        lyrics_text="[Intro]\nOld line\n",
    )

    # 1. Dead-air + loudness patch AMENDS prompt (preserves orchestral strings & supersaw, strips pause)
    patch = _sanitize_suggestion_patch(
        {
            "target_lufs": -7.5,
            "prompt": "Eliminate silence gaps and fix mastering loudness, punchy bass-boosted drops",
            "lyrics": {"[Intro]": "Push through the pain", "[Drop 1]": "Rise up now"},
        },
        base_spec,
        label="Eliminate Silence Gaps and Fix Mastering Loudness",
        reason="Remove 2.67s dead-air gap and raise loudness to -7.5 LUFS",
    )
    assert "orchestral strings" in patch["prompt"]
    assert "soaring supersaw lead" in patch["prompt"]
    assert "abrupt pre-drop pause" not in patch["prompt"].lower()
    assert "Eliminate silence gaps" not in patch["prompt"]
    assert "punchy bass-boosted drops" in patch["prompt"]
    assert "continuous non-stop energy" in patch["prompt"]
    assert patch["target_lufs"] == -7.5
    assert "[Intro]" in patch["lyrics_text"] and "Push through the pain" in patch["lyrics_text"]
