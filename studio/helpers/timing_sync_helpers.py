"""Helper functions used by studio.pipeline.timing_sync."""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.signal import butter, sosfiltfilt

from studio.pipeline.audio_io import load_audio, sanitize_audio, save_wav

logger = logging.getLogger("timing-sync")


def find_rubberband_cmd() -> Tuple[Optional[str], List[str]]:
    rb3 = shutil.which("rubberband-r3")
    if rb3:
        return rb3, ["-q"]
    rb = shutil.which("rubberband")
    if rb:
        return rb, ["-3", "-q"]
    return None, []


def fit_length(audio: np.ndarray, target_samples: int) -> np.ndarray:
    clean = sanitize_audio(audio)
    if clean.shape[1] == target_samples:
        return clean
    out = np.zeros((2, target_samples), dtype=np.float32)
    n = min(clean.shape[1], target_samples)
    out[:, :n] = clean[:, :n]
    return out


def low_band_mono(audio: np.ndarray, sr: int, cutoff_hz: float = 160.0) -> np.ndarray:
    mono = np.mean(sanitize_audio(audio), axis=0).astype(np.float32)
    try:
        sos = butter(4, cutoff_hz, btype="lowpass", fs=sr, output="sos")
        return sosfiltfilt(sos, mono).astype(np.float32)
    except Exception:
        return mono


def build_safe_timemap(
    windows: List[Dict[str, Any]],
    total_samples: int,
    sr: int,
    min_correct_ms: float = 18.0,
    max_local_stretch: float = 0.03,
) -> Optional[List[Tuple[int, int]]]:
    if not windows:
        return None

    raw_lags = np.array([w["lag_ms"] for w in windows], dtype=np.float32)
    if len(raw_lags) >= 3:
        kernel = np.array([0.25, 0.50, 0.25], dtype=np.float32)
        smooth_lags = np.convolve(np.pad(raw_lags, 1, mode="edge"), kernel, mode="valid")
    else:
        smooth_lags = raw_lags

    if float(np.max(np.abs(smooth_lags))) < min_correct_ms:
        return None

    points: List[Tuple[int, int]] = [(0, 0)]
    prev_src, prev_tgt = 0, 0

    for w, lag_ms in zip(windows, smooth_lags):
        tgt = int(round(w["center"] * sr))
        if tgt <= prev_tgt + int(0.5 * sr) or tgt >= total_samples - int(0.5 * sr):
            continue

        desired_src = int(round(tgt + (float(lag_ms) / 1000.0) * sr))
        dt = tgt - prev_tgt
        min_src = prev_src + int(round(dt * (1.0 - max_local_stretch)))
        max_src = prev_src + int(round(dt * (1.0 + max_local_stretch)))
        clamped_src = int(np.clip(desired_src, min_src, min(max_src, total_samples - int(0.25 * sr))))

        if clamped_src > prev_src:
            points.append((clamped_src, tgt))
            prev_src, prev_tgt = clamped_src, tgt

    if total_samples > prev_src and total_samples > prev_tgt:
        points.append((total_samples, total_samples))
    else:
        return None

    return points if len(points) >= 3 else None


def apply_rubberband_timemap(
    audio: np.ndarray,
    sr: int,
    timemap: List[Tuple[int, int]],
    rb_bin: str,
    rb_flags: List[str],
) -> np.ndarray:
    target_samples = audio.shape[1]
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        in_wav = tmp / "in.wav"
        out_wav = tmp / "out.wav"
        map_txt = tmp / "timemap.txt"

        save_wav(audio, sr, in_wav, subtype="PCM_24")
        map_txt.write_text("\n".join(f"{src_s} {tgt_s}" for src_s, tgt_s in timemap) + "\n", encoding="utf-8")

        cmd = [rb_bin, *rb_flags, "-t", "1.0", "--timemap", str(map_txt), str(in_wav), str(out_wav)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not out_wav.exists():
            fallback_cmd = [
                rb_bin,
                "-q",
                "-c",
                "5",
                "-t",
                "1.0",
                "--timemap",
                str(map_txt),
                str(in_wav),
                str(out_wav),
            ]
            res2 = subprocess.run(fallback_cmd, capture_output=True, text=True)
            if res2.returncode != 0 or not out_wav.exists():
                logger.warning("Rubberband warp failed (%s); keeping original stem.", res2.stderr.strip())
                return audio

        warped, _ = load_audio(out_wav, target_sr=sr)
        return fit_length(warped, target_samples)
