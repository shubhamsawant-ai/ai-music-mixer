"""Helper functions used by studio.services.daw_mixer_engine."""

from __future__ import annotations

import math

import numpy as np
from scipy import signal


def db_to_linear_gain(db: float) -> float:
    return float(10.0 ** (float(db) / 20.0))


def apply_deesser(
    stereo_nf: np.ndarray, sr: int, amount: float = 0.35, center_hz: float = 6500.0
) -> np.ndarray:
    amt = float(max(0.0, min(1.0, amount)))
    if amt <= 0.01 or len(stereo_nf) < 64:
        return stereo_nf
    nyq = sr * 0.5
    lo = max(3500.0, min(nyq * 0.75, center_hz * 0.75))
    hi = max(lo + 500.0, min(nyq * 0.92, center_hz * 1.38))
    sos = signal.butter(3, [lo, hi], btype="bandpass", fs=sr, output="sos")
    out = stereo_nf.copy()
    win = max(8, int(0.008 * sr))
    kernel = np.ones(win, dtype=np.float32) / float(win)
    max_cut_db = 9.0 * amt
    for ch in range(2):
        sib = signal.sosfilt(sos, out[:, ch].astype(np.float64)).astype(np.float32)
        env = np.convolve(np.abs(sib), kernel, mode="same")
        thresh = max(float(np.percentile(env, 88)), 1e-4)
        over = np.clip((env - thresh) / (thresh * 1.5 + 1e-9), 0.0, 1.0)
        gain = (10.0 ** ((-max_cut_db * over) / 20.0)).astype(np.float32)
        out[:, ch] = (out[:, ch] - sib) + sib * gain
    return out


def apply_equal_power_pan(stereo_nf: np.ndarray, pan: float) -> np.ndarray:
    p = float(max(-1.0, min(1.0, pan)))
    if abs(p) < 0.005:
        return stereo_nf
    theta = (p + 1.0) * 0.25 * math.pi
    g_l = math.cos(theta) * math.sqrt(2.0)
    g_r = math.sin(theta) * math.sqrt(2.0)
    out = stereo_nf.copy()
    out[:, 0] *= float(g_l)
    out[:, 1] *= float(g_r)
    return out
