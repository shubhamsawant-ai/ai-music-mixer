import type {
  ArrangementSection,
  DirtyStatus,
  FxCatalog,
  FxNode,
  FxRecipeSpec,
  FxVerificationResult,
  IntakePreviewResult,
  PreviewClipResult,
  CreationMode,
  DawBus,
  ReferenceMode,
  SessionLayer,
  SessionManifest,
  WorkflowIntent,
} from "../types/sessionV2";

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? String((data as { detail: unknown }).detail ?? "")
        : "";
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return data as T;
}

export interface CreateSessionPayload {
  concept: string;
  youtube_url?: string | null;
  local_audio_paths?: string[];
  reference_mode?: ReferenceMode | null;
  workflow_intent?: WorkflowIntent | null;
  title?: string | null;
  style?: string | null;
  language?: string | null;
  master_bpm?: number | null;
  master_key?: string | null;
  creation_mode?: CreationMode | null;
  target_duration_sec?: number | null;
  pulled_lyric_lines?: Record<string, string[]>;
  target_lufs?: number | null;
  voice_type?: "male" | "female" | "duet" | "instrumental" | null;
  voice_description?: string | null;
  music_prompt?: string | null;
  lyrics_text?: string | null;
  video_mode?: string | null;
  download_youtube_audio?: boolean;
  extract_stems?: boolean;
  skip_lyrics?: boolean;
}

export const sessionV2Api = {
  listSessions: () => reqJson<{ count: number; sessions: SessionManifest[] }>("/api/sessions"),

  previewIntake: (payload: CreateSessionPayload) =>
    reqJson<IntakePreviewResult>("/api/sessions/intake/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  createSession: (payload: CreateSessionPayload) =>
    reqJson<SessionManifest>("/api/sessions", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getSession: (sessionId: string) =>
    reqJson<SessionManifest>(`/api/sessions/${encodeURIComponent(sessionId)}`),

  patchSession: (
    sessionId: string,
    payload: {
      spec_updates?: Record<string, unknown>;
      section_patches?: Array<Partial<ArrangementSection> & { id: string }>;
      layers?: SessionLayer[];
      trigger?: string;
    },
  ) =>
    reqJson<SessionManifest>(`/api/sessions/${encodeURIComponent(sessionId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  directorCommand: (sessionId: string, instruction: string, targetSectionId?: string | null) =>
    reqJson<SessionManifest>(`/api/sessions/${encodeURIComponent(sessionId)}/director`, {
      method: "POST",
      body: JSON.stringify({
        instruction,
        target_section_id: targetSectionId || null,
      }),
    }),

  recheckSession: (sessionId: string) =>
    reqJson<SessionManifest>(`/api/sessions/${encodeURIComponent(sessionId)}/recheck`, {
      method: "POST",
    }),

  approveSession: (
    sessionId: string,
    payload: { apply_ai_patch?: boolean; override?: boolean; note?: string },
  ) =>
    reqJson<SessionManifest>(`/api/sessions/${encodeURIComponent(sessionId)}/approve`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  renderSession: (
    sessionId: string,
    payload: {
      section_id?: string | null;
      start_sec?: number | null;
      end_sec?: number | null;
      stretch_to_target?: boolean;
      force_full_regen?: boolean;
      auto_generate_seo?: boolean;
      auto_embed_metadata?: boolean;
      extract_stems_if_missing?: boolean;
    },
  ) =>
    reqJson<SessionManifest>(`/api/sessions/${encodeURIComponent(sessionId)}/render`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getDirtyStatus: (sessionId: string) =>
    reqJson<DirtyStatus>(`/api/sessions/${encodeURIComponent(sessionId)}/dirty-status`),

  renderPreview: (
    sessionId: string,
    payload: {
      section_id?: string | null;
      start_sec?: number | null;
      end_sec?: number | null;
      max_duration_sec?: number;
    },
  ) =>
    reqJson<PreviewClipResult>(`/api/sessions/${encodeURIComponent(sessionId)}/preview`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getAudioUrl: (
    sessionId: string,
    opts?: { rev?: number | null; preview?: string | null; format?: "wav" | "mp3" },
  ) => {
    const params = new URLSearchParams();
    if (opts?.rev != null) params.set("rev", String(opts.rev));
    if (opts?.preview) params.set("preview", opts.preview);
    if (opts?.format) params.set("format", opts.format);
    const qs = params.toString();
    return `/api/sessions/${encodeURIComponent(sessionId)}/audio${qs ? `?${qs}` : ""}`;
  },

  getFxCatalog: () => reqJson<FxCatalog>("/api/fx/catalog"),

  verifyFx: (payload: {
    plugin_id?: string | null;
    recipe_id?: string | null;
    params?: Record<string, unknown>;
    steps?: Array<{ plugin_id: string; params: Record<string, unknown> }>;
    scope?: string;
    bpm?: number;
  }) =>
    reqJson<FxVerificationResult>("/api/fx/verify", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  upsertFxRecipe: (payload: {
    label: string;
    description?: string;
    keywords?: string;
    default_scope?: string;
    steps: Array<{ plugin_id: string; params: Record<string, unknown> }>;
  }) =>
    reqJson<{ recipe: FxRecipeSpec; verification: FxVerificationResult; catalog: FxCatalog }>(
      "/api/fx/recipes",
      { method: "POST", body: JSON.stringify(payload) },
    ),

  attachFx: (
    sessionId: string,
    payload: {
      target_id?: string;
      plugin_id?: string | null;
      recipe_id?: string | null;
      params?: Record<string, unknown>;
      scope?: string;
      label?: string | null;
    },
  ) =>
    reqJson<{
      session: SessionManifest;
      attached_nodes: FxNode[];
      verification: FxVerificationResult;
    }>(`/api/sessions/${encodeURIComponent(sessionId)}/fx`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateFx: (
    sessionId: string,
    fxId: string,
    payload: {
      params?: Record<string, unknown>;
      scope?: string;
      enabled?: boolean;
      label?: string;
    },
  ) =>
    reqJson<{
      session: SessionManifest;
      node: FxNode;
      verification: FxVerificationResult;
    }>(`/api/sessions/${encodeURIComponent(sessionId)}/fx/${encodeURIComponent(fxId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteFx: (sessionId: string, fxId: string) =>
    reqJson<{ session: SessionManifest; deleted_fx_id: string }>(
      `/api/sessions/${encodeURIComponent(sessionId)}/fx/${encodeURIComponent(fxId)}`,
      { method: "DELETE" },
    ),

  reorderFx: (sessionId: string, targetId: string, orderedIds: string[]) =>
    reqJson<{ session: SessionManifest }>(
      `/api/sessions/${encodeURIComponent(sessionId)}/fx/reorder`,
      {
        method: "POST",
        body: JSON.stringify({ target_id: targetId, ordered_ids: orderedIds }),
      },
    ),

  updateDawChannel: (sessionId: string, layerId: string, patch: Partial<SessionLayer>) =>
    reqJson<SessionManifest>(`/api/sessions/${encodeURIComponent(sessionId)}/daw/channel/${encodeURIComponent(layerId)}`, { method: "PATCH", body: JSON.stringify(patch) }),

  updateDawBus: (sessionId: string, busId: string, patch: Partial<DawBus>) =>
    reqJson<SessionManifest>(`/api/sessions/${encodeURIComponent(sessionId)}/daw/bus/${encodeURIComponent(busId)}`, { method: "PATCH", body: JSON.stringify(patch) }),

  previewPermanentDelete: (threadId: string) =>
    reqJson<{
      thread_id: string;
      root_slugs: string[];
      related_thread_ids: string[];
      output_paths: string[];
      lyrics_files: string[];
    }>(`/api/runs/${encodeURIComponent(threadId)}/permanent-preview`),
};
