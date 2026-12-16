from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional


def configure_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%H:%M:%S",
    )


@contextlib.contextmanager
def keep_mac_awake():
    """Prevents macOS idle sleep during long generation or rendering runs."""
    proc = None
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        try:
            proc = subprocess.Popen(
                ["caffeinate", "-i", "-w", str(os.getpid())],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            proc = None
    try:
        yield
    finally:
        if proc and proc.poll() is None:
            proc.terminate()


def validate_cover_for_video(enabled: bool, cover_path: Optional[Path]) -> None:
    if not enabled:
        return
    if not cover_path:
        raise ValueError("--video requires --cover <path/to/cover.png|jpg>.")
    if not cover_path.exists():
        raise FileNotFoundError(f"Cover image not found for --video: {cover_path}")
