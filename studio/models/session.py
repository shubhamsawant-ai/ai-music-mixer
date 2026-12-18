from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

IntakeType = Literal["new_idea", "youtube_url", "local_audio", "hybrid"]
ReferenceMode = Literal[
    "original_idea",
    "vibe_reference",
    "extract_stems",
    "hybrid_vibe_and_stems",
]
WorkflowIntent = Literal["original", "remix", "mashup", "hybrid"]

CreationMode = Literal["ai_script", "instrumental_only", "attached_lyrics", "attached_audio"]
GateStage = Literal[
    "draft",
    "analyzed",
    "judged",
    "ai_updated",
    "awaiting_approval",
    "approved",
    "rendering",
    "rendered",
    "released",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ArrangementSection(BaseModel):
    id: str
    name: str
    start_sec: float = 0.0
    end_sec: float = 24.0
    bars: int = 8
    energy: float = Field(default=0.65, ge=0.0, le=1.0)
    mood_note: str = ""
    lyrics_cue: str = ""
    locked: bool = False


class FxNode(BaseModel):
    id: str
    plugin_id: str
    label: str
    params: Dict[str, Any] = Field(default_factory=dict)
    scope: str = "full"
    enabled: bool = True
    verified: bool = False
    verification_notes: str = ""


class DawBus(BaseModel):
    id: str
    label: str
    kind: Literal["group", "aux_return"] = "group"
    trim_db: float = 0.0
    phase_invert: bool = False
    hpf_hz: float = 80.0
    deesser_amount: float = Field(default=0.0, ge=0.0, le=1.0)
    deesser_freq_hz: float = Field(default=6500.0, ge=3500.0, le=11000.0)
    eq_low_db: float = Field(default=0.0, ge=-12.0, le=12.0)
    eq_mid_db: float = Field(default=0.0, ge=-12.0, le=12.0)
    eq_high_db: float = Field(default=0.0, ge=-12.0, le=12.0)
    comp_threshold_db: float = Field(default=-18.0, ge=-40.0, le=0.0)
    comp_ratio: float = Field(default=2.5, ge=1.0, le=12.0)
    gain_db: float = 0.0
    pan: float = 0.0
    muted: bool = False
    solo: bool = False
    bus_id: str = "bus_instrumental"
    sends: Dict[str, float] = Field(default_factory=lambda: {"aux_reverb": -18.0, "aux_delay": -24.0})
    sidechain_duck_from: Optional[str] = None
    sidechain_duck_db: float = 0.0
    fx_chain: List[FxNode] = Field(default_factory=list)


def default_daw_buses() -> List[DawBus]:
    return [
        DawBus(id="bus_lead_vocal", label="Lead Vocal Bus", kind="group", gain_db=0.0),
        DawBus(
            id="bus_harmony",
            label="Harmony & Ad-Lib Bus",
            kind="group",
            gain_db=-1.0,
            sidechain_duck_from="bus_lead_vocal",
            sidechain_duck_db=2.5,
        ),
        DawBus(
            id="bus_instrumental",
            label="Music / Beat Bus",
            kind="group",
            gain_db=0.0,
            sidechain_duck_from="bus_lead_vocal",
            sidechain_duck_db=3.0,
        ),
        DawBus(id="aux_reverb", label="Aux Return · Hall Reverb", kind="aux_return", gain_db=0.0),
        DawBus(id="aux_delay", label="Aux Return · BPM Delay", kind="aux_return", gain_db=-1.5),
    ]


class SessionLayer(BaseModel):
    id: str
    label: str
    kind: Literal[
        "ai_bed",
        "vocal_stem",
        "instrumental_stem",
        "ai_vocal_hook",
        "fx_riser",
    ] = "ai_bed"
    source_path: Optional[str] = None
    start_sec: float = 0.0
    end_sec: Optional[float] = None
    target_offset_sec: float = 0.0
    trim_db: float = 0.0
    phase_invert: bool = False
    hpf_hz: float = 80.0
    deesser_amount: float = Field(default=0.0, ge=0.0, le=1.0)
    deesser_freq_hz: float = Field(default=6500.0, ge=3500.0, le=11000.0)
    eq_low_db: float = Field(default=0.0, ge=-12.0, le=12.0)
    eq_mid_db: float = Field(default=0.0, ge=-12.0, le=12.0)
    eq_high_db: float = Field(default=0.0, ge=-12.0, le=12.0)
    comp_threshold_db: float = Field(default=-18.0, ge=-40.0, le=0.0)
    comp_ratio: float = Field(default=1.0, ge=1.0, le=12.0)
    gain_db: float = 0.0
    pan: float = 0.0
    muted: bool = False
    solo: bool = False
    bus_id: str = ""
    sends: Dict[str, float] = Field(default_factory=lambda: {"aux_reverb": -18.0, "aux_delay": -24.0})
    detected_bpm: Optional[float] = None
    detected_key: Optional[str] = None
    stretch_ratio: float = 1.0
    pitch_shift_semitones: int = 0
    lyrics_snippet: str = ""
    pulled_lines: List[str] = Field(default_factory=list)
    fx_chain: List[FxNode] = Field(default_factory=list)


class IntakeReference(BaseModel):
    intake_type: IntakeType = "new_idea"
    reference_mode: ReferenceMode = "original_idea"
    raw_input: str = ""
    clean_concept: str = ""
    youtube_url: Optional[str] = None
    youtube_title: Optional[str] = None
    youtube_author: Optional[str] = None
    yt_dlp_available: bool = False
    available_modes: List[ReferenceMode] = Field(default_factory=lambda: ["original_idea"])
    local_audio_paths: List[str] = Field(default_factory=list)
    source_durations_sec: Dict[str, float] = Field(default_factory=dict)
    extracted_stem_paths: Dict[str, str] = Field(default_factory=dict)
    detected_bpm: Optional[float] = None
    detected_key: Optional[str] = None
    vibe_tags: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class SessionSpec(BaseModel):
    title: str
    slug: str
    workflow_intent: WorkflowIntent = "original"
    creation_mode: str = "ai_script"
    style: str = "bollywood_club_mashup"
    language: str = "en"
    master_bpm: float = 124.0
    master_key: str = "A minor"
    target_duration_sec: int = Field(default=180, ge=15, le=600)
    duration_locked_to_source: bool = False
    target_lufs: float = -10.0
    voice_type: Literal["male", "female", "duet", "instrumental"] = "female"
    voice_description: str = ""
    music_prompt: str = ""
    emotional_arc_summary: str = ""
    lyrics_text: str = ""
    skip_lyrics: bool = False
    video_mode: str = "psy_vortex"
    cover_path: Optional[str] = None
    search_query: str = ""


class AnalysisReport(BaseModel):
    timestamp: str = Field(default_factory=utc_now_iso)
    intake_summary: str = ""
    detected_bpm: Optional[float] = None
    detected_key: Optional[str] = None
    target_duration_sec: int = 180
    section_count: int = 0
    covered_duration_sec: float = 0.0
    estimated_syllables_per_bar: Optional[float] = None
    dynamic_contrast_note: str = ""
    harmonic_status: str = "clean"
    findings: List[str] = Field(default_factory=list)
    blocking_issues: List[str] = Field(default_factory=list)
    ready_for_judge: bool = True


class JudgeCheckItem(BaseModel):
    id: str
    dimension: Literal[
        "url_hygiene",
        "prompt_richness",
        "lyrics_prosody",
        "emotional_arc",
        "dynamic_headroom",
        "duration_flow",
        "harmonic_sync",
        "fx_safety",
    ]
    passed: bool
    severity: Literal["info", "warn", "fix_required"] = "info"
    message: str
    suggested_fix: str = ""


class JudgeReport(BaseModel):
    timestamp: str = Field(default_factory=utc_now_iso)
    score: float = 0.0
    passed: bool = False
    emotional_readiness: str = ""
    checks: List[JudgeCheckItem] = Field(default_factory=list)
    summary: str = ""


class AIPatchProposal(BaseModel):
    timestamp: str = Field(default_factory=utc_now_iso)
    iteration: int = 1
    rationale: str = ""
    changes: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    projected_score: Optional[float] = None
    projected_passed: Optional[bool] = None
    applied: bool = False


class SessionRevision(BaseModel):
    rev: int
    created_at: str = Field(default_factory=utc_now_iso)
    trigger: str = "initial_create"
    gate_stage: GateStage = "awaiting_approval"
    judge_score: Optional[float] = None
    approved: bool = False
    override_approved: bool = False
    approval_note: str = ""
    artifacts: Dict[str, Any] = Field(default_factory=dict)


class SessionManifest(BaseModel):
    schema_version: int = 2
    session_id: str
    base_slug: str
    gate_stage: GateStage = "draft"
    refinement_count: int = 0
    max_refinements: int = 2
    intake: IntakeReference = Field(default_factory=IntakeReference)
    spec: SessionSpec
    sections: List[ArrangementSection] = Field(default_factory=list)
    layers: List[SessionLayer] = Field(default_factory=list)
    buses: List[DawBus] = Field(default_factory=default_daw_buses)
    master_fx: List[FxNode] = Field(default_factory=list)
    analysis: Optional[AnalysisReport] = None
    judge: Optional[JudgeReport] = None
    ai_patch: Optional[AIPatchProposal] = None
    pending_approval: bool = True
    approved_for_render: bool = False
    override_used: bool = False
    artifacts: Dict[str, Any] = Field(default_factory=dict)
    seo_report: Optional[Dict[str, Any]] = None
    metadata_record: Optional[Dict[str, Any]] = None
    revisions: List[SessionRevision] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class SessionCreateRequest(BaseModel):
    concept: str = ""
    youtube_url: Optional[str] = None
    local_audio_paths: List[str] = Field(default_factory=list)
    reference_mode: Optional[ReferenceMode] = None
    workflow_intent: Optional[WorkflowIntent] = None
    title: Optional[str] = None
    style: Optional[str] = None
    language: Optional[str] = None
    master_bpm: Optional[float] = None
    master_key: Optional[str] = None
    target_duration_sec: Optional[int] = Field(default=180, ge=15, le=600)
    creation_mode: Optional[str] = None
    pulled_lyric_lines: Dict[str, List[str]] = Field(default_factory=dict)
    target_lufs: Optional[float] = None
    voice_type: Optional[Literal["male", "female", "duet", "instrumental"]] = None
    voice_description: Optional[str] = None
    music_prompt: Optional[str] = None
    lyrics_text: Optional[str] = None
    skip_lyrics: bool = False
    video_mode: Optional[str] = None
    cover_path: Optional[str] = None
    download_youtube_audio: bool = False
    extract_stems: bool = False
    allow_network: bool = True


class SectionPatchItem(BaseModel):
    id: str
    name: Optional[str] = None
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None
    bars: Optional[int] = None
    energy: Optional[float] = None
    mood_note: Optional[str] = None
    lyrics_cue: Optional[str] = None
    locked: Optional[bool] = None


class SessionPatchRequest(BaseModel):
    spec_updates: Dict[str, Any] = Field(default_factory=dict)
    section_patches: List[SectionPatchItem] = Field(default_factory=list)
    layers: Optional[List[SessionLayer]] = None
    buses: Optional[List[DawBus]] = None
    trigger: str = "manual_edit"


class DirectorCommandRequest(BaseModel):
    instruction: str
    target_section_id: Optional[str] = None


class SessionApprovalRequest(BaseModel):
    apply_ai_patch: bool = True
    override: bool = False
    note: str = ""


class SessionRenderRequest(BaseModel):
    section_id: Optional[str] = None
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None
    stretch_to_target: bool = True
    force_full_regen: bool = False
    auto_generate_seo: bool = True
    auto_embed_metadata: bool = True
    extract_stems_if_missing: bool = False


class SessionPreviewRequest(BaseModel):
    section_id: Optional[str] = None
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None
    max_duration_sec: float = Field(default=20.0, ge=2.0, le=60.0)
