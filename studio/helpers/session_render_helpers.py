"""Helper functions used by studio.services.session_render_engine."""

from __future__ import annotations

from pathlib import Path
from typing import Tuple

import librosa
import numpy as np

from studio.helpers.fx_helpers import to_samples_first
from studio.utils.track_versions import discover_versions, strip_version_suffix


def load_stereo(path: Path, target_sr: int = 44100) -> Tuple[np.ndarray, int]:
    data, _ = librosa.load(str(path), sr=target_sr, mono=False)
    return to_samples_first(data), target_sr


def allocate_next_version_dir(output_dir: Path, base_slug: str) -> Tuple[int, Path]:
    base = strip_version_suffix(base_slug)
    existing = discover_versions(Path(output_dir), base)
    max_ver = max((int(v.get("version") or 0) for v in existing), default=0)
    next_ver = max_ver + 1
    ver_dir = Path(output_dir) / base / f"{base}_v{next_ver}"
    return next_ver, ver_dir
