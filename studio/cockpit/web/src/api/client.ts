import type {
  JudgeAiPlan,
  LibraryTrack,
  RegenScope,
  RunDetail,
  RunSummary,
  StudioOptions,
  TrackSpec,
  VersionEntry,
  MetadataDefaults,
  MetadataReviewReport,
  MusicMetadata,
  RunMetadataResponse,
  LanguageSpec,
  MashupPlanResult,
  StyleSpec,
  VocalLibraryItem,
  VocalSourceSlot,
  YouTubeSeoKit,
} from "../types/studio";

async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      msg = body.detail || body.message || msg;
    } catch {
      // keep HTTP status text
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}


export function getActiveInterruptType(
  detail: RunDetail | null | undefined,
): "spec_review" | "post_render_review" | null {
  if (!detail || detail.status !== "awaiting_hitl") return null;
  const raw = detail as unknown as Record<string, unknown>;
  const candidates: unknown[] = [
    raw.interrupt,
    ...(Array.isArray(raw.interrupts) ? raw.interrupts : []),
    raw.pending_interrupt,
  ];
  for (const item of candidates) {
    if (!item) continue;
    const obj =
      typeof item === "object" && item !== null && "value" in (item as Record<string, unknown>)
        ? ((item as Record<string, unknown>).value as Record<string, unknown>)
        : (item as Record<string, unknown>);
    const tag = String(obj?.type ?? obj?.stage ?? obj?.kind ?? (typeof item === "string" ? item : "")).toLowerCase();
    if (tag.includes("post")) return "post_render_review";
    if (tag.includes("spec") || tag.includes("pre")) return "spec_review";
  }
  const st = detail.state;
  const stStatus = String(st?.status || "").toLowerCase();
  if (
    (st?.post_suggestions && st.post_suggestions.length > 0) ||
    Boolean(st?.post_verdict) ||
    Boolean(st?.artifacts?.master_wav) ||
    stStatus.includes("post") ||
    stStatus === "audio_rendered"
  ) {
    return "post_render_review";
  }
  return "spec_review";
}

export function normalizeCoverName(raw?: string | null): string {
  const val = String(raw || "").trim();
  if (!val) return "";
  if (!val.includes("/") && !val.includes("\\")) return `cover_image/${val}`;
  return val;
}

export function displayCoverName(raw?: string | null): string {
  const val = String(raw || "").trim();
  return val.startsWith("cover_image/") ? val.slice("cover_image/".length) : val;
}

export function coverFileUrl(raw?: string | null, cacheBust?: number): string | null {
  const norm = normalizeCoverName(raw);
  if (!norm) return null;
  const name = norm.startsWith("cover_image/")
    ? norm.slice("cover_image/".length)
    : norm.split("/").pop();
  if (!name) return null;
  const qs = cacheBust ? `?t=${cacheBust}` : "";
  return `/api/covers/${encodeURIComponent(name)}${qs}`;
}

export function outputFileUrl(absOrRelPath?: string | null, cacheBust?: number): string | null {
  const raw = String(absOrRelPath || "").trim();
  if (!raw) return null;
  if (raw.startsWith("/api/")) {
    return cacheBust ? `${raw}${raw.includes("?") ? "&" : "?"}t=${cacheBust}` : raw;
  }
  const idx = raw.lastIndexOf("/output/");
  let rel = idx !== -1 ? raw.slice(idx + "/output/".length) : raw;
  if (rel.startsWith("output/")) rel = rel.slice("output/".length);
  rel = rel.replace(/^\/+/, "");
  if (!rel) return null;
  const qs = cacheBust ? `?t=${cacheBust}` : "";
  return `/api/output-file/${rel.split("/").map(encodeURIComponent).join("/")}${qs}`;
}

export const studioApi = {
  getHealth: () => apiJson<Record<string, unknown>>("/api/health"),
  getOptions: () => apiJson<StudioOptions>("/api/options"),
  getLlmModels: () => apiJson<Record<string, unknown>>("/api/llm/models"),
  selectLlm: (provider: string, model: string) =>
    apiJson("/api/llm/select", { method: "POST", body: JSON.stringify({ provider, model }) }),

  listRuns: () => apiJson<RunSummary[]>("/api/runs"),
  getRun: (threadId: string) => apiJson<RunDetail>(`/api/runs/${encodeURIComponent(threadId)}`),
  deleteRun: (threadId: string, deleteFiles: boolean) =>
    apiJson(`/api/runs/${encodeURIComponent(threadId)}?delete_files=${deleteFiles}`, { method: "DELETE" }),

  listLibraryTracks: () => apiJson<LibraryTrack[]>("/api/library/tracks"),
  deleteTrackVersion: (slug: string, version: number, threadId?: string) => {
    const qs = threadId ? `?thread_id=${encodeURIComponent(threadId)}` : "";
    return apiJson<{ deleted_version: number; base_slug: string; version_count: number }>(
      `/api/tracks/${encodeURIComponent(slug)}/versions/${version}${qs}`,
      { method: "DELETE" },
    );
  },
  getTrackVersions: (slug: string) =>
    apiJson<{ base_slug: string; version_count: number; versions: VersionEntry[] }>(
      `/api/tracks/${encodeURIComponent(slug)}/versions`,
    ),

  createRun: (payload: Record<string, unknown>) =>
    apiJson<RunDetail>("/api/runs", { method: "POST", body: JSON.stringify(payload) }),
  resumeRun: (
    threadId: string,
    action: "approve" | "edit" | "rerender" | "cancel",
    spec?: Partial<TrackSpec>,
  ) =>
    apiJson<RunDetail>(`/api/runs/${encodeURIComponent(threadId)}/resume`, {
      method: "POST",
      body: JSON.stringify({ action, spec }),
    }),
  regenerateRun: (
    threadId: string,
    payload: {
      scope: RegenScope;
      spec: Partial<TrackSpec>;
      instruction?: string;
      new_version?: boolean;
      same_thread?: boolean;
      auto_approve?: boolean;
      pause_after_render?: boolean;
    },
  ) =>
    apiJson<RunDetail>(`/api/runs/${encodeURIComponent(threadId)}/regenerate`, {
      method: "POST",
      body: JSON.stringify({ same_thread: true, ...payload }),
    }),

  finalizeRun: (
    threadId: string,
    payload: {
      spec?: Partial<TrackSpec>;
      version?: number;
      video_mode?: string;
      fps?: number;
      vertical?: boolean;
      duration?: number | null;
      cover_path?: string | null;
      force_video?: boolean;
      generate_seo?: boolean;
      search_query?: string;
    },
  ) =>
    apiJson<RunDetail>(`/api/runs/${encodeURIComponent(threadId)}/finalize`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  generateSeo: (
    threadId: string,
    payload: {
      version?: number;
      search_query?: string;
      category?: string;
      spec?: Partial<TrackSpec>;
      improve_existing?: boolean;
    },
  ) =>
    apiJson<{ seo_report: YouTubeSeoKit; detail: RunDetail }>(
      `/api/runs/${encodeURIComponent(threadId)}/seo/generate`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  getSeo: (threadId: string, version?: number) => {
    const qs = version != null ? `?version=${version}` : "";
    return apiJson<{ version: number; base_slug: string; seo_report: YouTubeSeoKit | null }>(
      `/api/runs/${encodeURIComponent(threadId)}/seo${qs}`,
    );
  },
  upsertLanguage: (payload: {
    code?: string;
    label: string;
    acestep_lang?: string;
    script_hint?: string;
    seo_keywords?: string;
    seo_hashtags?: string;
  }) =>
    apiJson<{ language: LanguageSpec }>("/api/registry/languages", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  upsertStyle: (payload: {
    id?: string;
    label: string;
    modes?: Array<"create" | "remix" | "mashup">;
    bpm_min?: number;
    bpm_max?: number;
    default_bpm?: number;
    target_lufs?: number;
    acestep_tags?: string;
    seo_keywords?: string;
    seo_hashtags?: string;
  }) =>
    apiJson<{ style: StyleSpec }>("/api/registry/styles", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listVocals: (analyze = false) =>
    apiJson<{ vocal_root: string; items: VocalLibraryItem[] }>(
      `/api/vocals${analyze ? "?analyze=true" : ""}`,
    ),
  uploadVocal: (filename: string, data_url: string) =>
    apiJson<{ item: VocalLibraryItem; items: VocalLibraryItem[] }>("/api/vocals/upload", {
      method: "POST",
      body: JSON.stringify({ filename, data_url }),
    }),
  analyzeVocal: (source_path: string, extract_stems = false) =>
    apiJson<{ bpm: number; key: string; duration_sec: number; has_vocal_stem: boolean; has_instrumental_stem: boolean }>(
      "/api/vocals/analyze",
      { method: "POST", body: JSON.stringify({ source_path, extract_stems }) },
    ),
  planMashup: (payload: {
    title: string;
    style: string;
    language: string;
    master_bpm?: number | null;
    master_key?: string | null;
    backing_mode: "source_instrumental" | "none";
    custom_lyrics: string;
    sources: VocalSourceSlot[];
  }) =>
    apiJson<MashupPlanResult>("/api/mashup/plan", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  renderMashup: (payload: {
    title: string;
    slug?: string;
    style: string;
    language: string;
    master_bpm?: number | null;
    master_key?: string | null;
    backing_mode: "source_instrumental" | "none";
    custom_lyrics: string;
    sources: VocalSourceSlot[];
    extract_stems_if_missing?: boolean;
    auto_generate_seo?: boolean;
    auto_embed_metadata?: boolean;
    search_query?: string;
  }) =>
    apiJson<{
      thread_id: string;
      base_slug: string;
      version: number;
      seo_report?: YouTubeSeoKit | null;
    }>("/api/mashup/render", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  permanentDeleteRun: (threadId: string) =>
    apiJson<{
      deleted: boolean;
      thread_id: string;
      root_slugs: string[];
      deleted_thread_ids: string[];
      deleted_output_paths: string[];
      deleted_lyrics_files: string[];
      deleted_checkpoint_rows: number;
      deleted_catalog_rows: number;
    }>(`/api/runs/${encodeURIComponent(threadId)}/permanent`, {
      method: "DELETE",
    }),
  getMetadataDefaults: () => apiJson<MetadataDefaults>("/api/metadata/defaults"),
  saveMetadataDefaults: (payload: Partial<MetadataDefaults>) =>
    apiJson<MetadataDefaults>("/api/metadata/defaults", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getMetadata: (threadId: string, version?: number) => {
    const qs = version != null ? `?version=${version}` : "";
    return apiJson<RunMetadataResponse>(
      `/api/runs/${encodeURIComponent(threadId)}/metadata${qs}`,
    );
  },
  reviewMetadata: (
    threadId: string,
    payload: {
      version?: number;
      metadata: MusicMetadata;
      spec?: Partial<TrackSpec>;
      use_llm?: boolean;
    },
  ) =>
    apiJson<{ version: number; base_slug: string; metadata: MusicMetadata; review: MetadataReviewReport }>(
      `/api/runs/${encodeURIComponent(threadId)}/metadata/review`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  saveMetadata: (
    threadId: string,
    payload: {
      version?: number;
      metadata: MusicMetadata;
      spec?: Partial<TrackSpec>;
      embed_files?: boolean;
    },
  ) =>
    apiJson<RunMetadataResponse>(
      `/api/runs/${encodeURIComponent(threadId)}/metadata/save`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  saveSeo: (
    threadId: string,
    payload: {
      version?: number;
      search_query?: string;
      keywords_used?: string[];
      title: string;
      description: string;
      tags: string[];
      hashtags: string[];
      alternate_titles?: string[];
      chapters?: string[];
      thumbnail_hook?: string;
      thumbnail_badge?: string;
    },
  ) =>
    apiJson<{ seo_report: YouTubeSeoKit; detail: RunDetail }>(
      `/api/runs/${encodeURIComponent(threadId)}/seo/save`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  syncAndJudge: (
    threadId: string,
    payload: {
      spec?: Partial<TrackSpec>;
      version?: number;
      cover_path?: string | null;
      thumbnail_path?: string | null;
    },
  ) =>
    apiJson<RunDetail>(`/api/runs/${encodeURIComponent(threadId)}/sync-judge`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  judgeFixPlan: (payload: Record<string, unknown>) =>
    apiJson<JudgeAiPlan>("/api/assist/judge-fix", { method: "POST", body: JSON.stringify(payload) }),
  suggestSpec: (payload: Record<string, unknown>) =>
    apiJson<{ spec?: Partial<TrackSpec>; hooks?: string[] }>("/api/assist/spec", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  suggestLyrics: (payload: Record<string, unknown>) =>
    apiJson<{ lyrics_text?: string; hooks?: string[] }>("/api/assist/lyrics", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateRunMedia: (
    threadId: string,
    payload: { cover_path?: string | null; thumbnail_path?: string | null; slug?: string | null },
  ) =>
    apiJson<{ cover_path: string | null; thumbnail_path: string | null }>(
      `/api/runs/${encodeURIComponent(threadId)}/cover`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  uploadCover: (filename: string, data_url: string) =>
    apiJson<{ filename: string; path: string; url: string }>("/api/covers/upload", {
      method: "POST",
      body: JSON.stringify({ filename, data_url }),
    }),
  generateThumbnail: (payload: Record<string, unknown>) =>
    apiJson<{
      filename: string;
      path: string;
      url: string;
      width: number;
      height: number;
      creative_prompt?: string;
      prompt_model?: string | null;
      category?: string;
    }>(
      "/api/thumbnail/generate",
      { method: "POST", body: JSON.stringify(payload) },
    ),
  renderVideo: (slug: string, payload: Record<string, unknown>) =>
    apiJson<{ video_mp4?: string }>(`/api/tracks/${encodeURIComponent(slug)}/video`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
