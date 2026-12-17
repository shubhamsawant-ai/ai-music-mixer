"""Data models used by studio.pipeline.audio_analysis."""

from __future__ import annotations

from typing import Dict

from pydantic import BaseModel, Field


class AudioDNA(BaseModel):
    duration_sec: float = 0.0
    bpm: float = 100.0
    first_beat_sec: float = 0.0
    key: str = "Unknown"
    key_root_pc: int = 0
    key_mode: str = "minor"
    key_confidence: float = 0.0
    integrated_lufs: float = -16.0
    crest_factor_db: float = 10.0
    band_db: Dict[str, float] = Field(default_factory=dict)
    tonal_feel: str = "balanced"
