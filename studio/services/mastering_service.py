from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Dict, Literal, Optional, Tuple, overload

import numpy as np
from scipy.signal import butter, iirpeak, lfilter, sosfilt, sosfiltfilt

from studio.config.settings import DEFAULT_COMMENT, DEFAULT_DEHISS_CUTOFF_HZ, DEFAULT_SAMPLE_RATE
from studio.helpers.mastering_helpers import (
    analyze_spectral_metrics,
    ensure_stereo,
    measure_stereo_correlation,
)
from studio.models.mastering_models import AudioCleanupReport
from studio.models.track import TrackMetadata
from studio.services.audio_tagging_service import embed_track_metadata

logger = logging.getLogger("studio.services.mastering")


@overload
def clean_ace_step_audio(
    audio: np.ndarray,
    sr: int,
    de_hiss_cutoff: float = DEFAULT_DEHISS_CUTOFF_HZ,
    notch_freq: float = 3100.0,
    notch_gain_db: float = -2.5,
    mono_bass_hz: float = 120.0,
    stereo_width: float = 1.12,
    adaptive: bool = True,
    apply_edge_fades: bool = True,
    return_report: Literal[False] = False,
) -> np.ndarray: ...


@overload
def clean_ace_step_audio(
    audio: np.ndarray,
    sr: int,
    de_hiss_cutoff: float = DEFAULT_DEHISS_CUTOFF_HZ,
    notch_freq: float = 3100.0,
    notch_gain_db: float = -2.5,
    mono_bass_hz: float = 120.0,
    stereo_width: float = 1.12,
    adaptive: bool = True,
    apply_edge_fades: bool = True,
    return_report: Literal[True] = True,
) -> Tuple[np.ndarray, AudioCleanupReport]: ...


def clean_ace_step_audio(
    audio: np.ndarray,
    sr: int,
    de_hiss_cutoff: float = DEFAULT_DEHISS_CUTOFF_HZ,
    notch_freq: float = 3100.0,
    notch_gain_db: float = -2.5,
    mono_bass_hz: float = 120.0,
    stereo_width: float = 1.12,
    adaptive: bool = True,
    apply_edge_fades: bool = True,
    return_report: bool = False,
) -> np.ndarray | Tuple[np.ndarray, AudioCleanupReport]:
    """
    Hybrid Adaptive (Metric-Gated) ACE-Step cleanup on stereo (2, N) float32 audio.

    Tier 1 — Always-On Hygiene (safe & transparent on every track):
      1. DC offset removal + 30 Hz sub-rumble high-pass.
      2. Zero-phase <120 Hz mono-bass crossover (locks 808/kick punch in mono).
      3. 20 ms boundary micro-fades to eliminate start/end edit clicks.

    Tier 2 — Metric-Gated Repair (skipped completely when audio is already clean):
      4. 3.1 kHz nasal harshness notch: fires proportionally when 2.0-4.2 kHz energy > +1.25 dB
         vs. body, scaling smoothly down to `notch_gain_db` (at >= +4.0 dB).
      5. 3rd-order Butterworth (-18 dB/oct) de-hiss low-pass: bypassed when 13.5-19.5 kHz
         hiss <= -14 dB vs. upper-mids; tapers from 17.5 kHz down to `de_hiss_cutoff`
         as hiss rises to -5.5 dB.
      6. Phase-safe >120 Hz stereo widening: only applies up to `stereo_width` when L/R
         correlation is narrow (> 0.55); leaves already-wide tracks at 1.00x.
    """
    t0 = time.perf_counter()
    arr = ensure_stereo(audio).astype(np.float64, copy=True)
    n_samples = arr.shape[1]
    if n_samples == 0:
        empty_rep = AudioCleanupReport(
            mode="adaptive" if adaptive else "static",
            harshness_db=-90.0,
            hiss_db=-90.0,
            stereo_corr=1.0,
            applied_notch_db=0.0,
            applied_lpf_hz=None,
            applied_stereo_width=1.0,
            elapsed_ms=0.0,
        )
        empty_arr = arr.astype(np.float32)
        return (empty_arr, empty_rep) if return_report else empty_arr

    # Tier 1a: Remove DC offset
    arr -= np.mean(arr, axis=1, keepdims=True)
    nyquist = sr * 0.5
    ceil_lpf_hz = min(17500.0, nyquist - 500.0)
    floor_lpf_hz = min(float(de_hiss_cutoff), ceil_lpf_hz)

    # Measure spectral metrics once (~30-45 ms on a 3-minute track)
    harsh_db, hiss_db = analyze_spectral_metrics(arr, sr)

    if adaptive:
        # Metric-gated 3.1 kHz notch (deadband below +1.25 dB preserves warm pink-noise balance)
        if harsh_db <= 1.25:
            applied_notch_db = 0.0
        else:
            frac_h = min(1.0, (harsh_db - 1.25) / 2.75)
            applied_notch_db = round(float(notch_gain_db) * frac_h, 2)
            if applied_notch_db > -0.15:
                applied_notch_db = 0.0

        # Metric-gated 3rd-order Butterworth de-hiss LPF
        if hiss_db <= -14.0 or floor_lpf_hz <= 6000.0:
            applied_lpf_hz: Optional[float] = None
        elif hiss_db >= -5.5:
            applied_lpf_hz = round(floor_lpf_hz, 1)
        else:
            frac_s = (hiss_db - (-14.0)) / (-5.5 - (-14.0))
            applied_lpf_hz = round(ceil_lpf_hz - frac_s * (ceil_lpf_hz - floor_lpf_hz), 1)
    else:
        applied_notch_db = float(notch_gain_db)
        applied_lpf_hz = round(floor_lpf_hz, 1) if floor_lpf_hz > 6000.0 else None

    # Tier 1b: Double-precision 30 Hz HPF (avoids float32 IIR DC limit-cycle drift)
    sos_hp = butter(4, 30.0, btype="highpass", fs=sr, output="sos")
    arr = sosfilt(sos_hp, arr, axis=1)

    # Tier 2a: Conditional 3.1 kHz nasal harshness notch
    if applied_notch_db <= -0.15 and notch_freq < nyquist - 500.0:
        try:
            from pedalboard import PeakFilter, Pedalboard

            notch_board = Pedalboard(
                [PeakFilter(cutoff_frequency_hz=notch_freq, gain_db=applied_notch_db, q=3.5)]
            )
            arr = np.asarray(notch_board(arr.astype(np.float32), sr), dtype=np.float64)
        except ImportError:
            b_pk, a_pk = iirpeak(notch_freq, Q=3.5, fs=sr)
            cut_ratio = 1.0 - float(10.0 ** (applied_notch_db / 20.0))
            for ch in range(arr.shape[0]):
                arr[ch] -= cut_ratio * lfilter(b_pk, a_pk, arr[ch])

    # Tier 2b: Conditional 3rd-order Butterworth low-pass (-18 dB/oct de-hiss)
    if applied_lpf_hz is not None and 6000.0 < applied_lpf_hz < nyquist - 250.0:
        sos_lp = butter(3, applied_lpf_hz, btype="lowpass", fs=sr, output="sos")
        arr = sosfilt(sos_lp, arr, axis=1)

    # Tier 1c + Tier 2c: Always-on zero-phase <120 Hz mono-bass + phase-safe M/S width
    stereo_corr = 1.0
    applied_width = 1.0
    if arr.shape[0] == 2 and mono_bass_hz < nyquist * 0.5 and n_samples > 32:
        sos_sub = butter(4, mono_bass_hz, btype="lowpass", fs=sr, output="sos")
        low_band = sosfiltfilt(sos_sub, arr, axis=1)
        high_band = arr - low_band
        mono_sub = np.mean(low_band, axis=0)

        stereo_corr = measure_stereo_correlation(high_band, sr)
        if adaptive:
            if stereo_corr <= 0.55 or stereo_width <= 1.0:
                applied_width = 1.0
            elif stereo_corr >= 0.85:
                applied_width = round(float(stereo_width), 3)
            else:
                frac_w = (stereo_corr - 0.55) / (0.85 - 0.55)
                applied_width = round(1.0 + frac_w * (float(stereo_width) - 1.0), 3)
        else:
            applied_width = round(float(stereo_width), 3)

        if applied_width > 1.005:
            mid = 0.5 * (high_band[0] + high_band[1])
            side = 0.5 * (high_band[0] - high_band[1]) * applied_width
            arr[0] = mono_sub + (mid + side)
            arr[1] = mono_sub + (mid - side)
        else:
            arr[0] = mono_sub + high_band[0]
            arr[1] = mono_sub + high_band[1]

    # Re-center residual sub-Hz mean before boundary fades
    arr -= np.mean(arr, axis=1, keepdims=True)

    # Tier 1d: 20 ms micro-fades to eliminate boundary clicks
    if apply_edge_fades:
        fade_samples = int(0.02 * sr)
        if n_samples > fade_samples * 2 and fade_samples > 1:
            arr[:, :fade_samples] *= np.linspace(0.0, 1.0, fade_samples)[None, :]
            arr[:, -fade_samples:] *= np.linspace(1.0, 0.0, fade_samples)[None, :]

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    report = AudioCleanupReport(
        mode="adaptive" if adaptive else "static",
        harshness_db=round(harsh_db, 2),
        hiss_db=round(hiss_db, 2),
        stereo_corr=round(stereo_corr, 3),
        applied_notch_db=applied_notch_db,
        applied_lpf_hz=applied_lpf_hz,
        applied_stereo_width=applied_width,
        elapsed_ms=elapsed_ms,
    )
    out_arr = np.ascontiguousarray(arr, dtype=np.float32)
    return (out_arr, report) if return_report else out_arr


def clean_wav_file(
    input_audio: Path,
    output_wav: Path,
    de_hiss_cutoff: float = DEFAULT_DEHISS_CUTOFF_HZ,
) -> Tuple[Path, AudioCleanupReport]:
    """File-level Hybrid Adaptive cleanup helper (used by standalone `main.py video --clean-audio`)."""
    from studio.pipeline.audio_io import load_audio, save_wav

    audio, sr = load_audio(input_audio, target_sr=DEFAULT_SAMPLE_RATE)
    cleaned, report = clean_ace_step_audio(
        audio, sr, de_hiss_cutoff=de_hiss_cutoff, adaptive=True, return_report=True
    )
    peak = float(np.max(np.abs(cleaned))) if cleaned.size else 0.0
    ceiling = 0.89125  # -1.0 dBFS
    if peak > ceiling:
        cleaned = cleaned * (ceiling / peak)
    saved = save_wav(cleaned, sr, output_wav, subtype="PCM_24")
    logger.info("Adaptive cleanup ('%s'): %s", saved.name, report.summary())
    return saved, report


def master_and_tag_track(
    wav_path: Path,
    out_dir: Path,
    name: str,
    target_lufs: float,
    bitrate: str,
    metadata: TrackMetadata,
    clean_ai_artifacts: bool = True,
    de_hiss_cutoff: float = DEFAULT_DEHISS_CUTOFF_HZ,
    wav_out: Optional[Path] = None,
    mp3_out: Optional[Path] = None,
) -> Dict[str, Any]:
    """Studio/club mastering pass with Hybrid Adaptive ACE-Step cleanup, true -1.0 dBFS ceiling, and ID3 tagging."""
    import pyloudnorm as pyln
    from pedalboard import (
        Compressor,
        Gain,
        HighpassFilter,
        HighShelfFilter,
        Limiter,
        LowShelfFilter,
        Pedalboard,
    )

    from studio.pipeline.audio_io import export_mp3, load_audio, save_wav

    audio, sr = load_audio(wav_path, target_sr=DEFAULT_SAMPLE_RATE)
    arr = ensure_stereo(audio)
    cleanup_report: Optional[AudioCleanupReport] = None

    if clean_ai_artifacts:
        arr, cleanup_report = clean_ace_step_audio(
            arr,
            sr,
            de_hiss_cutoff=de_hiss_cutoff,
            notch_gain_db=-2.5,
            stereo_width=1.12,
            adaptive=True,
            return_report=True,
        )
        logger.info("AI Cleanup [create]: %s", cleanup_report.summary())
        polish_plugins = [
            LowShelfFilter(cutoff_frequency_hz=70.0, gain_db=1.3),
            Compressor(threshold_db=-16.0, ratio=2.0, attack_ms=20.0, release_ms=110.0),
        ]
    else:
        polish_plugins = [
            HighpassFilter(cutoff_frequency_hz=28.0),
            LowShelfFilter(cutoff_frequency_hz=70.0, gain_db=1.4),
            HighShelfFilter(cutoff_frequency_hz=10500.0, gain_db=0.6),
            Compressor(threshold_db=-16.0, ratio=2.0, attack_ms=20.0, release_ms=110.0),
        ]

    arr = np.asarray(Pedalboard(polish_plugins)(arr, sr), dtype=np.float32)

    cur_lufs = float(pyln.Meter(sr).integrated_loudness(arr.T.astype(np.float64)))
    if np.isfinite(cur_lufs) and cur_lufs > -60.0:
        gain_db = float(np.clip(target_lufs - cur_lufs, -12.0, 9.0))
        arr = arr * float(10.0 ** (gain_db / 20.0))

    peak_lin = float(np.max(np.abs(arr))) if arr.size else 0.0
    ceiling_lin = 0.8912509  # -1.0 dBFS
    if peak_lin > ceiling_lin:
        ceiling = Pedalboard(
            [
                Gain(gain_db=0.9),
                Limiter(threshold_db=-0.1, release_ms=90.0),
                Gain(gain_db=-1.0),
            ]
        )
        arr = np.asarray(ceiling(arr, sr), dtype=np.float32)
        post_peak = float(np.max(np.abs(arr))) if arr.size else 0.0
        if post_peak > ceiling_lin:
            arr = arr * (ceiling_lin / post_peak)

    final_lufs = float(pyln.Meter(sr).integrated_loudness(arr.T.astype(np.float64)))
    final_peak = float(20.0 * np.log10(float(np.max(np.abs(arr))) + 1e-12))

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mp3_path = Path(mp3_out) if mp3_out else (out_dir / f"{name}.mp3")
    wav_path_out = Path(wav_out) if wav_out else (out_dir / f"{name}.wav")

    export_mp3(arr, sr, mp3_path, bitrate=bitrate)
    save_wav(arr, sr, wav_path_out, subtype="PCM_24")
    logger.info(
        "Mastered '%s' | %.2f LUFS | Peak: %.2f dBFS | AI Cleanup: %s",
        mp3_path.name,
        final_lufs,
        final_peak,
        "ADAPTIVE" if clean_ai_artifacts else "OFF",
    )

    metadata.comment = metadata.comment or DEFAULT_COMMENT
    for artifact in (mp3_path, wav_path_out):
        embed_track_metadata(artifact, metadata)

    return {
        "mp3": mp3_path,
        "wav": wav_path_out,
        "cleanup_report": cleanup_report.to_dict() if cleanup_report else None,
    }
