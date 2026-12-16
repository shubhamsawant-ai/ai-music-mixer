export type IntakeType = "new_idea" | "youtube_url" | "local_audio" | "hybrid";
export type ReferenceMode =
  | "original_idea"
  | "vibe_reference"
  | "extract_stems"
  | "hybrid_vibe_and_stems";
export type WorkflowIntent = "original" | "remix" | "mashup" | "hybrid";
export type CreationMode = "ai_script" | "instrumental_only" | "attached_lyrics" | "attached_audio";
export type GateStage =
  | "draft"
  | "analyzed"
  | "judged"
  | "ai_updated"
  | "awaiting_approval"
  | "approved"
  | "rendering"
  | "rendered"
  | "released";

export interface ArrangementSection {
  id: string;
  name: string;
  start_sec: number;
  end_sec: number;
  bars: number;
  energy: number;
  mood_note: string;
  lyrics_cue: string;
  locked: boolean;
}

export interface FxNode {
  id: string;
  plugin_id: string;
  label: string;
  params: Record<string, unknown>;
  scope: string;
  enabled: boolean;
  verified: boolean;
  verification_notes: string;
}

export interface DawBus {
  id: string;
  label: string;
  kind: "group" | "aux_return";
  gain_db: number;
  pan: number;
  muted: boolean;
  solo: boolean;
  sidechain_duck_from?: string | null;
  sidechain_duck_db: number;
  fx_chain: FxNode[];
}

export interface SessionLayer {
  id: string;
  label: string;
  kind: "ai_bed" | "vocal_stem" | "instrumental_stem" | "ai_vocal_hook" | "fx_riser";
  source_path?: string | null;
  start_sec: number;
  end_sec?: number | null;
  target_offset_sec: number;
  trim_db?: number;
  phase_invert?: boolean;
  hpf_hz?: number;
  deesser_amount?: number;
  deesser_freq_hz?: number;
  eq_low_db?: number;
  eq_mid_db?: number;
  eq_high_db?: number;
  comp_threshold_db?: number;
  comp_ratio?: number;
  gain_db: number;
  pan: number;
  muted: boolean;
  solo: boolean;
  bus_id?: string;
  sends?: Record<string, number>;
  detected_bpm?: number | null;
  detected_key?: string | null;
  stretch_ratio: number;
  pitch_shift_semitones: number;
  lyrics_snippet: string;
  pulled_lines?: string[];
  fx_chain: FxNode[];
}

export interface IntakeReference {
  intake_type: IntakeType;
  reference_mode: ReferenceMode;
  raw_input: string;
  clean_concept: string;
  youtube_url?: string | null;
  youtube_title?: string | null;
  youtube_author?: string | null;
  yt_dlp_available: boolean;
  available_modes: ReferenceMode[];
  local_audio_paths: string[];
  source_durations_sec?: Record<string, number>;
  extracted_stem_paths: Record<string, string>;
  detected_bpm?: number | null;
  detected_key?: string | null;
  vibe_tags: string[];
  warnings: string[];
}

export interface SessionSpec {
  title: string;
  slug: string;
  workflow_intent: WorkflowIntent;
  creation_mode?: CreationMode;
  style: string;
  language: string;
  master_bpm: number;
  master_key: string;
  target_duration_sec: number;
  duration_locked_to_source?: boolean;
  target_lufs: number;
  voice_type: "male" | "female" | "duet" | "instrumental";
  voice_description: string;
  music_prompt: string;
  emotional_arc_summary: string;
  lyrics_text: string;
  skip_lyrics?: boolean;
  video_mode: string;
  cover_path?: string | null;
  search_query: string;
}

export interface AnalysisReport {
  timestamp: string;
  intake_summary: string;
  detected_bpm?: number | null;
  detected_key?: string | null;
  target_duration_sec: number;
  section_count: number;
  covered_duration_sec: number;
  estimated_syllables_per_bar?: number | null;
  dynamic_contrast_note: string;
  harmonic_status: string;
  findings: string[];
  blocking_issues: string[];
  ready_for_judge: boolean;
}

export interface JudgeCheckItem {
  id: string;
  dimension: string;
  passed: boolean;
  severity: "info" | "warn" | "fix_required";
  message: string;
  suggested_fix: string;
}

export interface JudgeReport {
  timestamp: string;
  score: number;
  passed: boolean;
  emotional_readiness: string;
  checks: JudgeCheckItem[];
  summary: string;
}

export interface AIPatchProposal {
  timestamp: string;
  iteration: number;
  rationale: string;
  changes: Record<string, { before: unknown; after: unknown }>;
  projected_score?: number | null;
  projected_passed?: boolean | null;
  applied: boolean;
}

export interface SessionRevision {
  rev: number;
  created_at: string;
  trigger: string;
  gate_stage: GateStage;
  judge_score?: number | null;
  approved: boolean;
  override_approved: boolean;
  approval_note: string;
  artifacts: Record<string, unknown>;
}

export interface SessionManifest {
  schema_version: number;
  session_id: string;
  base_slug: string;
  gate_stage: GateStage;
  refinement_count: number;
  max_refinements: number;
  intake: IntakeReference;
  spec: SessionSpec;
  sections: ArrangementSection[];
  layers: SessionLayer[];
  buses?: DawBus[];
  master_fx: FxNode[];
  analysis?: AnalysisReport | null;
  judge?: JudgeReport | null;
  ai_patch?: AIPatchProposal | null;
  pending_approval: boolean;
  approved_for_render: boolean;
  override_used: boolean;
  artifacts: Record<string, unknown>;
  seo_report?: Record<string, unknown> | null;
  metadata_record?: Record<string, unknown> | null;
  revisions: SessionRevision[];
  created_at: string;
  updated_at: string;
}

export interface FxParamSchema {
  name: string;
  label: string;
  param_type: "float" | "int" | "choice" | "bool";
  default: number | string | boolean;
  min_val?: number | null;
  max_val?: number | null;
  step?: number | null;
  unit: string;
  choices: string[];
}

export interface FxPluginSpec {
  id: string;
  label: string;
  category: string;
  description: string;
  keywords: string[];
  params: FxParamSchema[];
}

export interface FxRecipeStep {
  plugin_id: string;
  params: Record<string, unknown>;
}

export interface FxRecipeSpec {
  id: string;
  label: string;
  description: string;
  keywords: string[];
  default_scope: string;
  steps: FxRecipeStep[];
  verified: boolean;
  verification_notes: string;
  is_custom: boolean;
}

export interface FxCatalog {
  plugins: FxPluginSpec[];
  recipes: FxRecipeSpec[];
  scope_syntax: string[];
}

export interface FxVerificationResult {
  verified: boolean;
  peak_db?: number | null;
  rms_db?: number | null;
  dc_offset?: number | null;
  errors: string[];
  warnings: string[];
  summary: string;
}

export interface DirtyStatus {
  has_cached_base: boolean;
  cached_base_wav?: string | null;
  gen_hash: string;
  dsp_hash: string;
  needs_full_generate: boolean;
  needs_dsp_mix: boolean;
  recommended_render_mode: "full_generate" | "incremental_dsp" | "up_to_date";
}

export interface PreviewClipResult {
  session_id: string;
  preview_filename: string;
  audio_url: string;
  window_label: string;
  start_sec: number;
  end_sec: number;
  duration_sec: number;
  elapsed_sec: number;
  waveform_peaks: number[];
}

export interface IntakePreviewResult {
  intake: IntakeReference;
  suggested_spec: {
    title: string;
    slug: string;
    workflow_intent: WorkflowIntent;
    style: string;
    style_label: string;
    language: string;
    language_label: string;
    master_bpm: number;
    master_key: string;
    target_duration_sec: number;
    target_lufs: number;
  };
  layers: SessionLayer[];
}

export type CockpitPageId = "studio" | "arrange" | "vocals" | "release" | "library";
