from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from studio.config.settings import DEFAULT_FPS, DEFAULT_OUTPUT_DIR, VALID_VIDEO_MODES
from studio.controllers.video_controller import VideoController
from studio.models.requests import VideoRenderRequest
from studio.utils.system import configure_logging


def render_visualizer(*args: Any, **kwargs: Any) -> Path:
    """Lazy backward-compatible re-export of studio.services.visualizer_service.render_visualizer."""
    from studio.services.visualizer_service import render_visualizer as _render_visualizer

    return _render_visualizer(*args, **kwargs)


__all__ = ["render_visualizer"]

if __name__ == "__main__":
    configure_logging()
    p = argparse.ArgumentParser(description="Standalone beat-reactive music visualizer (hardware H.264)")
    p.add_argument("--audio", type=Path, required=True, help="Mastered .mp3 or .wav file")
    p.add_argument("--cover", type=Path, required=True, help="Cover artwork .png or .jpg")
    p.add_argument("--out", type=Path, default=None, help="Explicit output .mp4 path (defaults to output/<name>/)")
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Root output directory")
    p.add_argument("--mode", choices=list(VALID_VIDEO_MODES), default="radial")
    p.add_argument("--vocal-map", type=Path, default=None, help="Optional Step 1 vocal_map.json")
    p.add_argument("--vertical", action="store_true", help="Export 1080x1920 vertical video for Reels/Shorts")
    p.add_argument("--fps", type=int, default=DEFAULT_FPS)
    p.add_argument("--clean-audio", action="store_true", help="Run Hybrid Adaptive ACE-Step cleanup before rendering (skipped if already cleaned)")
    p.add_argument("--force-clean-audio", action="store_true", help="Force --clean-audio even if track.json marks audio as already cleaned")
    args = p.parse_args()

    artifacts = VideoController().execute(VideoRenderRequest.from_args(args))
    print(f"\n[VIDEO] Done -> {artifacts.video}\n")
