from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StudioWorkspaceConfig:
    """Path and runtime settings for studio workflows."""

    vocal_root: Path = Path("vocal")
    output_dir: Path = Path("output")
    cover_dir: Path = Path("cover_image")
    server_port: int = 8765


@dataclass(frozen=True)
class MixerConfig:
    """Default DSP and loudness bounds for DAW channel strips and buses."""

    sample_rate: int = 44100
    default_target_lufs: float = -10.0
    limiter_threshold_db: float = -1.0
    limiter_release_ms: float = 80.0
