"""Data models used by studio.cockpit.routes.remix."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class RemixInspectRequest(BaseModel):
    source_path: str = Field(..., min_length=1)
    style: Optional[str] = None


class RemixSessionCreateRequest(BaseModel):
    source_path: str = Field(..., min_length=1)
    style: str = "acoustic"
    concept: str = ""
    title: Optional[str] = None
    language: Optional[str] = None
    master_bpm: Optional[float] = None
    master_key: Optional[str] = None
    music_prompt: Optional[str] = None
    extract_stems: bool = True
    allow_network: bool = True
