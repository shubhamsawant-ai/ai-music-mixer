from __future__ import annotations

from studio.models.session import SessionCreateRequest
from studio.services.session import judging
from studio.services.session_gate_service import StudioGateService


def test_lyrics_refinement_prepares_concept_brief_then_generates_lyrics(
    gate_service: StudioGateService,
    monkeypatch,
) -> None:
    concept = "A night-shift nurse finds hope in a stranger's small kindness"
    manifest = gate_service.create_session(
        SessionCreateRequest(concept=concept, allow_network=False, language="en")
    )
    gate_service.llm_fn = lambda _system, _payload: "{}"

    calls = {}

    def fake_prepare_lyric_prompt(**kwargs):
        calls["prepare"] = kwargs
        return "A tired narrator moves from isolation toward unexpected warmth."

    def fake_suggest_lyrics(**kwargs):
        calls["generate"] = kwargs
        return {
            "lyrics_text": (
                "[Verse 1]\nThe hallway clock keeps losing time\n"
                "A paper cup warms both my hands\n"
                "You leave a note beside the light\n"
                "And night feels softer than it did"
            ),
            "voice_suggestion": "gentle, intimate vocal",
        }

    monkeypatch.setattr(judging, "prepare_lyric_prompt", fake_prepare_lyric_prompt)
    monkeypatch.setattr(judging, "suggest_lyrics", fake_suggest_lyrics)

    analysis = gate_service.analyze_session(manifest)
    judge_report = gate_service.judge_session(manifest, analysis)
    proposal = gate_service.propose_ai_update(manifest, analysis, judge_report)

    assert proposal is not None
    assert calls["prepare"]["concept"] == concept
    assert calls["prepare"]["section_plan"]
    assert concept in calls["generate"]["instruction"]
    assert "unexpected warmth" in calls["generate"]["instruction"]
    assert proposal.changes["lyrics_text"]["after"].startswith("[Verse 1]")
