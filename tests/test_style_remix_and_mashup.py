from __future__ import annotations

from pathlib import Path

from conftest import create_test_wav
from studio.models.session import SessionCreateRequest
from studio.services.multi_track_mashup_service import (
    MashupPlanRequest,
    MultiTrackMashupService,
    VocalSourceSlot,
    calculate_mashup_duration_sec,
    compose_ai_mashup_lyrics,
    compute_pitch_shift_semitones,
    extract_song_lyric_lines,
)
from studio.services.session_gate_service import StudioGateService
from studio.services.style_remix_service import StyleRemixService, probe_audio_duration_sec


def test_style_remix_service_and_session(
    gate_service: StudioGateService,
    tmp_path: Path,
) -> None:
    src = create_test_wav(tmp_path / "raw_vocal.wav", duration_sec=4.5, freq_hz=261.63)
    assert abs(probe_audio_duration_sec(src) - 4.5) < 0.1

    remix_svc = StyleRemixService(vocal_root=tmp_path)
    resolved = remix_svc.resolve_source_track(str(src))
    assert resolved.is_file()

    manifest = gate_service.create_session(
        SessionCreateRequest(
            concept="Remix vocal into Sufi Deep House",
            local_audio_paths=[str(src)],
            workflow_intent="remix",
            style="sufi_deep_house",
            target_duration_sec=210,
            allow_network=False,
        )
    )
    assert manifest.spec.workflow_intent == "remix"
    assert len(manifest.intake.local_audio_paths) == 1


def test_mashup_planning_duration_and_lyrics(tmp_path: Path) -> None:
    assert calculate_mashup_duration_sec([240.0, 180.0, 300.0]) == 246.0
    semi, compat = compute_pitch_shift_semitones("A minor", "A minor")
    assert semi == 0 and compat == "excellent"

    a = create_test_wav(tmp_path / "song_a.wav", duration_sec=5.0, freq_hz=220.0)
    b = create_test_wav(tmp_path / "song_b.wav", duration_sec=7.0, freq_hz=330.0)
    (tmp_path / "song_a.txt").write_text("First song line\nSecond song line\n", encoding="utf-8")
    assert extract_song_lyric_lines(a, vocal_root=tmp_path) == ["First song line", "Second song line"]

    svc = MultiTrackMashupService(
        vocal_root=tmp_path,
        output_dir=tmp_path / "out",
        cover_dir=tmp_path / "cov",
    )
    slots = [
        VocalSourceSlot(source_path=str(a), label="Song A", role="lead_vocal", pulled_lines=["Line A"]),
        VocalSourceSlot(source_path=str(b), label="Song B", role="hook_vocal", pulled_lines=["Line B"]),
    ]
    plan = svc.plan_mashup(
        MashupPlanRequest(title="Blend", style="bollywood_club_mashup", language="hinglish", sources=slots)
    )
    assert plan["duration_applicable"] is False
    assert plan["calculated_duration_sec"] == 9.0
    composed = compose_ai_mashup_lyrics(
        title="Blend",
        sources=slots,
        style_label="Bollywood Club Mashup",
        language_label="Hinglish",
    )
    assert "Line A" in composed and "Line B" in composed
