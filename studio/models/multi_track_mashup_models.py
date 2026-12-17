"""Data models used by studio.services.multi_track_mashup_service."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class VocalSourceSlot(BaseModel):
    source_path: str
    label: str = ""
    role: Literal["lead_vocal", "hook_vocal", "harmony_layer", "backing_bed"] = "lead_vocal"
    use_stem: Literal["vocals", "no_vocals", "full"] = "vocals"
    start_sec: float = 0.0
    end_sec: Optional[float] = None
    target_offset_sec: float = 0.0
    gain_db: float = 0.0
    fade_sec: float = 0.35
    detected_bpm: Optional[float] = None
    detected_key: Optional[str] = None
    source_duration_sec: Optional[float] = None
    lyrics_snippet: str = ""
    pulled_lines: List[str] = Field(default_factory=list)


class MashupPlanRequest(BaseModel):
    title: str = "Multi-Song Vocal Mashup"
    style: str = "bollywood_club_mashup"
    language: str = "hinglish"
    master_bpm: Optional[float] = None
    master_key: Optional[str] = None
    backing_mode: Literal["source_instrumental", "none"] = "source_instrumental"
    custom_lyrics: str = ""
    use_ai_lyrics: bool = True
    skip_lyrics: bool = False
    sources: List[VocalSourceSlot] = Field(default_factory=list)
