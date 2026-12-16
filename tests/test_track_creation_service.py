from __future__ import annotations

from studio.models.session import ArrangementSection, SessionCreateRequest
from studio.services.studio_gate_service import StudioGateService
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
