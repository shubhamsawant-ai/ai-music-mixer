"""Helper functions used by studio.services.multi_track_mashup_service."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, List, Optional, Tuple

import librosa
import numpy as np

from studio.constants.multi_track_mashup_constants import NOTE_TO_PC, PC_TO_MAJOR_KEY, PC_TO_MINOR_KEY
from studio.utils.track_versions import discover_versions, strip_version_suffix


def parse_key_signature(key_str: Optional[str]) -> Optional[Tuple[int, str]]:
    text = str(key_str or "").strip()
    if not text:
        return None
    m = re.match(r"^([A-Ga-g][#b]?)\s*(minor|major|min|maj|m)?", text)
    if not m:
        return None
    pc = NOTE_TO_PC.get(m.group(1).upper())
    if pc is None:
        return None
    mode = "minor" if (m.group(2) or "major").lower() in {"minor", "min", "m"} else "major"
    return pc, mode


def suggest_centered_master_key(keys: List[str], prefer_minor: bool = True) -> Optional[str]:
    parsed = [p for k in keys if (p := parse_key_signature(k)) is not None]
    if len(parsed) < 2:
        return None
    rels = [((pc + 3) % 12 if mode == "minor" else pc) for pc, mode in parsed]
    best_rel, best_max, best_sum = rels[0], 12, 144
    for cand in range(12):
        shifts = [abs(((cand - r + 6) % 12) - 6) for r in rels]
        if (max(shifts), sum(shifts)) < (best_max, best_sum):
            best_rel, best_max, best_sum = cand, max(shifts), sum(shifts)
    return PC_TO_MINOR_KEY[best_rel] if prefer_minor else PC_TO_MAJOR_KEY[best_rel]


def allocate_next_version_dir(output_dir: Path, base_slug: str) -> Tuple[int, Path]:
    base = strip_version_suffix(base_slug)
    existing = discover_versions(Path(output_dir), base)
    next_ver = max((int(v.get("version") or 0) for v in existing), default=0) + 1
    return next_ver, Path(output_dir) / base / f"{base}_v{next_ver}"


def safe_slug(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_") or "mfx_mashup"


from studio.helpers.fx_helpers import to_samples_first


def to_channels_first(audio: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(to_samples_first(audio).T, dtype=np.float32)


def unwrap_audio(result: Any) -> np.ndarray:
    return to_samples_first(result[0] if isinstance(result, tuple) else result)


def load_audio_stereo(path: Path, target_sr: int = 44100) -> Tuple[np.ndarray, int]:
    data, _ = librosa.load(str(path), sr=target_sr, mono=False)
    return to_samples_first(data), target_sr


def time_stretch_stereo(stereo: np.ndarray, rate: float, sr: int = 44100) -> np.ndarray:
    safe_rate = float(np.clip(rate, 0.72, 1.38))
    if abs(safe_rate - 1.0) < 0.01:
        return stereo
    left = librosa.effects.time_stretch(stereo[:, 0].astype(np.float32), rate=safe_rate)
    right = librosa.effects.time_stretch(stereo[:, 1].astype(np.float32), rate=safe_rate)
    n = min(len(left), len(right))
    return np.nan_to_num(
        np.stack([left[:n], right[:n]], axis=1).astype(np.float32),
        nan=0.0,
        posinf=0.0,
        neginf=0.0,
    )


def pitch_shift_stereo(stereo: np.ndarray, sr: int, semitones: int) -> np.ndarray:
    if semitones == 0:
        return stereo
    left = librosa.effects.pitch_shift(stereo[:, 0].astype(np.float32), sr=sr, n_steps=float(semitones))
    right = librosa.effects.pitch_shift(stereo[:, 1].astype(np.float32), sr=sr, n_steps=float(semitones))
    n = min(len(left), len(right))
    return np.nan_to_num(
        np.stack([left[:n], right[:n]], axis=1).astype(np.float32),
        nan=0.0,
        posinf=0.0,
        neginf=0.0,
    )


def apply_edge_fades(stereo: np.ndarray, sr: int, fade_sec: float = 0.35) -> np.ndarray:
    out = stereo.copy()
    n = len(out)
    if n < 64:
        return out
    f = min(int(max(0.02, fade_sec) * sr), n // 3)
    if f > 1:
        ramp = np.linspace(0.0, 1.0, f, dtype=np.float32)[:, None]
        out[:f] *= ramp
        out[-f:] *= ramp[::-1]
    return out
