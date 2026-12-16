from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from studio.config.settings import (
    DEFAULT_ACESTEP_URL,
    DEFAULT_BITRATE,
    DEFAULT_FPS,
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_YEAR,
)
from studio.models.track import TrackMetadata, VideoOptions


@dataclass
class CreateTrackRequest:
    style: str = "garrix_trance"
    duration: float = 120.0
    bpm: Optional[int] = None
    key: Optional[str] = None
    prompt: Optional[str] = None
    lyrics: Optional[str] = None
    lyrics_file: Optional[Path] = None
    voice_type: Optional[str] = None
    voice: Optional[str] = None
    lang: str = "auto"
    steps: Optional[int] = None
    seed: Optional[int] = None
    thinking: bool = True
    target_lufs: Optional[float] = None
    clean_ai_artifacts: bool = True
    acestep_url: str = DEFAULT_ACESTEP_URL
    output_dir: Path = DEFAULT_OUTPUT_DIR
    name: Optional[str] = None
    bitrate: str = DEFAULT_BITRATE
    metadata: TrackMetadata = field(default_factory=TrackMetadata)
    video: VideoOptions = field(default_factory=VideoOptions)

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "CreateTrackRequest":
        return cls(
            style=args.style,
            duration=args.duration,
            bpm=args.bpm,
            key=args.key,
            prompt=args.prompt,
            lyrics=args.lyrics,
            lyrics_file=args.lyrics_file,
            voice_type=args.voice_type,
            voice=args.voice,
            lang=args.lang,
            steps=args.steps,
            seed=args.seed,
            thinking=not args.no_thinking,
            target_lufs=args.target_lufs,
            clean_ai_artifacts=not getattr(args, "no_clean_ai", False),
            acestep_url=args.acestep_url,
            output_dir=args.output_dir,
            name=args.name,
            bitrate=args.bitrate,
            metadata=TrackMetadata(
                title=args.title,
                artist=args.artist,
                album=args.album,
                cover_path=args.cover,
                year=getattr(args, "year", DEFAULT_YEAR),
                comment=getattr(args, "comment", None),
            ),
            video=VideoOptions(
                enabled=args.video,
                mode=args.video_mode,
                vertical=args.vertical,
                fps=args.fps,
                vocal_map=args.vocal_map,
            ),
        )


@dataclass
class RemixTrackRequest:
    input_path: Path
    style: str = "acoustic"
    tag: Optional[str] = None
    prompt: Optional[str] = None
    mix_prompt: Optional[str] = None
    instruments: Optional[str] = None
    reference: Optional[Path] = None
    start: float = 0.0
    duration: Optional[float] = None
    lang: str = "hi"
    whisper_size: str = "small"
    skip_lyrics: bool = False
    engine: str = "auto"
    steps: Optional[int] = None
    cover_strength: Optional[float] = None
    drums_from: Optional[Path] = None
    bass_from: Optional[Path] = None
    chords_from: Optional[Path] = None
    enable_sync: bool = True
    force_step1: bool = False
    force_step2: bool = False
    ollama_model: str = DEFAULT_OLLAMA_MODEL
    use_llm: bool = True
    acestep_url: str = DEFAULT_ACESTEP_URL
    output_dir: Path = DEFAULT_OUTPUT_DIR
    name: Optional[str] = None
    export_wav: bool = True
    export_stems: bool = False
    target_lufs: Optional[float] = None
    bitrate: str = DEFAULT_BITRATE
    no_lyrics_overlay: bool = False
    clean_ai_artifacts: bool = True
    metadata: TrackMetadata = field(default_factory=TrackMetadata)
    video: VideoOptions = field(default_factory=VideoOptions)

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "RemixTrackRequest":
        return cls(
            input_path=args.input,
            style=args.style,
            tag=args.tag,
            prompt=args.prompt,
            mix_prompt=args.mix_prompt,
            instruments=args.instruments,
            reference=args.reference,
            start=args.start,
            duration=args.duration,
            lang=args.lang,
            whisper_size=args.whisper_size,
            skip_lyrics=args.skip_lyrics,
            engine=args.engine,
            steps=args.steps,
            cover_strength=args.cover_strength,
            drums_from=args.drums_from,
            bass_from=args.bass_from,
            chords_from=args.chords_from,
            enable_sync=not args.no_sync,
            force_step1=args.force_step1,
            force_step2=args.force_step2,
            ollama_model=args.model,
            use_llm=not args.no_llm,
            acestep_url=args.acestep_url,
            output_dir=args.output_dir,
            name=args.name,
            export_wav=not args.no_wav,
            bitrate=args.bitrate,
            no_lyrics_overlay=args.no_lyrics_overlay,
            clean_ai_artifacts=not getattr(args, "no_clean_ai", False),
            metadata=TrackMetadata(
                title=args.title,
                artist=args.artist,
                album=args.album,
                cover_path=args.cover,
                comment=getattr(args, "comment", None),
            ),
            video=VideoOptions(
                enabled=args.video,
                mode=args.video_mode,
                vertical=args.vertical,
                fps=args.fps,
            ),
        )


@dataclass
class VideoRenderRequest:
    audio_path: Path
    cover_path: Path
    out_path: Optional[Path] = None
    output_dir: Path = DEFAULT_OUTPUT_DIR
    mode: str = "radial"
    vocal_map: Optional[Path] = None
    vertical: bool = False
    fps: int = DEFAULT_FPS
    clean_audio: bool = False
    force_clean_audio: bool = False

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "VideoRenderRequest":
        return cls(
            audio_path=args.audio,
            cover_path=args.cover,
            out_path=args.out,
            output_dir=getattr(args, "output_dir", DEFAULT_OUTPUT_DIR),
            mode=args.mode,
            vocal_map=args.vocal_map,
            vertical=args.vertical,
            fps=args.fps,
            clean_audio=getattr(args, "clean_audio", False),
            force_clean_audio=getattr(args, "force_clean_audio", False),
        )


@dataclass
class TagTrackRequest:
    filepath: Path
    metadata: TrackMetadata

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "TagTrackRequest":
        return cls(
            filepath=args.file,
            metadata=TrackMetadata(
                title=args.title,
                artist=args.artist,
                album=args.album,
                genre=args.genre,
                year=args.year,
                bpm=args.bpm,
                cover_path=args.cover,
                comment=args.comment,
            ),
        )


@dataclass
class SeoRequest:
    target_path: Path  # either output/<track_name> or a specific audio/track.json file
    use_case: str | None = None
    mood: str | None = None
    language: str | None = None
    embed_audio_tags: bool = True
    write_sidecars: bool = True
    strict_mode: bool = False  # treat warnings as failing exit status if True
