import { useState } from "react";
import { studioApi } from "../api/client";
import { sessionV2Api } from "../api/sessionV2Client";
import { PermanentDeleteModal } from "../components/shared/PermanentDeleteModal";
import type { FxCatalog, SessionManifest } from "../types/sessionV2";
import type { RunSummary, StudioOptions } from "../types/studio";

interface LibraryRegistriesPageProps {
  options: StudioOptions | null;
  sessions: SessionManifest[];
  runs: RunSummary[];
  fxCatalog: FxCatalog | null;
  activeSessionId: string | null;
  busy: boolean;
  onSelectSession: (sessionId: string) => void;
  onOpenRunInRelease: (threadId: string) => void;
  onPermanentDelete: (threadId: string) => Promise<void>;
  onRegistryUpdated: () => Promise<void>;
  onFxCatalogUpdated: () => Promise<void>;
  notify: (msg: string) => void;
}

export function LibraryRegistriesPage({
  options,
  sessions,
  runs,
  fxCatalog,
  activeSessionId,
  busy,
  onSelectSession,
  onOpenRunInRelease,
  onPermanentDelete,
  onRegistryUpdated,
  onFxCatalogUpdated,
  notify,
}: LibraryRegistriesPageProps) {
  const [tab, setTab] = useState<"history" | "languages_styles" | "fx_recipes">("history");

  // Permanent Delete modal state
  const [deleteTarget, setDeleteTarget] = useState<{
    threadId: string;
    label: string;
    rootSlugs: string[];
    outputPaths: string[];
  } | null>(null);
  const [deleting, setDeleting] = useState(false);

  // Add Language / Style state
  const [newLangLabel, setNewLangLabel] = useState("");
  const [newLangCode, setNewLangCode] = useState("");
  const [newLangSeo, setNewLangSeo] = useState("");
  const [newStyleLabel, setNewStyleLabel] = useState("");
  const [newStyleBpm, setNewStyleBpm] = useState("124");
  const [newStyleLufs, setNewStyleLufs] = useState("-10.0");
  const [newStyleTags, setNewStyleTags] = useState("");
  const [savingReg, setSavingReg] = useState(false);

  // Custom Verified FX Recipe builder state
  const [recipeLabel, setRecipeLabel] = useState("");
  const [recipeScope, setRecipeScope] = useState("full");
  const [recipeKeywords, setRecipeKeywords] = useState("");
  const [step1Plugin, setStep1Plugin] = useState("tape_saturation");
  const [step2Plugin, setStep2Plugin] = useState("hall_reverb");
  const [savingFx, setSavingFx] = useState(false);

  async function openDeleteModal(threadId: string, label: string) {
    try {
      const prev = await sessionV2Api.previewPermanentDelete(threadId);
      setDeleteTarget({
        threadId,
        label,
        rootSlugs: prev.root_slugs,
        outputPaths: prev.output_paths,
      });
    } catch {
      setDeleteTarget({
        threadId,
        label,
        rootSlugs: [],
        outputPaths: [],
      });
    }
  }

  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await onPermanentDelete(deleteTarget.threadId);
      setDeleteTarget(null);
    } finally {
      setDeleting(false);
    }
  }

  async function handleSaveLanguage() {
    if (!newLangLabel.trim()) return;
    setSavingReg(true);
    try {
      const res = await studioApi.upsertLanguage({
        code: newLangCode.trim() || undefined,
        label: newLangLabel.trim(),
        seo_keywords: newLangSeo.trim() || undefined,
      });
      await onRegistryUpdated();
      setNewLangLabel("");
      setNewLangCode("");
      setNewLangSeo("");
      notify(`Saved dynamic language '${res.language.label}' (${res.language.code})`);
    } catch (err) {
      notify(`Language save failed: ${(err as Error).message}`);
    } finally {
      setSavingReg(false);
    }
  }

  async function handleSaveStyle() {
    if (!newStyleLabel.trim()) return;
    setSavingReg(true);
    try {
      const res = await studioApi.upsertStyle({
        label: newStyleLabel.trim(),
        default_bpm: Number(newStyleBpm) || 124,
        target_lufs: Number(newStyleLufs) || -10.0,
        acestep_tags: newStyleTags.trim() || undefined,
        modes: ["create", "remix", "mashup"],
      });
      await onRegistryUpdated();
      setNewStyleLabel("");
      setNewStyleTags("");
      notify(`Saved dynamic style '${res.style.label}' (${res.style.id})`);
    } catch (err) {
      notify(`Style save failed: ${(err as Error).message}`);
    } finally {
      setSavingReg(false);
    }
  }

  async function handleSaveRecipe() {
    if (!recipeLabel.trim()) return;
    setSavingFx(true);
    try {
      const steps = [
        { plugin_id: step1Plugin, params: {} },
        ...(step2Plugin && step2Plugin !== "none" ? [{ plugin_id: step2Plugin, params: {} }] : []),
      ];
      const res = await sessionV2Api.upsertFxRecipe({
        label: recipeLabel.trim(),
        default_scope: recipeScope,
        keywords: recipeKeywords.trim() || undefined,
        steps,
      });
      await onFxCatalogUpdated();
      setRecipeLabel("");
      setRecipeKeywords("");
      notify(`Verified & saved custom FX recipe '${res.recipe.label}' (${res.verification.summary})`);
    } catch (err) {
      notify(`FX Recipe verification failed: ${(err as Error).message}`);
    } finally {
      setSavingFx(false);
    }
  }

  return (
    <div className="v2-page">
      <div className="btn-row" style={{ flexWrap: "wrap" }}>
        <button type="button" className={tab === "history" ? "primary" : ""} onClick={() => setTab("history")}>
          📂 Projects &amp; History ({sessions.length} Sessions · {runs.length} Runs)
        </button>
        <button
          type="button"
          className={tab === "languages_styles" ? "primary" : ""}
          onClick={() => setTab("languages_styles")}
        >
          🌐 Dynamic Languages &amp; Styles ({options?.languages_catalog?.length || 17} /{" "}
          {options?.styles_catalog?.length || 12})
        </button>
        <button
          type="button"
          className={tab === "fx_recipes" ? "primary" : ""}
          onClick={() => setTab("fx_recipes")}
        >
          🎛 Verified FX Recipes ({fxCatalog?.recipes.length || 0} Recipes · {fxCatalog?.plugins.length || 0} Plugins)
        </button>
      </div>

      {tab === "history" && (
        <>
          <div className="card">
            <h3>
              <span>Studio v2 Sessions (Single Source of Truth: session.json)</span>
              <span className="ver-count-pill">{sessions.length}</span>
            </h3>
            {sessions.length === 0 ? (
              <div style={{ fontSize: 12, color: "var(--muted)" }}>No Studio v2 sessions created yet.</div>
            ) : (
              <div style={{ display: "grid", gap: 8 }}>
                {sessions.map((s) => (
                  <div
                    key={s.session_id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 10,
                      padding: 10,
                      borderRadius: 8,
                      border:
                        s.session_id === activeSessionId
                          ? "1px solid #38bdf8"
                          : "1px solid var(--border)",
                      background: "#0a101d",
                      flexWrap: "wrap",
                    }}
                  >
                    <div>
                      <strong style={{ fontSize: 13 }}>{s.spec.title}</strong>{" "}
                      <span className="ver-count-pill">{s.gate_stage.toUpperCase()}</span>
                      <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>
                        {s.spec.style} · {s.spec.language} · {Math.round(s.spec.master_bpm)} BPM · {s.spec.master_key} ·{" "}
                        {s.spec.target_duration_sec}s · Judge {s.judge?.score ?? "—"}/10 · {s.master_fx.length} Master FX
                      </div>
                    </div>
                    <div className="btn-row">
                      <button type="button" className="primary" onClick={() => onSelectSession(s.session_id)}>
                        Open Session
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        style={{ color: "#fca5a5", borderColor: "rgba(239,68,68,0.45)" }}
                        onClick={() => void openDeleteModal(`disk_${s.base_slug}`, s.spec.title)}
                      >
                        🗑 Permanent Delete
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card">
            <h3>
              <span>Classic Runs &amp; Disk History (Runs &amp; Release Archive)</span>
              <span className="ver-count-pill">{runs.length}</span>
            </h3>
            {runs.length === 0 ? (
              <div style={{ fontSize: 12, color: "var(--muted)" }}>No classic runs found.</div>
            ) : (
              <div style={{ display: "grid", gap: 8 }}>
                {runs.map((r) => (
                  <div
                    key={r.thread_id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 10,
                      padding: 10,
                      borderRadius: 8,
                      border: "1px solid var(--border)",
                      background: "#0a101d",
                      flexWrap: "wrap",
                    }}
                  >
                    <div>
                      <strong style={{ fontSize: 13 }}>{r.title || r.slug || r.thread_id}</strong>{" "}
                      <span className="ver-count-pill">{String(r.status || "").toUpperCase()}</span>
                      <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>
                        ID: <code>{r.thread_id}</code>
                      </div>
                    </div>
                    <div className="btn-row">
                      <button type="button" onClick={() => onOpenRunInRelease(r.thread_id)}>
                        🚀 Open in Release Desk
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        style={{ color: "#fca5a5", borderColor: "rgba(239,68,68,0.45)" }}
                        onClick={() => void openDeleteModal(r.thread_id, r.title || r.slug || r.thread_id)}
                      >
                        🗑 Permanent Delete (All Versions)
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {tab === "languages_styles" && (
        <div className="grid-2">
          <div className="card">
            <h3>Add Dynamic Language ({options?.languages_catalog?.length || 17} loaded)</h3>
            <div className="field">
              <label>Language Name</label>
              <input value={newLangLabel} onChange={(e) => setNewLangLabel(e.target.value)} placeholder="e.g. Bhojpuri" />
            </div>
            <div className="field">
              <label>Code (optional)</label>
              <input value={newLangCode} onChange={(e) => setNewLangCode(e.target.value)} placeholder="e.g. bho" />
            </div>
            <div className="field">
              <label>YouTube SEO Keywords</label>
              <input value={newLangSeo} onChange={(e) => setNewLangSeo(e.target.value)} placeholder="bhojpuri dj remix, bass mix" />
            </div>
            <button type="button" className="primary" disabled={savingReg} onClick={() => void handleSaveLanguage()}>
              + Save Dynamic Language
            </button>
            <div className="v2-chip-row" style={{ marginTop: 12 }}>
              {(options?.languages_catalog || []).map((l) => (
                <span key={l.code} className="v2-chip">
                  {l.label} ({l.code})
                </span>
              ))}
            </div>
          </div>

          <div className="card">
            <h3>Add Dynamic Music Style ({options?.styles_catalog?.length || 12} loaded)</h3>
            <div className="field">
              <label>Style Name</label>
              <input value={newStyleLabel} onChange={(e) => setNewStyleLabel(e.target.value)} placeholder="e.g. Garba Bass House" />
            </div>
            <div className="grid-2">
              <div className="field">
                <label>Default BPM</label>
                <input value={newStyleBpm} onChange={(e) => setNewStyleBpm(e.target.value)} />
              </div>
              <div className="field">
                <label>Target LUFS</label>
                <input value={newStyleLufs} onChange={(e) => setNewStyleLufs(e.target.value)} />
              </div>
            </div>
            <div className="field">
              <label>ACE-Step / Mix Sound Palette</label>
              <input value={newStyleTags} onChange={(e) => setNewStyleTags(e.target.value)} placeholder="dholak groove, bass house sub, vocal pocket" />
            </div>
            <button type="button" className="primary" disabled={savingReg} onClick={() => void handleSaveStyle()}>
              + Save Dynamic Style
            </button>
            <div className="v2-chip-row" style={{ marginTop: 12 }}>
              {(options?.styles_catalog || []).map((s) => (
                <span key={s.id} className="v2-chip">
                  {s.label} ({s.default_bpm} BPM)
                </span>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === "fx_recipes" && (
        <div className="grid-2">
          <div className="card">
            <h3>Create &amp; Verify Custom FX Recipe (`fx_registry.json`)</h3>
            <div className="field">
              <label>Recipe Name</label>
              <input
                value={recipeLabel}
                onChange={(e) => setRecipeLabel(e.target.value)}
                placeholder="e.g. Monsoon Shimmer Drop"
              />
            </div>
            <div className="field">
              <label>Step 1 Atomic Plugin</label>
              <select value={step1Plugin} onChange={(e) => setStep1Plugin(e.target.value)}>
                {(fxCatalog?.plugins || []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>Step 2 Atomic Plugin (optional)</label>
              <select value={step2Plugin} onChange={(e) => setStep2Plugin(e.target.value)}>
                <option value="none">(Single-step recipe)</option>
                {(fxCatalog?.plugins || []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="grid-2">
              <div className="field">
                <label>Default Scope</label>
                <select value={recipeScope} onChange={(e) => setRecipeScope(e.target.value)}>
                  <option value="full">Full Track</option>
                  <option value="section:intro">section:intro</option>
                  <option value="section:pre_drop">section:pre_drop</option>
                  <option value="section:drop_1">section:drop_1</option>
                  <option value="section:breakdown">section:breakdown</option>
                </select>
              </div>
              <div className="field">
                <label>Director Keywords</label>
                <input
                  value={recipeKeywords}
                  onChange={(e) => setRecipeKeywords(e.target.value)}
                  placeholder="monsoon shimmer, rainy drop"
                />
              </div>
            </div>
            <button type="button" className="primary" disabled={savingFx} onClick={() => void handleSaveRecipe()}>
              {savingFx ? "Verifying DSP..." : "✓ Verify DSP Safety & Save Recipe"}
            </button>
          </div>

          <div className="card">
            <h3>Verified FX Recipes ({fxCatalog?.recipes.length || 0})</h3>
            <div style={{ display: "grid", gap: 8 }}>
              {(fxCatalog?.recipes || []).map((r) => (
                <div
                  key={r.id}
                  style={{
                    padding: 8,
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "#0a101d",
                    fontSize: 12,
                  }}
                >
                  <strong style={{ color: "#6ee7b7" }}>✓ {r.label}</strong>{" "}
                  <span style={{ fontSize: 10, color: "#7dd3fc" }}>[{r.default_scope}]</span>
                  <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>{r.description}</div>
                  <div style={{ fontSize: 10, color: "#94a3b8", marginTop: 2 }}>
                    Chain: {r.steps.map((st) => st.plugin_id).join(" → ")}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      <PermanentDeleteModal
        open={Boolean(deleteTarget)}
        targetLabel={deleteTarget?.label || ""}
        rootSlugs={deleteTarget?.rootSlugs || []}
        outputPaths={deleteTarget?.outputPaths || []}
        busy={deleting}
        onConfirm={confirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
