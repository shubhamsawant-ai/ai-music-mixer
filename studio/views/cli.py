from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional, Sequence

from studio.config.presets import CREATE_PRESETS, REMIX_PRESETS, VOICE_PRESETS
from studio.config.settings import (
    DEFAULT_ACESTEP_URL,
    DEFAULT_BITRATE,
    DEFAULT_FPS,
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_YEAR,
    VALID_VIDEO_MODES,
)
from studio.controllers import (
    CreateController,
    RemixController,
    TagController,
    VideoController,
)
from studio.models.requests import (
    CreateTrackRequest,
    RemixTrackRequest,
    TagTrackRequest,
    VideoRenderRequest,
)
from studio.models.track import TrackArtifacts
from studio.utils.system import configure_logging
from studio.cockpit.api import run_cockpit_server


def _add_metadata_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--cover", type=Path, default=None, help="Album artwork PNG/JPG path"
    )
    parser.add_argument("--title", type=str, default=None, help="Song title metadata")
    parser.add_argument("--artist", type=str, default=None, help="Artist name metadata")
    parser.add_argument("--album", type=str, default=None, help="Album name metadata")
    parser.add_argument(
        "--comment", type=str, default=None, help="ID3 comment meta tag"
    )


def _add_video_flags(parser: argparse.ArgumentParser) -> None:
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


def _print_artifacts(label: str, artifacts: TrackArtifacts) -> None:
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


def _print_presets() -> None:
    print(
        f"\n=== CREATE PRESETS ({len(CREATE_PRESETS)}) (`main.py create --style <name>`) ==="
    )
    print(f"{'Style':<24} {'BPM':<6} {'Key':<12} {'LUFS':<7} {'Genre'}")
    print("-" * 78)
    for name, cfg in CREATE_PRESETS.items():
        print(
            f"{name:<24} {cfg['bpm']:<6} {cfg['key']:<12} {cfg['target_lufs']:<7.1f} {cfg.get('genre', 'EDM')}"
        )

    print(
        f"\n=== REMIX PRESETS ({len(REMIX_PRESETS)}) (`main.py remix --style <name>`) ==="
    )
    print(f"{'Style':<24} {'Cover Strength':<16} {'Instruments'}")
    print("-" * 78)
    for name, cfg in REMIX_PRESETS.items():
        inst = cfg["instruments"]
        if len(inst) > 42:
            inst = inst[:39] + "..."
        print(f"{name:<24} {cfg['cover_strength']:<16.2f} {inst}")

    print("\n=== VOICE SHORTCUTS (`--voice-type <name>`) ===")
    print(
        ", ".join(VOICE_PRESETS.keys())
        + "  (auto-adapts to Indian playback when --lang hi)"
    )

    print("\n=== VISUALIZER MODES (`--video-mode` / `--mode`) ===")
    print(", ".join(VALID_VIDEO_MODES))
    print()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="main.py",
        description="AI Music Studio (MVC): Create Original Tracks, Remix Songs, Tag Metadata, and Render Visualizers",
    )
    sub = p.add_subparsers(dest="command", required=True)

    # --- CREATE ---
    c = sub.add_parser(
        "create", help="Create an original track from scratch with NO input audio"
    )
    c.add_argument(
        "--style", default="garrix_trance", choices=list(CREATE_PRESETS.keys())
    )
    c.add_argument(
        "--duration", type=float, default=120.0, help="Track length in seconds (15-600)"
    )
    c.add_argument("--bpm", type=int, default=None, help="Override preset BPM")
    c.add_argument(
        "--key",
        type=str,
        default=None,
        help="Musical key (e.g., 'F# minor', 'D major')",
    )
    c.add_argument("--prompt", type=str, default=None, help="Custom style caption")
    c.add_argument(
        "--lyrics", type=str, default=None, help="Inline [Section] tags or lyrics"
    )
    c.add_argument(
        "--lyrics-file",
        type=Path,
        default=None,
        help="Path to a .txt file with lyrics & [Section] tags",
    )
    c.add_argument(
        "--voice-type",
        choices=list(VOICE_PRESETS.keys()),
        default=None,
        help="Quick vocal preset: male, female, duet",
    )
    c.add_argument(
        "--voice",
        type=str,
        default=None,
        help="Custom vocal description (overrides --voice-type)",
    )
    c.add_argument(
        "--lang",
        type=str,
        default="auto",
        help="Vocal language code (e.g., en, hi, auto)",
    )
    c.add_argument(
        "--steps",
        type=int,
        default=None,
        help="Inference steps (default: 12 turbo, 32 base)",
    )
    c.add_argument(
        "--seed", type=int, default=None, help="Fix seed to iterate on a melody"
    )
    c.add_argument(
        "--no-thinking", action="store_true", help="Disable 5Hz LM structural planning"
    )
    c.add_argument(
        "--no-clean-ai",
        action="store_true",
        help="Disable ACE-Step de-hiss / 3.1kHz notch / mono-bass cleanup",
    )
    c.add_argument(
        "--target-lufs",
        type=float,
        default=None,
        help="Override preset loudness (e.g., -8.0)",
    )
    c.add_argument("--acestep-url", type=str, default=DEFAULT_ACESTEP_URL)
    c.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    c.add_argument("--name", type=str, default=None)
    c.add_argument("--bitrate", type=str, default=DEFAULT_BITRATE)
    c.add_argument(
        "--vocal-map",
        type=Path,
        default=None,
        help="Optional vocal_map.json for synced lyrics overlay",
    )
    _add_metadata_flags(c)
    _add_video_flags(c)

    # --- REMIX ---
    r = sub.add_parser(
        "remix",
        help="Remix an existing song (Vocal Extraction -> New Band -> Studio Master)",
    )
    r.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Input song path (e.g., input/my_song_clean.mp3)",
    )
    r.add_argument("--style", default="acoustic", choices=list(REMIX_PRESETS.keys()))
    r.add_argument("--tag", type=str, default=None)
    r.add_argument("--prompt", type=str, default=None, help="Custom Step 2 band prompt")
    r.add_argument(
        "--mix-prompt", type=str, default=None, help="Custom Step 3 mastering prompt"
    )
    r.add_argument("--instruments", type=str, default=None)
    r.add_argument("--reference", type=Path, default=None)
    r.add_argument("--start", type=float, default=0.0)
    r.add_argument(
        "--duration", type=float, default=None, help="Omit to process full song"
    )
    r.add_argument("--lang", type=str, default="hi")
    r.add_argument(
        "--whisper-size", default="small", choices=["tiny", "base", "small", "medium"]
    )
    r.add_argument("--skip-lyrics", action="store_true")
    r.add_argument("--engine", default="auto", choices=["auto", "cover", "complete"])
    r.add_argument("--steps", type=int, default=None)
    r.add_argument("--cover-strength", type=float, default=None)
    r.add_argument("--drums-from", type=Path, default=None)
    r.add_argument("--bass-from", type=Path, default=None)
    r.add_argument("--chords-from", type=Path, default=None)
    r.add_argument("--no-sync", action="store_true")
    r.add_argument("--force-step1", action="store_true")
    r.add_argument("--force-step2", action="store_true")
    r.add_argument("--model", type=str, default=DEFAULT_OLLAMA_MODEL)
    r.add_argument("--no-llm", action="store_true")
    r.add_argument("--acestep-url", type=str, default=DEFAULT_ACESTEP_URL)
    r.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    r.add_argument("--name", type=str, default=None)
    r.add_argument("--no-wav", action="store_true")
    r.add_argument("--bitrate", type=str, default=DEFAULT_BITRATE)
    r.add_argument(
        "--no-lyrics-overlay",
        action="store_true",
        help="Hide synced Step 1 lyric captions in video",
    )
    r.add_argument(
        "--no-clean-ai",
        action="store_true",
        help="Disable Hybrid Adaptive ACE-Step band cleanup",
    )
    _add_metadata_flags(r)
    _add_video_flags(r)

    # --- VIDEO ---
    v = sub.add_parser(
        "video",
        help="Render a beat-reactive .mp4 from any existing mastered audio + cover",
    )
    v.add_argument(
        "--audio", type=Path, required=True, help="Mastered .mp3 or .wav file"
    )
    v.add_argument(
        "--cover", type=Path, required=True, help="Cover artwork .png or .jpg"
    )
    v.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Explicit output .mp4 path (defaults to output/<name>/)",
    )
    v.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Root output directory",
    )
    v.add_argument(
        "--mode",
        choices=list(VALID_VIDEO_MODES),
        default="radial",
        help="Visualizer style",
    )
    v.add_argument(
        "--vocal-map",
        type=Path,
        default=None,
        help="Optional Step 1 vocal_map.json for synced lyrics",
    )
    v.add_argument(
        "--vertical",
        action="store_true",
        help="Export 1080x1920 vertical video for Reels/Shorts",
    )
    v.add_argument(
        "--fps",
        type=int,
        default=DEFAULT_FPS,
        help=f"Frame rate (default: {DEFAULT_FPS})",
    )
    v.add_argument(
        "--clean-audio",
        action="store_true",
        help="Run Hybrid Adaptive ACE-Step cleanup before rendering (skipped if already cleaned)",
    )
    v.add_argument(
        "--force-clean-audio",
        action="store_true",
        help="Force --clean-audio even if track.json marks audio as already cleaned",
    )

    # --- TAG ---
    t = sub.add_parser(
        "tag", help="Embed cover art and ID3 metadata into any existing .mp3 or .wav"
    )
    t.add_argument("--file", type=Path, required=True, help="Target .mp3 or .wav file")
    t.add_argument(
        "--cover", type=Path, default=None, help="Cover image path (.jpg or .png)"
    )
    t.add_argument("--title", type=str, default=None)
    t.add_argument("--artist", type=str, default=None)
    t.add_argument("--album", type=str, default=None)
    t.add_argument("--genre", type=str, default=None)
    t.add_argument("--year", type=str, default=DEFAULT_YEAR)
    t.add_argument("--bpm", type=int, default=None)
    t.add_argument("--comment", type=str, default=None)

    # --- PRESETS ---
    sub.add_parser(
        "presets",
        help="List all available create, remix, voice, and visualizer presets",
    )
    cockpit_p = sub.add_parser("cockpit", help="Launch MFX LangGraph Release & Judge Cockpit")
    cockpit_p.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    cockpit_p.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")

    return p


def run_cli(argv: Optional[Sequence[str]] = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)

    if args.command == "presets":
        _print_presets()
        return 0

    if args.command == "create":
        artifacts = CreateController().execute(CreateTrackRequest.from_args(args))
        _print_artifacts("Create", artifacts)
        return 0

    if args.command == "remix":
        artifacts = RemixController().execute(RemixTrackRequest.from_args(args))
        _print_artifacts("Remix", artifacts)
        return 0

    if args.command == "video":
        artifacts = VideoController().execute(VideoRenderRequest.from_args(args))
        _print_artifacts("Video", artifacts)
        return 0

    if args.command == "tag":
        ok = TagController().execute(TagTrackRequest.from_args(args))
        return 0 if ok else 1

    if args.command == "cockpit":
        run_cockpit_server(host=args.host, port=args.port)
        return 0

    return 1
