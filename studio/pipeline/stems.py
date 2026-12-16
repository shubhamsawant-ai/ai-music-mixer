from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict

from studio.pipeline.audio_io import load_audio, save_wav

logger = logging.getLogger(__name__)

STEM_NAMES = ("vocals", "drums", "bass", "other")


def _run_demucs(input_path: Path, out_dir: Path, model_name: str, device: str) -> None:
    cmd = [
        sys.executable,
        "-m",
        "demucs.separate",
        "-n",
        model_name,
        "-d",
        device,
        "-o",
        str(out_dir),
        str(input_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            proc.stderr.strip() or proc.stdout.strip() or "Demucs failed"
        )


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
            _run_demucs(src, tmp_path, model_name=model_name, device="mps")
        except Exception as exc:
            logger.warning("MPS Demucs fallback to CPU (%s)", exc)
            _run_demucs(src, tmp_path, model_name=model_name, device="cpu")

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
