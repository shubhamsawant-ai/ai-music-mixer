from __future__ import annotations

from studio.models.agent_state import AudioMetrics, JudgeVerdict, TrackSpec, TrendBrief
from studio.models.session import (
    ArrangementSection,
    DawBus,
    FxNode,
    IntakeReference,
    SessionCreateRequest,
    SessionManifest,
    SessionSpec,
    default_daw_buses,
)


def test_session_and_agent_state_models() -> None:
    buses = default_daw_buses()
    assert len(buses) >= 3
    assert any(b.id == "bus_lead_vocal" for b in buses)

    spec = SessionSpec(title="Test Session", slug="test_session")
    manifest = SessionManifest(
        session_id="sess_test_01",
        base_slug="test_session",
        intake=IntakeReference(clean_concept="high energy groove"),
        spec=spec,
        sections=[ArrangementSection(id="intro", name="Intro", bars=4, energy=0.3)],
        layers=[],
        buses=buses,
        master_fx=[FxNode(id="fx_1", plugin_id="highpass_filter", label="HPF", verified=True)],
    )
    assert manifest.base_slug == "test_session"

    req = SessionCreateRequest(concept="fast synth track", creation_mode="ai_script")
    assert req.creation_mode == "ai_script"

    ts = TrackSpec(slug="demo", title="Demo", style="garrix_trance", bpm=130, key="F# minor")
    assert ts.bpm == 130
    tb = TrendBrief(query="trance")
    assert tb.query == "trance"
    am = AudioMetrics(
        duration_sec=10.0,
        detected_bpm=130.0,
        bpm_delta=0.0,
        onset_density_per_sec=3.0,
        sub_bass_ratio=0.2,
        vocal_mid_ratio=0.2,
        high_air_ratio=0.15,
        rms_db=-12.0,
        crest_factor_db=9.0,
        max_silence_gap_sec=0.2,
        drop_to_verse_sub_contrast=0.1,
    )
    jv = JudgeVerdict(stage="post_render", passed=True, score=8.8, metrics=am.model_dump())
    assert jv.passed is True
