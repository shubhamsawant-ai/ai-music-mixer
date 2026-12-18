"""Data models used by studio.cockpit.schemas."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class CreateRunRequest(BaseModel):
    user_intent: str = Field(..., min_length=2, description="Mood, genre, or musical concept")
    mode: Literal["create", "remix", "mashup"] = "create"
    reference_query: Optional[str] = None
    input_audio_path: Optional[str] = None
    auto_approve: bool = False
    pause_after_render: bool = False
    thread_id: Optional[str] = None
    parent_thread_id: Optional[str] = None
    regen_scope: Literal["full", "spec_only", "audio_only"] = "full"
    regen_instruction: str = ""
    trend_brief: Optional[Dict[str, Any]] = None
    initial_spec: Optional[Dict[str, Any]] = None
    base_slug: Optional[str] = None
    current_version: int = 1
    versions: Optional[List[Dict[str, Any]]] = None


class RegenerateRunRequest(BaseModel):
    scope: Literal["full", "spec_only", "audio_only"] = "audio_only"
    spec: Optional[Dict[str, Any]] = None
    user_intent: Optional[str] = None
    reference_query: Optional[str] = None
    instruction: str = ""
    new_version: bool = True
    auto_approve: bool = False
    pause_after_render: bool = True
    thread_id: Optional[str] = None
    same_thread: bool = True


class SelectLLMRequest(BaseModel):
    provider: Literal["ollama", "gemini", "none"]
    model: str = ""
    ollama_url: Optional[str] = None


class ResumeRunRequest(BaseModel):
    action: Literal["approve", "edit", "rerender", "cancel"] = "approve"
    spec: Optional[Dict[str, Any]] = None


class AssistSpecRequest(BaseModel):
    mood: str = Field(..., min_length=2)
    mode: Literal["create", "remix", "mashup"] = "create"
    category: Optional[str] = None
    reference_query: Optional[str] = None
    current_overrides: Optional[Dict[str, Any]] = None


class AssistLyricsRequest(BaseModel):
    mood: str = Field(..., min_length=2)
    bpm: int = Field(default=148, ge=60, le=220)
    style: str = "shamanic_psy_mantra"
    lang: str = "en"
    voice_type: Literal["male", "female", "duet"] = "male"
    instruction: str = ""
    current_lyrics: str = ""


class RenderVideoRequest(BaseModel):
    mode: str = "psy_vortex"
    vertical: bool = False
    fps: int = Field(default=30, ge=15, le=60)
    duration: Optional[int] = Field(
        default=None, ge=5, le=300, description="Optional video length in seconds (None = full track)"
    )
    cover_path: Optional[str] = None
    version: Optional[int] = None


class RunSummary(BaseModel):
    thread_id: str
    parent_thread_id: Optional[str] = None
    slug: Optional[str] = None
    title: Optional[str] = None
    mode: Optional[str] = None
    status: str = "unknown"
    is_running: bool = False
    awaiting_hitl: bool = False
    pre_score: Optional[float] = None
    post_score: Optional[float] = None


class RunDetail(BaseModel):
    thread_id: str
    status: str
    is_running: bool
    next_nodes: List[str] = Field(default_factory=list)
    interrupts: List[Dict[str, Any]] = Field(default_factory=list)
    state: Dict[str, Any] = Field(default_factory=dict)
    stream_events: List[Dict[str, Any]] = Field(default_factory=list)
    error: Optional[str] = None


class AssistJudgeFixRequest(BaseModel):
    user_intent: str = ""
    category: Optional[str] = None
    spec: Dict[str, Any] = Field(default_factory=dict)
    pre_verdict: Optional[Dict[str, Any]] = None
    post_verdict: Optional[Dict[str, Any]] = None
    audio_metrics: Optional[Dict[str, Any]] = None


class CoverUploadRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=160)
    data_url: str = Field(..., min_length=10, description="Base64 data URL or raw base64 image payload")


class UpdateCoverRequest(BaseModel):
    cover_path: Optional[str] = None
    thumbnail_path: Optional[str] = None
    slug: Optional[str] = None


class SyncJudgeRequest(BaseModel):
    spec: Optional[Dict[str, Any]] = None
    version: Optional[int] = None
    cover_path: Optional[str] = None
    thumbnail_path: Optional[str] = None


class GenerateThumbnailRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=160)
    title: str = Field(..., min_length=1, max_length=120)
    concept: str = Field(default="", max_length=1500)
    style: str = Field(default="", max_length=120)
    subtitle: str = ""
    accent_tag: str = ""
    bpm: Optional[int] = None
    category: str = "gym"
    cover_path: Optional[str] = None
    thread_id: Optional[str] = None
    slug: Optional[str] = None
