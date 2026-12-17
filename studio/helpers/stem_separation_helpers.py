"""Helper functions used by studio.pipeline.stem_separation."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def run_demucs(input_path: Path, out_dir: Path, model_name: str, device: str) -> None:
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
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "Demucs failed")
