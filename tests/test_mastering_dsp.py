from __future__ import annotations

import json
import tempfile
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

from studio.controllers.video_controller import _is_already_cleaned
from studio.services.mastering_service import clean_ace_step_audio


def _make_pink(n: int, sr: int, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    white = rng.standard_normal(n)
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    spec = np.fft.rfft(white) * np.where(freqs > 20.0, 1.0 / np.sqrt(np.maximum(freqs, 20.0)), 0.0)
    y = np.fft.irfft(spec, n=n)
    return (y / (np.std(y) + 1e-9)) * 0.2


def test_clean_ace_step_audio_removes_dc_hiss_and_centers_sub_bass() -> None:
    sr = 44100
    t = np.arange(sr * 2, dtype=np.float64) / sr

    sub_l = 0.25 * np.sin(2 * np.pi * 60.0 * t)
    sub_r = 0.25 * np.sin(2 * np.pi * 60.0 * t + 0.8)  # Phase offset on sub
    mid_sig = 0.25 * np.sin(2 * np.pi * 440.0 * t)
    hiss = 0.20 * np.sin(2 * np.pi * 17000.0 * t)

    raw = np.stack([0.15 + sub_l + mid_sig + hiss, 0.15 + sub_r + mid_sig + hiss], axis=0).astype(np.float32)
    cleaned, rep = clean_ace_step_audio(raw, sr, de_hiss_cutoff=13500.0, adaptive=True, return_report=True)

    assert cleaned.shape == raw.shape
    assert cleaned.dtype == np.float32
    assert np.all(np.isfinite(cleaned))
    assert rep.applied_lpf_hz == 13500.0

    # 1. DC offset removed
    steady = cleaned[:, sr // 4 : (3 * sr) // 4]
    assert abs(float(np.mean(steady))) < 1e-3
    assert abs(float(np.mean(cleaned))) < 5e-3

    # 2. High-frequency hiss at 17 kHz strongly attenuated vs 440 Hz tone
    mid_slice = cleaned[0, sr // 4 : (3 * sr) // 4]
    freqs = np.fft.rfftfreq(len(mid_slice), d=1.0 / sr)
    mag = np.abs(np.fft.rfft(mid_slice * np.hanning(len(mid_slice))))
    p_440 = float(mag[np.argmin(np.abs(freqs - 440.0))])
    p_17k = float(mag[np.argmin(np.abs(freqs - 17000.0))])
    assert p_17k < p_440 * 0.25

    # 3. Sub-bass difference between L and R at 60 Hz near zero (mono-centered)
    diff_slice = cleaned[0, sr // 4 : (3 * sr) // 4] - cleaned[1, sr // 4 : (3 * sr) // 4]
    diff_mag = np.abs(np.fft.rfft(diff_slice * np.hanning(len(diff_slice))))
    sub_diff_60 = float(diff_mag[np.argmin(np.abs(freqs - 60.0))])
    sum_slice = cleaned[0, sr // 4 : (3 * sr) // 4] + cleaned[1, sr // 4 : (3 * sr) // 4]
    sum_mag = np.abs(np.fft.rfft(sum_slice * np.hanning(len(sum_slice))))
    sub_sum_60 = float(sum_mag[np.argmin(np.abs(freqs - 60.0))])
    assert sub_diff_60 < sub_sum_60 * 0.05


def test_adaptive_cleanup_is_transparent_on_clean_warm_audio() -> None:
    sr = 44100
    pink = _make_pink(sr * 3, sr, seed=1)
    warm = sosfilt(butter(2, 9500.0, btype="lowpass", fs=sr, output="sos"), pink)
    stereo = np.stack([warm, warm], axis=0).astype(np.float32)

    _, rep = clean_ace_step_audio(stereo, sr, de_hiss_cutoff=13500.0, adaptive=True, return_report=True)
    assert rep.applied_notch_db == 0.0
    assert rep.applied_lpf_hz is None
    assert rep.applied_stereo_width > 1.05  # Narrow mono-like input gets gentle width


def test_adaptive_cleanup_notches_harsh_3khz_without_dulling_highs() -> None:
    sr = 44100
    pink = _make_pink(sr * 3, sr, seed=2)
    warm = sosfilt(butter(2, 9500.0, btype="lowpass", fs=sr, output="sos"), pink)
    sting = sosfilt(butter(2, [2400.0, 3900.0], btype="bandpass", fs=sr, output="sos"), pink)
    harsh = warm + 1.5 * sting
    stereo = np.stack([harsh, harsh], axis=0).astype(np.float32)

    _, rep = clean_ace_step_audio(stereo, sr, de_hiss_cutoff=13500.0, adaptive=True, return_report=True)
    assert rep.applied_notch_db <= -1.5
    assert rep.applied_lpf_hz is None


def test_adaptive_stereo_width_guard_skips_already_wide_audio() -> None:
    sr = 44100
    left = _make_pink(sr * 3, sr, seed=10)
    right = _make_pink(sr * 3, sr, seed=20)  # Uncorrelated -> wide stereo (corr ~ 0)
    wide_stereo = np.stack([left, right], axis=0).astype(np.float32)

    _, rep = clean_ace_step_audio(wide_stereo, sr, adaptive=True, return_report=True)
    assert rep.stereo_corr < 0.3
    assert rep.applied_stereo_width == 1.0


def test_video_double_processing_guard() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        track_dir = Path(tmp) / "cyber_ronin"
        track_dir.mkdir()
        raw_wav = track_dir / "cyber_ronin_raw.wav"
        raw_wav.write_bytes(b"RIFF")

        # No manifest -> safe to clean
        assert _is_already_cleaned(raw_wav, track_dir) is False

        # Filename already ends with _cleaned -> skip
        cleaned_wav = track_dir / "cyber_ronin_cleaned.wav"
        cleaned_wav.write_bytes(b"RIFF")
        assert _is_already_cleaned(cleaned_wav, track_dir) is True

        # Manifest marks clean_ai_artifacts=True -> skip
        (track_dir / "track.json").write_text(json.dumps({"clean_ai_artifacts": True}), encoding="utf-8")
        assert _is_already_cleaned(raw_wav, track_dir) is True
