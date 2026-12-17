from __future__ import annotations

import logging
from typing import Any, Dict, List, Tuple

import librosa
import numpy as np

from studio.helpers.timing_sync_helpers import (
    apply_rubberband_timemap,
    build_safe_timemap,
    find_rubberband_cmd,
    low_band_mono,
)
from studio.pipeline.audio_io import sanitize_audio

logger = logging.getLogger("timing-sync")


def analyze_windowed_alignment(
    orig_instrumental: np.ndarray,
    source_clip: np.ndarray,
    ai_drums: np.ndarray,
    ai_chords: np.ndarray,
    sr: int,
    window_sec: float = 4.0,
    hop_sec: float = 2.0,
    max_lag_ms: float = 55.0,
) -> List[Dict[str, Any]]:
    n_samples = min(
        orig_instrumental.shape[1],
        source_clip.shape[1],
        ai_drums.shape[1],
        ai_chords.shape[1],
    )
    dur_sec = n_samples / float(sr)
    if dur_sec < window_sec:
        return []

    hop = 256
    orig_low = low_band_mono(orig_instrumental[:, :n_samples], sr, cutoff_hz=160.0)
    drums_low = low_band_mono(ai_drums[:, :n_samples], sr, cutoff_hz=160.0)
    src_mono = np.mean(sanitize_audio(source_clip[:, :n_samples]), axis=0)
    chords_mono = np.mean(sanitize_audio(ai_chords[:, :n_samples]), axis=0)

    onset_orig = librosa.onset.onset_strength(y=orig_low, sr=sr, hop_length=hop)
    onset_ai = librosa.onset.onset_strength(y=drums_low, sr=sr, hop_length=hop)
    n_frames = min(len(onset_orig), len(onset_ai))

    chroma_hop = 2048
    chroma_src = librosa.feature.chroma_cqt(y=src_mono, sr=sr, hop_length=chroma_hop)
    chroma_chords = librosa.feature.chroma_cqt(y=chords_mono, sr=sr, hop_length=chroma_hop)
    n_cframes = min(chroma_src.shape[1], chroma_chords.shape[1])

    max_k = int(round((max_lag_ms / 1000.0) * sr / hop))
    half_win_frames = int(round((window_sec * 0.5) * sr / hop))

    windows: List[Dict[str, Any]] = []
    t_center = window_sec * 0.5

    while t_center <= dur_sec - (window_sec * 0.5) + 0.01:
        c_idx = int(round(t_center * sr / hop))
        f0 = max(max_k, c_idx - half_win_frames)
        f1 = min(n_frames - max_k, c_idx + half_win_frames)

        lag_ms = 0.0
        best_corr = 0.0
        zero_corr = 0.0
        if f1 - f0 > 20:
            ref_seg = onset_orig[f0:f1]
            ref_seg = ref_seg - float(np.mean(ref_seg))
            ref_norm = float(np.linalg.norm(ref_seg)) + 1e-9

            best_k = 0
            best_r = -1.0
            for k in range(-max_k, max_k + 1):
                cand = onset_ai[f0 + k : f1 + k]
                cand = cand - float(np.mean(cand))
                r = float(np.dot(ref_seg, cand) / (ref_norm * (float(np.linalg.norm(cand)) + 1e-9)))
                if k == 0:
                    zero_corr = r
                if r > best_r:
                    best_r = r
                    best_k = k

            best_corr = best_r
            if best_r >= 0.28 and (best_r - zero_corr >= 0.04):
                lag_ms = (best_k * hop / float(sr)) * 1000.0

        cf0 = int(np.clip((t_center - window_sec * 0.5) * sr / chroma_hop, 0, max(0, n_cframes - 1)))
        cf1 = int(np.clip((t_center + window_sec * 0.5) * sr / chroma_hop, cf0 + 1, n_cframes))
        c_a = np.mean(chroma_src[:, cf0:cf1], axis=1)
        c_b = np.mean(chroma_chords[:, cf0:cf1], axis=1)
        harm_sim = float(np.dot(c_a, c_b) / (float(np.linalg.norm(c_a) * np.linalg.norm(c_b)) + 1e-9))

        flags: List[str] = []
        if abs(lag_ms) >= 22.0:
            flags.append(f"MICRO_DRIFT({lag_ms:+.0f}ms)")
        if harm_sim < 0.72:
            flags.append(f"CHORD_CLASH({harm_sim:.2f})")

        windows.append(
            {
                "start": round(max(0.0, t_center - window_sec * 0.5), 2),
                "end": round(min(dur_sec, t_center + window_sec * 0.5), 2),
                "center": round(t_center, 2),
                "lag_ms": round(lag_ms, 1),
                "onset_corr": round(best_corr, 3),
                "harmonic_sim": round(harm_sim, 3),
                "flags": flags,
            }
        )
        t_center += hop_sec

    return windows


def sync_band_to_live_groove(
    orig_instrumental: np.ndarray,
    source_clip: np.ndarray,
    drums: np.ndarray,
    bass: np.ndarray,
    chords: np.ndarray,
    sr: int,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, Any]]:
    windows = analyze_windowed_alignment(
        orig_instrumental=orig_instrumental,
        source_clip=source_clip,
        ai_drums=drums,
        ai_chords=chords,
        sr=sr,
    )
    max_drift = max((abs(w["lag_ms"]) for w in windows), default=0.0)
    flagged = [w for w in windows if w["flags"]]

    timemap = build_safe_timemap(windows, total_samples=drums.shape[1], sr=sr)
    rb_bin, rb_flags = find_rubberband_cmd()

    warped_applied = False
    if timemap and rb_bin:
        logger.info(
            "Applying gentle Rubberband R3 micro-lock (%d anchors, peak drift=%.1f ms, <=3%% stretch)...",
            len(timemap),
            max_drift,
        )
        drums = apply_rubberband_timemap(drums, sr, timemap, rb_bin, rb_flags)
        bass = apply_rubberband_timemap(bass, sr, timemap, rb_bin, rb_flags)
        chords = apply_rubberband_timemap(chords, sr, timemap, rb_bin, rb_flags)
        warped_applied = True
    else:
        logger.info(
            "Low-end timing already within safe pocket (peak micro-drift=%.1f ms); no warping needed.",
            max_drift,
        )

    diagnostics = {
        "rubberband_used": rb_bin if warped_applied else None,
        "warped_applied": warped_applied,
        "peak_drift_ms_before": round(max_drift, 1),
        "flagged_windows_before": flagged,
        "all_windows": windows,
    }
    return drums, bass, chords, diagnostics


def build_harmonic_clash_duck_curve(
    windows: List[Dict[str, Any]],
    total_samples: int,
    sr: int,
    threshold: float = 0.72,
    max_duck_db: float = 4.5,
) -> np.ndarray:
    duck_db = np.zeros(total_samples, dtype=np.float32)
    for w in windows:
        sim = float(w.get("harmonic_sim", 1.0))
        if sim < threshold:
            severity = float(np.clip((threshold - sim) / 0.25, 0.0, 1.0))
            s = int(np.clip(w["start"] * sr, 0, total_samples))
            e = int(np.clip(w["end"] * sr, 0, total_samples))
            if e > s:
                duck_db[s:e] = np.maximum(duck_db[s:e], max_duck_db * severity)

    if float(np.max(duck_db)) < 0.1:
        return np.ones(total_samples, dtype=np.float32)

    win = max(1, int(0.60 * sr))
    smooth_db = np.convolve(duck_db, np.ones(win, dtype=np.float32) / float(win), mode="same").astype(
        np.float32
    )
    return (10.0 ** (-smooth_db / 20.0)).astype(np.float32)
