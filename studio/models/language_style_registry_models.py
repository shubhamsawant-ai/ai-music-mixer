"""Data models used by studio.services.language_style_registry."""

from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field

WorkflowMode = Literal["create", "remix", "mashup"]


class LanguageSpec(BaseModel):
    code: str
    label: str
    acestep_lang: str = "en"
    script_hint: str = "Romanized phonetic phrasing for clean vocal articulation"
    seo_keywords: List[str] = Field(default_factory=list)
    seo_hashtags: List[str] = Field(default_factory=list)
    is_custom: bool = False


class StyleSpec(BaseModel):
    id: str
    label: str
    modes: List[WorkflowMode] = Field(default_factory=lambda: ["create", "remix", "mashup"])
    bpm_min: int = 90
    bpm_max: int = 150
    default_bpm: int = 128
    target_lufs: float = -9.5
    default_video_mode: str = "bass_quake"
    vocal_pocket_db: float = -2.8
    acestep_tags: str = ""
    seo_keywords: List[str] = Field(default_factory=list)
    seo_hashtags: List[str] = Field(default_factory=list)
    description: str = ""
    is_custom: bool = False


class RegistryFileSchema(BaseModel):
    languages: List[LanguageSpec] = Field(default_factory=list)
    styles: List[StyleSpec] = Field(default_factory=list)
