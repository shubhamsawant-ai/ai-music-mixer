"""Helper functions used by studio.services.fx_engine."""

from __future__ import annotations

import math
import re
from typing import Any, Literal

import numpy as np
from pedalboard import Pedalboard
from scipy import signal


def slugify(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")


def unwrap_audio(result: Any) -> np.ndarray:
    raw = result[0] if isinstance(result, tuple) else result
    return to_samples_first(raw)


def to_samples_first(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.ascontiguousarray(np.stack([arr, arr], axis=1), dtype=np.float32)
    if arr.shape[0] <= 2 and arr.shape[1] > 2:
        arr = arr.T
    if arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    return np.ascontiguousarray(arr[:, :2], dtype=np.float32)


def to_channels_first(audio: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(to_samples_first(audio).T, dtype=np.float32)


def run_pedalboard(stereo_nf: np.ndarray, sr: int, board: Pedalboard) -> np.ndarray:
    if len(stereo_nf) <= 4:
        return stereo_nf.copy()
    ch_first = to_channels_first(stereo_nf)
    out = board(ch_first, sr)
    return to_samples_first(out)


def biquad_shelf_or_peak(
    stereo_nf: np.ndarray,
    sr: int,
    freq_hz: float,
    gain_db: float,
    q: float = 0.85,
    mode: Literal["lowshelf", "highshelf", "peak"] = "peak",
) -> np.ndarray:
    if abs(gain_db) < 0.05 or len(stereo_nf) < 16:
        return stereo_nf
    nyq = sr * 0.5
    f0 = max(20.0, min(nyq * 0.92, float(freq_hz)))
    w0 = 2.0 * math.pi * f0 / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    A = 10.0 ** (float(gain_db) / 40.0)
    alpha = sin_w0 / (2.0 * max(0.2, float(q)))

    if mode == "peak":
        b0 = 1.0 + alpha * A
        b1 = -2.0 * cos_w0
        b2 = 1.0 - alpha * A
        a0 = 1.0 + alpha / A
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha / A
    elif mode == "lowshelf":
        sq = 2.0 * math.sqrt(A) * alpha
        b0 = A * ((A + 1.0) - (A - 1.0) * cos_w0 + sq)
        b1 = 2.0 * A * ((A - 1.0) - (A + 1.0) * cos_w0)
        b2 = A * ((A + 1.0) - (A - 1.0) * cos_w0 - sq)
        a0 = (A + 1.0) + (A - 1.0) * cos_w0 + sq
        a1 = -2.0 * ((A - 1.0) + (A + 1.0) * cos_w0)
        a2 = (A + 1.0) + (A - 1.0) * cos_w0 - sq
    else:
        sq = 2.0 * math.sqrt(A) * alpha
        b0 = A * ((A + 1.0) + (A - 1.0) * cos_w0 + sq)
        b1 = -2.0 * A * ((A - 1.0) + (A + 1.0) * cos_w0)
        b2 = A * ((A + 1.0) + (A - 1.0) * cos_w0 - sq)
        a0 = (A + 1.0) - (A - 1.0) * cos_w0 + sq
        a1 = 2.0 * ((A - 1.0) - (A + 1.0) * cos_w0)
        a2 = (A + 1.0) - (A - 1.0) * cos_w0 - sq

    b = np.array([b0 / a0, b1 / a0, b2 / a0], dtype=np.float64)
    a = np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)
    out = np.empty_like(stereo_nf, dtype=np.float32)
    for ch in range(2):
        out[:, ch] = signal.lfilter(b, a, stereo_nf[:, ch].astype(np.float64)).astype(np.float32)
    return out


def make_verification_signal(sr: int = 44100, duration_sec: float = 0.6) -> np.ndarray:
    """Generates a broadband stereo test signal (fundamental + harmonics + transient) for DSP verification."""
    n = int(sr * duration_sec)
    t = np.linspace(0.0, duration_sec, n, endpoint=False, dtype=np.float32)
    env = np.minimum(1.0, t / 0.02) * np.minimum(1.0, (duration_sec - t) / 0.03)
    left = (
        0.22 * np.sin(2.0 * np.pi * 220.0 * t)
        + 0.14 * np.sin(2.0 * np.pi * 660.0 * t)
        + 0.08 * np.sin(2.0 * np.pi * 2800.0 * t)
    ) * env
    right = (
        0.22 * np.sin(2.0 * np.pi * 220.0 * t + 0.15)
        + 0.14 * np.sin(2.0 * np.pi * 880.0 * t)
        + 0.08 * np.sin(2.0 * np.pi * 3200.0 * t)
    ) * env
    return np.stack([left, right], axis=1).astype(np.float32)
