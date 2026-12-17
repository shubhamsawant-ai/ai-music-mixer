"""Helper functions used by studio.controllers.video_controller."""

from __future__ import annotations

import json
from pathlib import Path


def is_already_cleaned(audio_path: Path, target_dir: Path) -> bool:
    """Checks filename and sibling track.json to prevent accidental double DSP cleanup."""
    if audio_path.stem.endswith("_cleaned"):
        return True
    for candidate_dir in (audio_path.parent, target_dir):
        manifest = candidate_dir / "track.json"
        if manifest.exists():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                if data.get("clean_ai_artifacts") is True:
                    return True
            except Exception:
                pass
    return False


def load_existing_manifest(target_dir: Path, audio_path: Path) -> dict:
    for candidate_dir in (target_dir, audio_path.parent):
        manifest = candidate_dir / "track.json"
        if manifest.exists():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {}
