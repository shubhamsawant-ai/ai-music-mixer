from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from studio.config.settings import DEFAULT_FPS, DEFAULT_YEAR


def _sanitize_track_name(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()).strip("._-")
    for suffix in ("_master", "_raw", "_cleaned"):
        if clean.endswith(suffix) and len(clean) > len(suffix):
            clean = clean[: -len(suffix)]
    return clean or "untitled_track"


@dataclass
class SeoInputContext:
    track_name: str
    output_dir: Path
    master_wav_path: Path | None = None
    master_mp3_path: Path | None = None
    video_path: Path | None = None
    genre: str = "Electronic"
    subgenre: str = ""
    mood: str = "High Energy"
    use_case: str = "Workout & Focus"
    language: str = "English"
    bpm: float | None = None
    musical_key: str = ""
    duration_sec: float = 0.0
    is_remix: bool = False
    is_ai_generated: bool = True
    lyrics_text: str = ""
    extra_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class TrackMetadata:
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    genre: Optional[str] = None
    year: Optional[str] = DEFAULT_YEAR
    bpm: Optional[int] = None
    cover_path: Optional[Path] = None
    comment: Optional[str] = None


@dataclass
class VideoOptions:
    enabled: bool = False
    mode: str = "radial"
    vertical: bool = False
    fps: int = DEFAULT_FPS
    vocal_map: Optional[Path] = None


@dataclass
class TrackArtifacts:
    mp3: Optional[Path] = None
    wav: Optional[Path] = None
    video: Optional[Path] = None
    elapsed_sec: float = 0.0
    track_dir: Optional[Path] = None
    raw_wav: Optional[Path] = None
    manifest: Optional[Path] = None

    @classmethod
    def for_track(
        cls, output_root: Path, name: str, create_dir: bool = True
    ) -> "TrackArtifacts":
        """Single source of truth for output/<name>/ artifact routing."""
        root = Path(output_root)
        clean_name = _sanitize_track_name(name)
        track_dir = root if root.name == clean_name else (root / clean_name)
        if create_dir:
            track_dir.mkdir(parents=True, exist_ok=True)
        return cls(
            track_dir=track_dir,
            raw_wav=track_dir / f"{clean_name}_raw.wav",
            wav=track_dir / f"{clean_name}_master.wav",
            mp3=track_dir / f"{clean_name}_master.mp3",
            manifest=track_dir / "track.json",
        )

    def video_path(self, mode: str, vertical: bool = False) -> Path:
        if not self.track_dir:
            raise ValueError("TrackArtifacts.track_dir is not set.")
        suffix = f"{mode}_vertical" if vertical else mode
        return self.track_dir / f"{self.track_dir.name}_{suffix}.mp4"

    @classmethod
    def resolve_track_dir(
        cls, output_root: Path, audio_path: Path, create_dir: bool = True
    ) -> Path:
        """
        Resolves the target output/<name>/ directory for an existing audio file:
        - If audio is already nested inside output/<name>/, keep it right there.
        - If audio sits flat in output/ (or elsewhere), route into output/<clean_stem>/.
        """
        root = Path(output_root)
        audio = Path(audio_path)
        try:
            root_res = root.resolve()
            audio_res = audio.resolve()
            if root_res in audio_res.parents and audio_res.parent != root_res:
                target_dir = audio.parent
            else:
                target_dir = root / _sanitize_track_name(audio.stem)
        except Exception:
            target_dir = root / _sanitize_track_name(audio.stem)

        if create_dir:
            target_dir.mkdir(parents=True, exist_ok=True)
        return target_dir

    def write_manifest(self, data: Dict[str, Any]) -> Path:
        """Persists reproducible track metadata & AI disclosure record to output/<name>/track.json."""
        if not self.manifest:
            if not self.track_dir:
                raise ValueError("TrackArtifacts.track_dir is not set.")
            self.manifest = self.track_dir / "track.json"
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        payload: Dict[str, Any] = {
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "ai_generated": True,
            **data,
            "artifacts": {
                "raw_wav": str(self.raw_wav) if self.raw_wav else None,
                "wav": str(self.wav) if self.wav else None,
                "mp3": str(self.mp3) if self.mp3 else None,
                "video": str(self.video) if self.video else None,
            },
        }
        self.manifest.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return self.manifest


@dataclass
class SeoCategoryBreakdown:
    retention_pacing: int = 0  # out of 40
    title_thumbnail: int = 0  # out of 30
    description_intent: int = 0  # out of 15
    tags_hygiene: int = 0  # out of 15


@dataclass
class SeoAuditFinding:
    code: str  # e.g., "SLOW_INTRO", "TITLE_LEN", "AI_DISCLOSURE"
    severity: str  # "info" | "warning" | "error"
    message: str


@dataclass
class YouTubeSeoPackage:
    title: str
    description: str
    tags: list[str]
    thumbnail_hook: str
    chapters: list[str] = field(default_factory=list)
    altered_or_synthetic_content: bool = True
    score: int = 0
    passed: bool = True
    breakdown: SeoCategoryBreakdown = field(default_factory=SeoCategoryBreakdown)
    findings: list[SeoAuditFinding] = field(default_factory=list)
    embedded_audio_tags: bool = False


@dataclass
class RetentionSignals:
    leading_silence_sec: float = 0.0
    intro_to_drop_sec: float | None = None
    energy_matches_vibe: bool = True
    has_clean_outro: bool = True
    notes: list[str] = field(default_factory=list)
