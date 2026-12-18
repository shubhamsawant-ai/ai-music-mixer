from __future__ import annotations

import json

from studio.models.session import ArrangementSection, SessionCreateRequest
from studio.orchestrator.ai_assistant import prepare_lyric_prompt, suggest_lyrics
from studio.services.session_gate_service import StudioGateService
from studio.services.track_creation_service import (
    TrackCreationService,
    generate_idea_aligned_prompt,
    resolve_language_profile,
    verify_lyrics_with_models,
)


def test_creation_modes_language_and_prompts(gate_service: StudioGateService) -> None:
    svc = TrackCreationService()
    sections = [
        ArrangementSection(id="intro", name="Intro", bars=4, energy=0.3),
        ArrangementSection(id="verse_1", name="Verse 1", bars=8, energy=0.6),
        ArrangementSection(id="drop_1", name="Drop / Chorus 1", bars=8, energy=0.9),
    ]

    inst_fields = svc.prepare_creation_spec_fields(
        req=SessionCreateRequest(concept="Synth bed", creation_mode="instrumental_only", allow_network=False),
        title="Synth Bed",
        concept="Synth bed",
        style="cyber_synth_action",
        style_label="Cyberpunk Synth Action",
        language="instrumental",
        language_label="Instrumental",
        bpm=135.0,
        sections=sections,
    )
    assert inst_fields["skip_lyrics"] is True
    assert inst_fields["voice_type"] == "instrumental"

    code, label, _ = resolve_language_profile("sanskrit", "")
    assert code == "sa" and label == "Sanskrit"

    lyrics, voice = svc.build_structured_script(
        title="Rudra Groove",
        concept="shiva rudra tandav energy",
        style="psy_trance_tandav",
        style_label="Psytrance Tandav / Vedic Rave",
        language="sa",
        language_label="Sanskrit",
        bpm=144.0,
        voice_type="male",
        sections=sections,
    )
    assert "Shivaya" in lyrics or "Mahadev" in lyrics
    assert len(voice) > 0

    prompt = generate_idea_aligned_prompt(
        concept="aggressive drift phonk workout",
        style_id="aggressive_phonk_rave",
        style_label="Aggressive Drift Phonk Rave",
        acestep_tags="aggressive drift phonk rave, distorted 808 sub bass",
        language_label="Sanskrit",
        bpm=146.0,
        key="G minor",
        duration_sec=180,
    )
    assert "146 BPM" in prompt and "aggressive" in prompt.lower()

    ver_rep = verify_lyrics_with_models(
        lyrics_text=lyrics,
        title="Rudra Groove",
        concept="shiva rudra tandav",
        language="sa",
        language_label="Sanskrit",
        style="psy_trance_tandav",
        style_label="Psytrance Tandav / Vedic Rave",
        bpm=144.0,
        models_or_callables=[
            (
                "audit_model",
                lambda _s, _u: '{"model": "audit_model", "score": 9.0, "language_match": true, "issues": []}',
            )
        ],
    )
    assert ver_rep["models_checked"] == 1
    assert ver_rep["language_match"] is True

    manifest = gate_service.create_session(
        SessionCreateRequest(concept="aggressive heavy drift phonk rave", allow_network=False)
    )
    assert manifest.spec.master_bpm >= 138.0


def test_lyrics_prompt_uses_title_and_arrangement_context(monkeypatch) -> None:
    import studio.services.track_creation_service as creation_module

    captured = {}

    def fake_prepare_lyric_prompt(**kwargs):
        captured["prepared"] = kwargs
        return "The narrator waits at a station and chooses to leave."

    def fake_suggest_lyrics(**kwargs):
        captured["generation"] = kwargs
        return {"lyrics_text": "[Verse 1]\nRain on the station glass", "voice_suggestion": "warm vocal"}

    monkeypatch.setattr(creation_module, "prepare_lyric_prompt", fake_prepare_lyric_prompt)
    monkeypatch.setattr(creation_module, "suggest_lyrics", fake_suggest_lyrics)
    service = TrackCreationService(llm_fn=lambda _system, _payload: "{}")
    sections = [
        ArrangementSection(
            id="verse_1",
            name="Verse 1",
            bars=8,
            energy=0.5,
            lyrics_cue="A late-night train platform",
        )
    ]

    service.build_structured_script(
        title="Last Train Home",
        concept="someone deciding whether to leave",
        style="indie_electronic",
        style_label="Indie Electronic",
        language="en",
        language_label="English",
        bpm=112,
        voice_type="female",
        sections=sections,
    )

    assert captured["prepared"]["concept"] == "someone deciding whether to leave"
    assert "[Verse 1] 8 bars" in captured["prepared"]["section_plan"]
    assert "A late-night train platform" in captured["prepared"]["section_plan"]
    assert "The narrator waits at a station" in captured["generation"]["instruction"]


def test_prepare_lyric_prompt_builds_brief_from_track_concept() -> None:
    prompts = {}

    def fake_llm(system_prompt: str, user_payload: str) -> str:
        prompts["system"] = system_prompt
        prompts["payload"] = json.loads(user_payload)
        return json.dumps({"creative_brief": "A guarded narrator slowly chooses to leave."})

    brief = prepare_lyric_prompt(
        title="Last Train Home",
        concept="someone deciding whether to leave",
        style="indie_electronic",
        style_label="Indie Electronic",
        bpm=112,
        lang="en",
        language_label="English",
        voice_type="female",
        section_plan="[Verse 1] 8 bars, cue: A late-night train platform",
        llm_fn=fake_llm,
    )

    assert brief == "A guarded narrator slowly chooses to leave."
    assert prompts["payload"]["concept"] == "someone deciding whether to leave"
    assert "Do not write lyrics" in prompts["system"]


def test_suggest_lyrics_prompt_requests_natural_original_writing() -> None:
    prompts = {}

    def fake_llm(system_prompt: str, user_payload: str) -> str:
        prompts["system"] = system_prompt
        prompts["payload"] = json.loads(user_payload)
        return json.dumps(
            {
                "lyrics_text": "[Verse 1]\nStreetlights blur in the rain",
                "voice_suggestion": "intimate, clear vocal",
                "hook_options": ["Take the last train home"],
            }
        )

    result = suggest_lyrics(mood="leaving home", llm_fn=fake_llm)

    assert result["lyrics_text"].startswith("[Verse 1]")
    assert "concrete details" in prompts["system"]
    assert "vary line length" in prompts["system"]


def test_lyrics_use_the_selected_runtime_model(monkeypatch, tmp_path) -> None:
    import studio.orchestrator.llm_client as llm_client

    monkeypatch.setattr(llm_client, "load_dotenv_if_present", lambda: None)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(
        llm_client,
        "probe_ollama_models",
        lambda _url: (True, ["deepseek-r1:14b", "selected-ollama-model"]),
    )
    built_models = []
    llm_calls = []

    def selected_model(system_prompt: str, payload: str) -> str:
        llm_calls.append((system_prompt, payload))
        if "creative director" in system_prompt.lower():
            return json.dumps({"creative_brief": "A vivid, concept-led lyric brief."})
        return json.dumps(
            {
                "lyrics_text": "[Verse 1]\nRain on the station glass\n\n[Chorus]\nI choose the road ahead",
                "voice_suggestion": "warm clear vocal",
                "hook_options": ["I choose the road ahead"],
            }
        )

    def build_ollama(model: str, base_url: str):
        built_models.append(model)
        return selected_model

    monkeypatch.setattr(llm_client, "build_ollama_callable", build_ollama)
    router = llm_client.RuntimeLLMRouter(auto_detect=False, settings_path=tmp_path / "llm.json")
    router.select("ollama", "selected-ollama-model", persist=False)

    lyrics, voice = TrackCreationService().build_structured_script(
        title="Last Train Home",
        concept="A late-night journey toward a new beginning.",
        style="indie_electronic",
        style_label="Indie Electronic",
        language="en",
        language_label="English",
        bpm=112,
        voice_type="female",
        sections=[ArrangementSection(id="verse", name="Verse 1", bars=8, energy=0.5)],
        llm_fn=router,
    )

    assert lyrics.startswith("[Verse 1]")
    assert voice == "warm clear vocal"
    assert built_models == ["selected-ollama-model"]
    assert len(llm_calls) == 2
