import type { LlmModelsResponse } from "../types/studio";

interface NormalizedModelOption {
  id: string;
  label: string;
}

interface RawProviderEntry {
  id?: string;
  label?: string;
  reachable?: boolean;
  available?: boolean;
  online?: boolean;
  configured?: boolean;
  models?: unknown[];
  catalog?: Array<{ id?: string; label?: string }>;
}

export interface NormalizedLlmStatus {
  llmInfo: LlmModelsResponse;
  activeReachable: boolean;
}

export function extractAceOnline(healthRaw: unknown): boolean {
  if (!healthRaw || typeof healthRaw !== "object") return false;
  const h = healthRaw as Record<string, unknown>;
  return Boolean(
    h.acestep_reachable ??
      h.ace_online ??
      h.acestep_online ??
      h.ace_step_online ??
      h.acestep,
  );
}

function normalizeProviderModels(
  entry: RawProviderEntry | undefined,
  activeModelIfMatch: string,
): NormalizedModelOption[] {
  const catalogLabels = new Map<string, string>();
  if (Array.isArray(entry?.catalog)) {
    for (const item of entry.catalog) {
      if (item && typeof item.id === "string" && item.id.trim()) {
        catalogLabels.set(item.id.trim(), String(item.label || item.id).trim());
      }
    }
  }

  const seen = new Set<string>();
  const out: NormalizedModelOption[] = [];

  const pushModel = (idRaw: string, labelRaw?: string) => {
    const id = idRaw.trim();
    if (!id || seen.has(id)) return;
    seen.add(id);
    out.push({
      id,
      label: (labelRaw && labelRaw.trim()) || catalogLabels.get(id) || id,
    });
  };

  if (Array.isArray(entry?.models)) {
    for (const m of entry.models) {
      if (typeof m === "string") {
        pushModel(m);
      } else if (m && typeof m === "object") {
        const mo = m as { id?: string; name?: string; label?: string };
        const id = String(mo.id || mo.name || "").trim();
        if (id) pushModel(id, mo.label);
      }
    }
  }

  for (const [id, label] of catalogLabels.entries()) {
    pushModel(id, label);
  }

  if (activeModelIfMatch) {
    pushModel(activeModelIfMatch);
  }

  return out;
}

export function extractLlmInfo(
  llmRaw: unknown,
  healthRaw?: unknown,
): NormalizedLlmStatus {
  const raw = (llmRaw && typeof llmRaw === "object" ? llmRaw : {}) as Record<string, unknown>;
  const health = (healthRaw && typeof healthRaw === "object" ? healthRaw : {}) as Record<string, unknown>;

  const activeObj = (raw.active && typeof raw.active === "object" ? raw.active : {}) as Record<string, unknown>;
  const activeProvider = String(
    activeObj.provider ?? raw.active_provider ?? health.llm_provider ?? "none",
  ).trim() || "none";
  const activeModel = String(
    activeObj.model ?? raw.active_model ?? health.llm_model ?? "",
  ).trim();

  const providers = Array.isArray(raw.providers) ? (raw.providers as RawProviderEntry[]) : [];
  const findProvider = (id: string): RawProviderEntry | undefined => {
    const fromArr = providers.find((p) => String(p?.id || "").toLowerCase() === id);
    if (fromArr) return fromArr;
    const direct = raw[id];
    return direct && typeof direct === "object" ? (direct as RawProviderEntry) : undefined;
  };

  const ollamaEntry = findProvider("ollama");
  const geminiEntry = findProvider("gemini");

  const ollamaReachable = Boolean(
    ollamaEntry?.reachable ?? ollamaEntry?.available ?? ollamaEntry?.online ?? false,
  );
  const geminiReachable = Boolean(
    geminiEntry?.reachable ?? geminiEntry?.available ?? geminiEntry?.online ?? false,
  );

  const ollamaModels = normalizeProviderModels(
    ollamaEntry,
    activeProvider === "ollama" ? activeModel : "",
  );
  const geminiModels = normalizeProviderModels(
    geminiEntry,
    activeProvider === "gemini" ? activeModel : "",
  );

  const activeReachable =
    activeProvider === "ollama"
      ? ollamaReachable
      : activeProvider === "gemini"
        ? geminiReachable
        : false;

  const llmInfo = {
    active_provider: activeProvider,
    active_model: activeModel,
    ollama: {
      reachable: ollamaReachable,
      available: ollamaReachable,
      online: ollamaReachable,
      models: ollamaModels,
    },
    gemini: {
      reachable: geminiReachable,
      available: geminiReachable,
      online: geminiReachable,
      models: geminiModels,
    },
  } as unknown as LlmModelsResponse;

  return { llmInfo, activeReachable };
}
