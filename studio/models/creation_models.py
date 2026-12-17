"""Data models used by studio.cockpit.routes.creation."""

from __future__ import annotations

from typing import List

from pydantic import BaseModel, Field


class CreationScriptRequest(BaseModel):
    title: str = "Untitled Track"
    concept: str = Field(..., min_length=2)
    style: str = "bollywood_club_mashup"
    language: str = "en"
    bpm: float = 124.0
    voice_type: str = "female"
    target_duration_sec: int = Field(default=180, ge=15, le=600)
    verify_with_models: List[str] = Field(default_factory=list)
