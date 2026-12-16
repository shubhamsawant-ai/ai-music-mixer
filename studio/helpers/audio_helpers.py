from __future__ import annotations

from typing import Any

import numpy as np


def db_to_gain(db: float) -> float:
    return float(10.0 ** (float(db) / 20.0))


def scale_db_to_linear(db: float) -> float:
    return db_to_gain(db)


def ensure_stereo_samples_first(audio: np.ndarray) -> np.ndarray:
    """Normalizes audio buffer to contiguous float32 shape (samples, 2)."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.ascontiguousarray(np.stack([arr, arr], axis=1), dtype=np.float32)
    if arr.shape[0] <= 2 and arr.shape[1] > 2:
        arr = arr.T
    if arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    return np.ascontiguousarray(arr[:, :2], dtype=np.float32)


def unwrap_audio_result(result: Any) -> np.ndarray:
    """Extracts stereo (samples, 2) float32 audio from a tuple or direct array."""
    raw = result[0] if isinstance(result, tuple) else result
    return ensure_stereo_samples_first(raw)
