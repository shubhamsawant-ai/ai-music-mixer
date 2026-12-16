from pathlib import Path
import numpy as np
from scipy.io import wavfile

from studio.models.agent_state import TrackSpec
from studio.orchestrator.evaluators import (
    evaluate_post_render,
    evaluate_pre_render,
    validate_track_spec,
)


def _valid_spec(**overrides) -> TrackSpec:
    data = dict(
        mode="create",
        slug="om_mangalam_test",
        title="Om Mangalam Test",
        style="shamanic_psy_mantra",
        bpm=148,
        key="Eb minor",
        voice="fast staccato male chant on short syllables",
        prompt="fast relentless shamanic psytrance phonk hybrid, 148 BPM, Eb minor, punchy kick and rolling sub bass",
        lyrics_text="[Intro]\n[Instrumental]\n\n[Verse 1]\nOm Mangalam Ta-ka-di-mi\nOm Mangalam Dhi-mi-ta-ka\n\n[Drop 1]\n[Instrumental]\n",
        video_mode="psy_vortex",
    )
    data.update(overrides)
    return TrackSpec(**data)


def test_validate_track_spec_passes_clean_input():
    spec = _valid_spec()
    ok, issues = validate_track_spec(spec)
    assert ok is True
    assert issues == []


def test_validate_track_spec_catches_negative_phrase_and_voice_duplication():
    voice = "fast staccato male chant on short syllables"
    spec = _valid_spec(
        voice=voice,
        prompt=f"fast psytrance, 148 BPM, no slow ambient pads, {voice}",
    )
    ok, issues = validate_track_spec(spec)
    assert ok is False
    assert any("negative phrase" in i for i in issues)
    assert any("duplicate --voice" in i for i in issues)


def test_validate_track_spec_catches_slow_dense_lines_at_high_bpm():
    spec = _valid_spec(
        bpm=148,
        lyrics_text="[Verse 1]\nOm mangalam bhagwan vishnu mangalam garudadhwaja pundarikaksha hari\n",
    )
    ok, issues = validate_track_spec(spec)
    assert ok is False
    assert any("syllables" in i for i in issues)


def test_post_render_metrics_and_verdict(tmp_path: Path):
    sr = 22050
    t = np.linspace(0, 6.0, int(sr * 6.0), endpoint=False)
    # 148 BPM pulse (~2.467 Hz) + 65 Hz sub bass + rhythmic clicks
    beat_env = 0.5 + 0.5 * np.sin(2 * np.pi * (148.0 / 60.0) * t)
    sig = 0.45 * np.sin(2 * np.pi * 65.0 * t) * beat_env + 0.15 * np.sin(2 * np.pi * 880.0 * t) * (beat_env ** 4)
    wav_path = tmp_path / "test_master.wav"
    wavfile.write(str(wav_path), sr, (sig * 32767).astype(np.int16))

    spec = _valid_spec()
    pre = evaluate_pre_render(spec)
    assert pre.passed is True

    metrics, post = evaluate_post_render(wav_path, spec)
    assert metrics.duration_sec >= 5.9
    assert metrics.sub_bass_ratio > 0.2
    assert post.passed is True
