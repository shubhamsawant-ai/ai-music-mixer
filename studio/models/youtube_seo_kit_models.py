"""Data models used by studio.services.youtube_seo_kit_service."""

from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field


class SeoScoreBreakdown(BaseModel):
    title_score: int = Field(0, ge=0, le=25)
    keyword_score: int = Field(0, ge=0, le=20)
    description_score: int = Field(0, ge=0, le=20)
    tags_score: int = Field(0, ge=0, le=15)
    packaging_score: int = Field(0, ge=0, le=20)
    total_score: int = Field(0, ge=0, le=100)
    grade: Literal["A+", "A", "B", "C", "D"] = "D"
    tag_char_count: int = 0
    issues: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)


class YouTubeSeoKit(BaseModel):
    version: int = 1
    base_slug: str = ""
    search_query: str = ""
    keywords_used: List[str] = Field(default_factory=list)
    title: str = ""
    alternate_titles: List[str] = Field(default_factory=list)
    description: str = ""
    tags: List[str] = Field(default_factory=list)
    hashtags: List[str] = Field(default_factory=list)
    chapters: List[str] = Field(default_factory=list)
    thumbnail_hook: str = ""
    thumbnail_badge: str = ""
    source: Literal["llm+search", "template+search"] = "template+search"
    updated_at: str = ""
    seo_score: SeoScoreBreakdown = Field(default_factory=SeoScoreBreakdown)
