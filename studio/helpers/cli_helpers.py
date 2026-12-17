"""Helper functions used by studio.views.cli."""

from __future__ import annotations

import argparse
from pathlib import Path

from studio.config.presets import CREATE_PRESETS, REMIX_PRESETS, VOICE_PRESETS
from studio.config.settings import DEFAULT_FPS, VALID_VIDEO_MODES
from studio.models.track import TrackArtifacts


def add_metadata_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cover", type=Path, default=None, help="Album artwork PNG/JPG path")
    parser.add_argument("--title", type=str, default=None, help="Song title metadata")
    parser.add_argument("--artist", type=str, default=None, help="Artist name metadata")
    parser.add_argument("--album", type=str, default=None, help="Album name metadata")
    parser.add_argument("--comment", type=str, default=None, help="ID3 comment meta tag")


def add_video_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--video",
        action="store_true",
        help="Also render a beat-reactive .mp4 using --cover",
    )
    parser.add_argument(
        "--video-mode",
        choices=list(VALID_VIDEO_MODES),
        default="radial",
        help="Visualizer style",
    )
    parser.add_argument(
        "--vertical",
        action="store_true",
        help="Export 1080x1920 vertical video for Reels/Shorts",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=DEFAULT_FPS,
        help=f"Video frame rate (default: {DEFAULT_FPS})",
    )


def print_artifacts(label: str, artifacts: TrackArtifacts) -> None:
    dt = int(artifacts.elapsed_sec)
    print(f"\n[DONE] {label} finished in {dt // 60}m {dt % 60}s")
    if artifacts.track_dir:
        print(f"  DIR      -> {artifacts.track_dir}")
    if artifacts.mp3:
        print(f"  MP3      -> {artifacts.mp3}")
    if artifacts.wav:
        print(f"  WAV      -> {artifacts.wav}")
    if artifacts.video:
        print(f"  VIDEO    -> {artifacts.video}")
    if artifacts.manifest and artifacts.manifest.exists():
        print(f"  MANIFEST -> {artifacts.manifest}")
    print()


def print_presets() -> None:
    print(f"\n=== CREATE PRESETS ({len(CREATE_PRESETS)}) (`main.py create --style <name>`) ===")
    print(f"{'Style':<24} {'BPM':<6} {'Key':<12} {'LUFS':<7} {'Genre'}")
    print("-" * 78)
    for name, cfg in CREATE_PRESETS.items():
        print(
            f"{name:<24} {cfg['bpm']:<6} {cfg['key']:<12} {cfg['target_lufs']:<7.1f} {cfg.get('genre', 'EDM')}"
        )

    print(f"\n=== REMIX PRESETS ({len(REMIX_PRESETS)}) (`main.py remix --style <name>`) ===")
    print(f"{'Style':<24} {'Cover Strength':<16} {'Instruments'}")
    print("-" * 78)
    for name, cfg in REMIX_PRESETS.items():
        inst = cfg["instruments"]
        if len(inst) > 42:
            inst = inst[:39] + "..."
        print(f"{name:<24} {cfg['cover_strength']:<16.2f} {inst}")

    print("\n=== VOICE SHORTCUTS (`--voice-type <name>`) ===")
    print(", ".join(VOICE_PRESETS.keys()) + "  (auto-adapts to Indian playback when --lang hi)")

    print("\n=== VISUALIZER MODES (`--video-mode` / `--mode`) ===")
    print(", ".join(VALID_VIDEO_MODES))
    print()
