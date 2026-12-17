"""Helper functions used by studio.services.mastering_service."""

from __future__ import annotations

from typing import Tuple

import numpy as np
from scipy.signal import welch


def ensure_stereo(arr: np.ndarray) -> np.ndarray:
    out = np.asarray(arr, dtype=np.float32)
    out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
    if out.ndim == 1:
        return np.stack([out, out], axis=0)
    if out.ndim == 2 and out.shape[0] > 8 and out.shape[1] <= 8:
        out = out.T
    if out.shape[0] == 1:
        return np.repeat(out, 2, axis=0)
    return np.ascontiguousarray(out[:2, :], dtype=np.float32)


def sample_mono_for_metrics(arr: np.ndarray, sr: int, max_segments: int = 16) -> np.ndarray:
    """
    Builds a representative mono buffer (up to ~16s evenly spaced across the track)
    without allocating a full-length mono copy — keeps Welch analysis under ~40 ms
    even on 3-5 minute tracks.
    """
    n_samples = arr.shape[1]
    seg_len = min(n_samples, max(2048, sr))  # 1 second per segment
    if n_samples <= seg_len * max_segments:
        return 0.5 * (arr[0] + arr[1]) if arr.shape[0] >= 2 else arr[0]

    # Skip outer 4% edges to avoid intro/outro fades skewing spectral metrics
    margin = int(n_samples * 0.04)
    span_end = max(margin + seg_len, n_samples - margin)
    starts = np.linspace(margin, span_end - seg_len, max_segments, dtype=int)
    chunks = [
        0.5 * (arr[0, s : s + seg_len] + arr[1, s : s + seg_len])
        if arr.shape[0] >= 2
        else arr[0, s : s + seg_len]
        for s in starts
    ]
    return np.concatenate(chunks)


def analyze_spectral_metrics(arr: np.ndarray, sr: int) -> Tuple[float, float]:
    """
    Returns (harshness_db, hiss_db):
      - harshness_db: 2.0-4.2 kHz power relative to 150-12000 Hz musical body.
      - hiss_db:      13.5-19.5 kHz diffusion hiss band relative to 4-10 kHz upper-mids.
    """
    mono = sample_mono_for_metrics(arr, sr)
    if mono.size < 256 or float(np.sqrt(np.mean(mono**2))) < 1e-5:
        return -90.0, -90.0

    nperseg = min(2048, mono.size)
    freqs, psd = welch(mono, fs=sr, nperseg=nperseg, noverlap=nperseg // 2)
    nyq = sr * 0.5

    full_mask = (freqs >= 150.0) & (freqs <= min(12000.0, nyq - 500.0))
    harsh_mask = (freqs >= 2000.0) & (freqs <= min(4200.0, nyq - 500.0))
    upper_mid_mask = (freqs >= 4000.0) & (freqs <= min(10000.0, nyq - 500.0))
    hiss_mask = (freqs >= 13500.0) & (freqs <= min(19500.0, nyq - 500.0))

    p_full = float(np.mean(psd[full_mask])) if np.any(full_mask) else 0.0
    p_harsh = float(np.mean(psd[harsh_mask])) if np.any(harsh_mask) else 0.0
    p_upper_mid = float(np.mean(psd[upper_mid_mask])) if np.any(upper_mid_mask) else 0.0
    p_hiss = float(np.mean(psd[hiss_mask])) if np.any(hiss_mask) else 0.0

    # Guard against silence / sparse tones causing divide-by-zero false positives
    p_ref_high = max(p_upper_mid, p_full * 0.05) + 1e-18
    harshness_db = 10.0 * np.log10((p_harsh + 1e-18) / (p_full + 1e-18))
    hiss_db = 10.0 * np.log10((p_hiss + 1e-18) / p_ref_high)
    return float(harshness_db), float(hiss_db)


def measure_stereo_correlation(high_band: np.ndarray, sr: int, max_segments: int = 16) -> float:
    """Computes fast Pearson L/R correlation on >120 Hz stereo band in [-1.0, +1.0]."""
    if high_band.shape[0] < 2 or high_band.shape[1] == 0:
        return 1.0
    n_samples = high_band.shape[1]
    seg_len = min(n_samples, max(2048, sr))
    if n_samples <= seg_len * max_segments:
        left, right = high_band[0], high_band[1]
    else:
        margin = int(n_samples * 0.04)
        span_end = max(margin + seg_len, n_samples - margin)
        starts = np.linspace(margin, span_end - seg_len, max_segments, dtype=int)
        left = np.concatenate([high_band[0, s : s + seg_len] for s in starts])
        right = np.concatenate([high_band[1, s : s + seg_len] for s in starts])

    denom = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denom < 1e-9:
        return 1.0
    return float(np.clip(np.dot(left, right) / denom, -1.0, 1.0))
