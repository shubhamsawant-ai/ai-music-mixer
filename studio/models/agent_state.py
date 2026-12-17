from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field
from typing_extensions import TypedDict


class TrendBrief(BaseModel):
    """Structured production insights distilled from recent/viral track searches."""

    query: str
    reference_tracks: List[str] = Field(default_factory=list)
    target_bpm_range: Tuple[int, int] = (138, 150)
    dominant_subgenres: List[str] = Field(default_factory=list)
    vocal_cadence_notes: str = ""
    drop_structure_notes: str = ""
    hook_motifs: List[str] = Field(default_factory=list)


class TrackSpec(BaseModel):
    """Validated specification passed into CreateController or RemixController."""

    mode: Literal["create", "remix", "mashup"] = "create"
    slug: str
    title: str
    artist: str = "Momentum"
    album: str = "MFX Releases"
    style: str
    bpm: int = Field(ge=60, le=220)
    key: str
    duration: int = Field(default=135, ge=30, le=300)
    steps: int = Field(default=20, ge=5, le=100)
    target_lufs: float = Field(default=-8.0, ge=-24.0, le=-5.0)
    bitrate: str = "320k"
    lang: str = "en"
    voice_type: Literal["male", "female", "duet"] = "male"
    voice: str = ""
    prompt: str = ""
    lyrics_text: str = ""
    input_audio_path: Optional[str] = None
    cover_path: Optional[str] = None
    thumbnail_path: Optional[str] = None
    version: int = 1
    video_mode: str = "psy_vortex"
    vertical: bool = False
    fps: int = 30


class AudioMetrics(BaseModel):
    """Objective DSP & spectral features extracted from rendered master audio."""

    duration_sec: float
    detected_bpm: float
    bpm_delta: float
    onset_density_per_sec: float
    sub_bass_ratio: float
    vocal_mid_ratio: float
    high_air_ratio: float
    rms_db: float
    crest_factor_db: float
    max_silence_gap_sec: float
    drop_to_verse_sub_contrast: float


class JudgeVerdict(BaseModel):
    """Structured pass/fail evaluation from Pre-Render or Post-Render Judge."""

    stage: Literal["pre_render", "post_render"]
    passed: bool
    score: float = Field(ge=0.0, le=10.0)
    issues: List[str] = Field(default_factory=list)
    fix_instructions: str = ""
    metrics: Dict[str, Any] = Field(default_factory=dict)


class MusicState(TypedDict, total=False):
    """Shared JSON-serializable LangGraph state persisted in SQLite checkpoints."""

    thread_id: str
    parent_thread_id: Optional[str]
    regen_scope: Literal["full", "spec_only", "audio_only"]
    regen_instruction: str
    user_intent: str
    reference_query: str
    mode: Literal["create", "remix", "mashup"]
    input_audio_path: Optional[str]
    auto_approve: bool
    pause_after_render: bool

    trend_brief: Dict[str, Any]
    spec: Dict[str, Any]
    pre_verdict: Dict[str, Any]
    spec_retries: int

    audio_metrics: Dict[str, Any]
    post_verdict: Dict[str, Any]
    post_suggestions: List[Dict[str, Any]]
    audio_retries: int

    base_slug: str
    current_version: int
    versions: List[Dict[str, Any]]
    artifacts: Dict[str, Any]
    seo_report: Dict[str, Any]
    events: List[str]
    status: str
