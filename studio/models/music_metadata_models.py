"""Data models used by studio.services.music_metadata_service."""

from __future__ import annotations

from typing import Any, Dict, List, Literal

from pydantic import BaseModel, Field


class MetadataDefaults(BaseModel):
    artist: str = ""
    album_template: str = "{title} (v{version})"
    album_artist: str = ""
    composer: str = ""
    publisher: str = ""
    copyright_template: str = "© {year} {artist}"
    default_hashtag: str = ""
    custom_tags: Dict[str, str] = Field(default_factory=dict)


class MusicMetadata(BaseModel):
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    genre: str = ""
    date: str = ""
    bpm: str = ""
    initial_key: str = ""
    composer: str = ""
    publisher: str = ""
    copyright: str = ""
    comment: str = ""
    keywords: List[str] = Field(default_factory=list)
    hashtags: List[str] = Field(default_factory=list)
    lyrics: str = ""
    youtube_url: str = ""
    embed_cover: bool = True
    custom_tags: Dict[str, str] = Field(default_factory=dict)


class MetadataCheckItem(BaseModel):
    field: str
    status: Literal["pass", "warn", "fail"]
    message: str


class MetadataReviewReport(BaseModel):
    score: int = Field(0, ge=0, le=100)
    grade: Literal["A+", "A", "B", "C", "D"] = "D"
    verdict: Literal["ready", "needs_polish", "missing_critical"] = "needs_polish"
    identity_score: int = Field(0, ge=0, le=25)
    youtube_alignment_score: int = Field(0, ge=0, le=25)
    dj_streaming_score: int = Field(0, ge=0, le=20)
    packaging_score: int = Field(0, ge=0, le=15)
    formatting_score: int = Field(0, ge=0, le=15)
    checks: List[MetadataCheckItem] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)
    suggested_patch: Dict[str, Any] = Field(default_factory=dict)
    llm_notes: str = ""
    source: Literal["llm+rules", "rules"] = "rules"
    reviewed_at: str = ""
