from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Dict

from studio.constants.stem_separation_constants import STEM_NAMES
from studio.helpers.stem_separation_helpers import run_demucs
from studio.pipeline.audio_io import load_audio, save_wav

logger = logging.getLogger(__name__)


def extract_stems(
    input_path: Path,
    vocal_root: Path = Path("vocal"),
    sample_rate: int = 44100,
    model_name: str = "htdemucs",
    reuse: bool = True,
) -> Dict[str, Path]:
    """Extracts and caches vocals, drums, bass, and other (harmony) inside vocal/<track>/."""
    src = Path(input_path)
    track_dir = Path(vocal_root) / src.stem
    track_dir.mkdir(parents=True, exist_ok=True)

    paths = {name: track_dir / f"{name}.wav" for name in STEM_NAMES}
    if reuse and all(p.exists() for p in paths.values()):
        logger.info("Reusing cached 4 stems from '%s'", track_dir)
        return paths

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        try:
            logger.info("Running Demucs (%s) on '%s'...", model_name, src.name)
            run_demucs(src, tmp_path, model_name=model_name, device="mps")
        except Exception as exc:
            logger.warning("MPS Demucs fallback to CPU (%s)", exc)
            run_demucs(src, tmp_path, model_name=model_name, device="cpu")

        stem_folder = tmp_path / model_name / src.stem
        if not stem_folder.exists():
            # Fallback lookup if demucs normalized the folder name
            candidates = list((tmp_path / model_name).glob("*"))
            if not candidates:
                raise FileNotFoundError(f"Demucs did not produce stems in {tmp_path}")
            stem_folder = candidates[0]

        for name in STEM_NAMES:
            raw_stem = stem_folder / f"{name}.wav"
            if not raw_stem.exists():
                raise FileNotFoundError(f"Missing stem '{name}.wav' in {stem_folder}")
            audio, _ = load_audio(raw_stem, target_sr=sample_rate)
            save_wav(audio, sample_rate, paths[name], subtype="PCM_24")

    logger.info("Saved 4 clean stems into '%s'", track_dir)
    return paths
