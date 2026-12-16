export type WorkflowMode = "create" | "remix" | "mashup";
export type RegenScope = "full" | "spec_only" | "audio_only";

export interface TrackSpec {
  mode: WorkflowMode;
  slug: string;
  title: string;
  style: string;
  bpm: number;
  duration: number;
  key: string;
  target_lufs: number;
  steps?: number;
  bitrate?: string;
  lang: string;
  voice_type: "male" | "female" | "duet";
  voice: string;
  prompt: string;
  lyrics_text: string;
  video_mode: string;
  vertical?: boolean;
  fps?: number;
  cover_path?: string | null;
  thumbnail_path?: string | null;
  version?: number;
  input_audio_path?: string | null;
}

export interface VersionEntry {
  version: number;
  label: string;
  folder_name?: string;
  base_slug: string;
  track_dir: string;
  master_wav: string;
  raw_wav: string;
  mp3: string;
  video_mp4: string;
  master_url?: string;
  raw_url?: string;
  mp3_url?: string;
  video_url?: string;
  score?: number;
  passed?: boolean;
  detected_bpm?: number;
  rms_db?: number;
  issues?: string[];
}

export interface LibraryTrack {
  base_slug: string;
  version_count: number;
  latest_version: number;
  latest_mtime: number;
  versions: VersionEntry[];
}

export interface AudioMetrics {
  duration_sec?: number;
  detected_bpm?: number;
  bpm_delta?: number;
  onset_density_per_sec?: number;
  sub_bass_ratio?: number;
  vocal_mid_ratio?: number;
  high_air_ratio?: number;
  rms_db?: number;
  crest_factor_db?: number;
  max_silence_gap_sec?: number;
}

export interface JudgeVerdict {
  stage: "pre_render" | "post_render";
  passed: boolean;
  score: number;
  issues: string[];
  fix_instructions: string;
}

export interface FixSuggestion {
  id: string;
  label: string;
  reason: string;
  recommended_action?: string;
  patch: Partial<TrackSpec>;
}

export interface JudgeAiPlan {
  source: string;
  category: string;
  category_label: string;
  relatability_summary: string;
  script_template?: string;
  suggested_lyrics?: string;
  fix_suggestions: FixSuggestion[];
  build_steps: Array<{
    step: number;
    section: string;
    goal: string;
    music_cue: string;
    script_cue: string;
  }>;
}

export interface SeoScoreBreakdown {
  title_score: number;
  keyword_score: number;
  description_score: number;
  tags_score: number;
  packaging_score: number;
  total_score: number;
  grade: "A+" | "A" | "B" | "C" | "D";
  tag_char_count: number;
  issues: string[];
  recommendations: string[];
}

export interface YouTubeSeoKit {
  version?: number;
  base_slug?: string;
  search_query?: string;
  keywords_used?: string[];
  title?: string;
  alternate_titles?: string[];
  description?: string;
  tags?: string[];
  hashtags?: string[];
  chapters?: string[];
  thumbnail_hook?: string;
  thumbnail_badge?: string;
  source?: string;
  updated_at?: string;
  seo_score?: SeoScoreBreakdown;
}

export interface MusicState {
  thread_id: string;
  parent_thread_id?: string | null;
  base_slug?: string;
  current_version?: number;
  versions?: VersionEntry[];
  user_intent?: string;
  reference_query?: string;
  mode?: WorkflowMode;
  spec?: TrackSpec;
  trend_brief?: {
    query?: string;
    bpm_range?: [number, number];
    cadence_notes?: string;
    dominant_subgenres?: string[];
  };
  pre_verdict?: JudgeVerdict;
  post_verdict?: JudgeVerdict;
  post_suggestions?: FixSuggestion[];
  audio_metrics?: AudioMetrics;
  artifacts?: Record<string, string | number>;
  seo_report?: YouTubeSeoKit;
  seo_by_version?: Record<string, YouTubeSeoKit>;
  spec_retries?: number;
  audio_retries?: number;
  events?: string[];
  status?: string;
}

export interface RunDetail {
  thread_id: string;
  status: string;
  is_running: boolean;
  interrupt?: { type?: string; [key: string]: unknown } | null;
  error?: string | null;
  state: MusicState;
}

export interface RunSummary {
  thread_id: string;
  parent_thread_id?: string | null;
  title: string;
  slug: string;
  status: string;
  mode?: string;
  pre_score?: number | null;
  post_score?: number | null;
}

export interface StudioOptions {
  styles: string[];
  video_modes: string[];
  keys: string[];
  categories: Array<{ id: string; label: string }>;
  languages?: string[];
  languages_catalog?: LanguageSpec[];
  styles_catalog?: StyleSpec[];
  mashup_styles?: string[];
  create_styles?: string[];
  remix_styles?: string[];
}

export interface LlmModelOption {
  id: string;
  label: string;
}

export interface LlmModelsResponse {
  active_provider: string;
  active_model: string;
  ollama: { available: boolean; models: LlmModelOption[] };
  gemini: { available: boolean; models: LlmModelOption[] };
}

export interface MetadataDefaults {
  artist: string;
  album_template: string;
  album_artist: string;
  composer: string;
  publisher: string;
  copyright_template: string;
  default_hashtag: string;
  custom_tags: Record<string, string>;
}

export interface MusicMetadata {
  title: string;
  artist: string;
  album: string;
  album_artist: string;
  genre: string;
  date: string;
  bpm: string;
  initial_key: string;
  composer: string;
  publisher: string;
  copyright: string;
  comment: string;
  keywords: string[];
  hashtags: string[];
  lyrics: string;
  youtube_url: string;
  embed_cover: boolean;
  custom_tags: Record<string, string>;
}

export interface MetadataCheckItem {
  field: string;
  status: "pass" | "warn" | "fail";
  message: string;
}

export interface MetadataReviewReport {
  score: number;
  grade: "A+" | "A" | "B" | "C" | "D";
  verdict: "ready" | "needs_polish" | "missing_critical";
  identity_score: number;
  youtube_alignment_score: number;
  dj_streaming_score: number;
  packaging_score: number;
  formatting_score: number;
  checks: MetadataCheckItem[];
  issues: string[];
  recommendations: string[];
  suggested_patch: Record<string, unknown>;
  llm_notes: string;
  source: "llm+rules" | "rules";
  reviewed_at: string;
}

export interface EmbeddedFileProbe {
  exists: boolean;
  path: string;
  filename?: string;
  ext?: string;
  size_bytes?: number;
  has_embedded_cover?: boolean;
  technical?: {
    format?: string;
    duration_sec?: number;
    bit_rate_kbps?: number | null;
    codec?: string;
    sample_rate_hz?: number | null;
    channels?: number | null;
  };
  tags?: Record<string, string>;
  custom_tags?: Record<string, string>;
}

export interface RunMetadataResponse {
  version: number;
  base_slug: string;
  defaults?: MetadataDefaults;
  metadata: MusicMetadata;
  youtube_optimized?: MusicMetadata;
  embedded_files: Record<string, EmbeddedFileProbe>;
  review: MetadataReviewReport;
  embed_results?: Array<{ kind?: string; path: string; embedded: boolean; cover_embedded?: boolean; error?: string }>;
  updated_at?: string;
}

export interface LanguageSpec {
  code: string;
  label: string;
  acestep_lang: string;
  script_hint: string;
  seo_keywords: string[];
  seo_hashtags: string[];
  is_custom?: boolean;
}

export interface StyleSpec {
  id: string;
  label: string;
  modes: Array<"create" | "remix" | "mashup">;
  bpm_min: number;
  bpm_max: number;
  default_bpm: number;
  target_lufs: number;
  default_video_mode: string;
  vocal_pocket_db: number;
  acestep_tags: string;
  seo_keywords: string[];
  seo_hashtags: string[];
  description: string;
  is_custom?: boolean;
}

export interface VocalLibraryItem {
  id: string;
  label: string;
  filename: string;
  path: string;
  abs_path: string;
  size_bytes: number;
  bpm?: number | null;
  key?: string | null;
  duration_sec?: number | null;
  has_vocal_stem?: boolean;
  has_instrumental_stem?: boolean;
  lyric_lines?: string[];
}

export interface VocalSourceSlot {
  source_path: string;
  label: string;
  role: "lead_vocal" | "hook_vocal" | "harmony_layer" | "backing_bed";
  use_stem: "vocals" | "no_vocals" | "full";
  start_sec: number;
  end_sec: number | null;
  target_offset_sec: number;
  gain_db: number;
  fade_sec: number;
  detected_bpm?: number | null;
  detected_key?: string | null;
  source_duration_sec?: number | null;
  lyrics_snippet: string;
  pulled_lines?: string[];
}

export interface MashupPlanResult {
  title: string;
  style: string;
  style_label: string;
  language: string;
  language_label: string;
  master_bpm: number;
  master_key: string;
  target_lufs: number;
  vocal_pocket_db: number;
  default_video_mode: string;
  duration_applicable?: boolean;
  calculated_duration_sec?: number;
  calculated_duration_label?: string;
  composed_lyrics?: string;
  warnings: string[];
  ready: boolean;
  tracks: Array<{
    index: number;
    label: string;
    source_path: string;
    role: string;
    detected_bpm: number;
    detected_key: string;
    stretch_ratio: number;
    pitch_shift_semitones: number;
    harmonic_compatibility: string;
    has_vocal_stem: boolean;
    has_instrumental_stem: boolean;
  }>;
}
