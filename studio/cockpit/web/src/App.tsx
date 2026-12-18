import { useCallback, useEffect, useState } from "react";
import { studioApi } from "./api/client";
import { sessionV2Api, type CreateSessionPayload } from "./api/sessionV2Client";
import { HeaderBar } from "./components/HeaderBar";
import { AudioAuditionDock } from "./components/shared/AudioAuditionDock";
import { ArrangeFxPage } from "./pages/ArrangeFxPage";
import { LibraryRegistriesPage } from "./pages/LibraryRegistriesPage";
import { ReleaseDeskPage } from "./pages/ReleaseDeskPage";
import { StudioCommandPage } from "./pages/StudioCommandPage";
import { VocalsMashupPage } from "./pages/VocalsMashupPage";
import "./styles/studioV2.css";
import { extractAceOnline, extractLlmInfo } from "./utils/statusNormalizer";
import type {
  ArrangementSection,
  CockpitPageId,
  DawBus,
  DirtyStatus,
  FxCatalog,
  PreviewClipResult,
  SessionLayer,
  SessionManifest,
} from "./types/sessionV2";
import type {
  LibraryTrack,
  LlmModelsResponse,
  RunSummary,
  StudioOptions,
  VocalLibraryItem,
} from "./types/studio";

const VALID_PAGES: CockpitPageId[] = ["studio", "arrange", "vocals", "release", "library"];

function readPageFromHash(): CockpitPageId {
  const raw = window.location.hash.replace(/^#\/?/, "").trim().toLowerCase() as CockpitPageId;
  return VALID_PAGES.includes(raw) ? raw : "studio";
}

export function App() {
  const [page, setPage] = useState<CockpitPageId>(() => readPageFromHash());
  const [aceOnline, setAceOnline] = useState(false);
  const [llmInfo, setLlmInfo] = useState<LlmModelsResponse | null>(null);
  const [llmReachable, setLlmReachable] = useState(false);
  const [options, setOptions] = useState<StudioOptions | null>(null);
  const [fxCatalog, setFxCatalog] = useState<FxCatalog | null>(null);
  const [sessions, setSessions] = useState<SessionManifest[]>([]);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [libraryTracks, setLibraryTracks] = useState<LibraryTrack[]>([]);
  const [vocals, setVocals] = useState<VocalLibraryItem[]>([]);

  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [activeSession, setActiveSession] = useState<SessionManifest | null>(null);
  const [dirtyStatus, setDirtyStatus] = useState<DirtyStatus | null>(null);
  const [selectedSectionId, setSelectedSectionId] = useState<string | null>(null);
  const [releaseThreadId, setReleaseThreadId] = useState<string | null>(null);

  // Bottom AudioAuditionDock state
  const [activeRev, setActiveRev] = useState<number | null>(null);
  const [activePreview, setActivePreview] = useState<PreviewClipResult | null>(null);

  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const notify = useCallback((msg: string) => {
    setToast(msg);
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 5000);
    return () => window.clearTimeout(t);
  }, [toast]);

  const navigate = useCallback((next: CockpitPageId) => {
    setPage(next);
    window.location.hash = `#/${next}`;
  }, []);

  useEffect(() => {
    const onHash = () => setPage(readPageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const refreshDirtyStatus = useCallback(async (sessionId: string | null) => {
    if (!sessionId) {
      setDirtyStatus(null);
      return;
    }
    try {
      const ds = await sessionV2Api.getDirtyStatus(sessionId);
      setDirtyStatus(ds);
    } catch {
      setDirtyStatus(null);
    }
  }, []);

  const syncSessionIntoState = useCallback(
    async (manifest: SessionManifest) => {
      setActiveSessionId(manifest.session_id);
      setActiveSession(manifest);
      setSessions((prev) => {
        const rest = prev.filter((s) => s.session_id !== manifest.session_id);
        return [manifest, ...rest];
      });
      if (manifest.sections.length > 0) {
        setSelectedSectionId((cur) =>
          cur && manifest.sections.some((s) => s.id === cur) ? cur : manifest.sections[0].id,
        );
      }
      await refreshDirtyStatus(manifest.session_id);
    },
    [refreshDirtyStatus],
  );

  const refreshVocals = useCallback(async () => {
    try {
      const res = await studioApi.listVocals(false);
      setVocals(res.items || []);
    } catch {
      // ignore if vocal/ is empty
    }
  }, []);

  const refreshFxCatalog = useCallback(async () => {
    try {
      const cat = await sessionV2Api.getFxCatalog();
      setFxCatalog(cat);
    } catch {
      // ignore
    }
  }, []);

  const loadBootstrap = useCallback(async () => {
    try {
      const [hRaw, opts, llm, rRaw, lRaw, sessRes, fxRes, vocRes] = await Promise.all([
        studioApi.getHealth().catch(() => null),
        studioApi.getOptions().catch(() => null),
        studioApi.getLlmModels().catch(() => null),
        studioApi.listRuns().catch(() => []),
        studioApi.listLibraryTracks().catch(() => []),
        sessionV2Api.listSessions().catch(() => ({ count: 0, sessions: [] })),
        sessionV2Api.getFxCatalog().catch(() => null),
        studioApi.listVocals(false).catch(() => ({ vocal_root: "vocal", items: [] })),
      ]);

      setAceOnline(extractAceOnline(hRaw));
      if (opts) setOptions(opts);
      const normLlm = extractLlmInfo(llm, hRaw);
      setLlmInfo(normLlm.llmInfo);
      setLlmReachable(normLlm.activeReachable);

      const rList: RunSummary[] = Array.isArray(rRaw)
        ? (rRaw as RunSummary[])
        : (((rRaw as unknown as Record<string, unknown>)?.runs as RunSummary[]) || []);
      setRuns(rList);

      const lList: LibraryTrack[] = Array.isArray(lRaw)
        ? (lRaw as LibraryTrack[])
        : (((lRaw as unknown as Record<string, unknown>)?.tracks as LibraryTrack[]) || []);
      setLibraryTracks(lList);

      setVocals(vocRes.items || []);
      if (fxRes) setFxCatalog(fxRes);

      const sList = sessRes.sessions || [];
      setSessions(sList);

      setActiveSessionId((curId) => {
        const chosen = sList.find((s) => s.session_id === curId) || sList[0] || null;
        setActiveSession(chosen);
        if (chosen) {
          void refreshDirtyStatus(chosen.session_id);
          if (chosen.sections.length > 0) {
            setSelectedSectionId((secCur) =>
              secCur && chosen.sections.some((s) => s.id === secCur) ? secCur : chosen.sections[0].id,
            );
          }
        }
        return chosen ? chosen.session_id : null;
      });
    } catch (err) {
      notify(`Refresh failed: ${(err as Error).message}`);
    }
  }, [notify, refreshDirtyStatus]);

  useEffect(() => {
    void loadBootstrap();
  }, [loadBootstrap]);

  async function handleSelectLlm(provider: string, model: string) {
    try {
      await studioApi.selectLlm(provider, model);
      const [hRaw, llmRaw] = await Promise.all([
        studioApi.getHealth().catch(() => null),
        studioApi.getLlmModels().catch(() => null),
      ]);
      setAceOnline(extractAceOnline(hRaw));
      const normLlm = extractLlmInfo(llmRaw, hRaw);
      setLlmInfo(normLlm.llmInfo);
      setLlmReachable(normLlm.activeReachable);
      notify(
        `Switched LLM to ${provider}${model ? ` / ${model}` : ""}${
          provider !== "none" && !normLlm.activeReachable ? " (unreachable)" : ""
        }`,
      );
    } catch (err) {
      notify(`LLM switch failed: ${(err as Error).message}`);
    }
  }

  async function handleCreateSession(payload: CreateSessionPayload) {
    setBusy(true);
    try {
      const created = await sessionV2Api.createSession(payload);
      setActiveRev(null);
      setActivePreview(null);
      await syncSessionIntoState(created);
      notify(
        `Session '${created.spec.title}' analyzed & judged (${created.judge?.score ?? "—"}/10). Review & approve to render.`,
      );
    } catch (err) {
      notify(`Create session failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleDirectorCommand(instruction: string, targetSectionId?: string | null) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const updated = await sessionV2Api.directorCommand(activeSessionId, instruction, targetSectionId);
      await syncSessionIntoState(updated);
      notify(`Director update analyzed (Judge ${updated.judge?.score ?? "—"}/10). Approve to apply.`);
    } catch (err) {
      notify(`Director command failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handlePatchSpec(specUpdates: Record<string, unknown>) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const updated = await sessionV2Api.patchSession(activeSessionId, {
        spec_updates: specUpdates,
        trigger: "manual_spec_edit",
      });
      await syncSessionIntoState(updated);
      notify(`Manual edits analyzed & judged (${updated.judge?.score ?? "—"}/10).`);
    } catch (err) {
      notify(`Spec update failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateSection(patch: Partial<ArrangementSection> & { id: string }) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const updated = await sessionV2Api.patchSession(activeSessionId, {
        section_patches: [patch],
        trigger: `section_edit:${patch.id}`,
      });
      await syncSessionIntoState(updated);
      notify(`Timeframe '${patch.id}' updated & re-judged (${updated.judge?.score ?? "—"}/10).`);
    } catch (err) {
      notify(`Section update failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateLayer(layerId: string, patch: Partial<SessionLayer>) {
    if (!activeSession) return;
    setBusy(true);
    try {
      const updated = await sessionV2Api.updateDawChannel(activeSession.session_id, layerId, patch);
      await syncSessionIntoState(updated);
      notify(`Updated layer '${layerId}' and synced session.`);
    } catch (err) {
      notify(`Layer update failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateBus(busId: string, patch: Partial<DawBus>) {
    if (!activeSession) return;
    setBusy(true);
    try {
      const updated = await sessionV2Api.updateDawBus(activeSession.session_id, busId, patch);
      await syncSessionIntoState(updated);
      notify(`Updated bus '${busId}' and synced session.`);
    } catch (err) {
      notify(`Bus update failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleAttachFx(payload: {
    target_id: string;
    plugin_id?: string;
    recipe_id?: string;
    params?: Record<string, unknown>;
    scope: string;
  }) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const res = await sessionV2Api.attachFx(activeSessionId, payload);
      await syncSessionIntoState(res.session);
      notify(`Verified & attached ${res.attached_nodes.length} FX node(s) (${res.verification.summary})`);
    } catch (err) {
      notify(`FX verification rejected: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateFx(
    fxId: string,
    payload: { params?: Record<string, unknown>; scope?: string; enabled?: boolean },
  ) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const res = await sessionV2Api.updateFx(activeSessionId, fxId, payload);
      await syncSessionIntoState(res.session);
      notify(`Verified FX update (${res.verification.summary})`);
    } catch (err) {
      notify(`FX update rejected: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteFx(fxId: string) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const res = await sessionV2Api.deleteFx(activeSessionId, fxId);
      await syncSessionIntoState(res.session);
      notify("Removed FX pill and re-analyzed session.");
    } catch (err) {
      notify(`Remove FX failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleReorderFx(targetId: string, orderedIds: string[]) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const res = await sessionV2Api.reorderFx(activeSessionId, targetId, orderedIds);
      await syncSessionIntoState(res.session);
      notify("Reordered FX signal chain.");
    } catch (err) {
      notify(`Reorder FX failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleRecheck() {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const updated = await sessionV2Api.recheckSession(activeSessionId);
      await syncSessionIntoState(updated);
      notify(`Re-analyzed & judged (${updated.judge?.score ?? "—"}/10).`);
    } catch (err) {
      notify(`Recheck failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove(opts: { apply_ai_patch: boolean; override: boolean; note: string }) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const approved = await sessionV2Api.approveSession(activeSessionId, opts);
      await syncSessionIntoState(approved);
      notify(
        approved.override_used
          ? "Approved with operator override — ready to start Creation / Mix!"
          : "Approved cleanly — ready to start Creation / Mix!",
      );
    } catch (err) {
      notify(`Approval blocked: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleRender(opts: { section_id?: string | null; force_full_regen?: boolean }) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      notify(
        opts.section_id
          ? `Patch-rendering timeframe '${opts.section_id}'...`
          : "Starting approved creation / incremental DSP mixdown...",
      );
      const rendered = await sessionV2Api.renderSession(activeSessionId, {
        section_id: opts.section_id || null,
        stretch_to_target: true,
        force_full_regen: Boolean(opts.force_full_regen),
        auto_generate_seo: true,
        auto_embed_metadata: true,
      });
      setActivePreview(null);
      setActiveRev(null);
      await syncSessionIntoState(rendered);
      setReleaseThreadId(`disk_${rendered.base_slug}`);
      await loadBootstrap();
      notify(
        `Rendered v${String(rendered.artifacts?.version ?? 1)} (${String(rendered.artifacts?.render_mode ?? "done")}) in ${String(rendered.artifacts?.elapsed_sec ?? "—")}s!`,
      );
    } catch (err) {
      notify(`Render failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handlePreviewSection(sectionId: string) {
    if (!activeSessionId) return;
    setBusy(true);
    try {
      const clip = await sessionV2Api.renderPreview(activeSessionId, {
        section_id: sectionId,
        max_duration_sec: 20,
      });
      setActivePreview(clip);
      notify(`Preview ready for '${sectionId}' (${clip.duration_sec}s in ${clip.elapsed_sec}s) — playing in dock below.`);
    } catch (err) {
      notify(`Preview failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handlePermanentDelete(threadId: string) {
    setBusy(true);
    try {
      const res = await studioApi.permanentDeleteRun(threadId);
      if (activeSession && res.root_slugs.includes(activeSession.base_slug)) {
        setActiveSession(null);
        setActiveSessionId(null);
        setDirtyStatus(null);
        setActivePreview(null);
      }
      if (releaseThreadId && res.deleted_thread_ids.includes(releaseThreadId)) {
        setReleaseThreadId(null);
      }
      await loadBootstrap();
      notify(
        `Permanently deleted ${res.deleted_thread_ids.length} run(s) & ${res.deleted_output_paths.length} version path(s).`,
      );
    } catch (err) {
      notify(`Permanent delete failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  const navItems: Array<{ id: CockpitPageId; label: string; badge?: string }> = [
    { id: "studio", label: "✨ Studio & Gate" },
    {
      id: "arrange",
      label: "🎚 Arrange & FX",
      badge: activeSession ? String(activeSession.master_fx.length) : undefined,
    },
    {
      id: "vocals",
      label: "🎙 Vocals & Mashup",
      badge: vocals.length ? String(vocals.length) : undefined,
    },
    { id: "release", label: "🚀 Release Desk" },
    {
      id: "library",
      label: "📚 Library & Registries",
      badge: String(sessions.length + runs.length),
    },
  ];

  return (
    <div style={{ minHeight: "100vh", background: "var(--bg, #050810)", color: "var(--text, #e2e8f0)" }}>
      <HeaderBar
        aceOnline={aceOnline}
        llmInfo={llmInfo}
        llmReachable={llmReachable}
        threadCount={sessions.length + runs.length}
        onSelectLlm={handleSelectLlm}
        onRefresh={() => void loadBootstrap()}
      />

      {toast && (
        <div
          style={{
            position: "fixed",
            top: 62,
            right: 18,
            zIndex: 80,
            maxWidth: 460,
            padding: "10px 14px",
            borderRadius: 10,
            border: "1px solid rgba(56, 189, 248, 0.55)",
            background: "rgba(9, 15, 29, 0.96)",
            color: "#e2e8f0",
            fontSize: 12,
            boxShadow: "0 8px 24px rgba(0,0,0,0.45)",
          }}
        >
          {toast}
        </div>
      )}

      <div className="v2-shell">
        {/* Left Navigation Rail + Quick Active Session Switcher */}
        <aside className="v2-rail">
          <div className="v2-rail-section">Cockpit Pages</div>
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`v2-nav-btn ${page === item.id ? "active" : ""}`}
              onClick={() => navigate(item.id)}
            >
              <span>{item.label}</span>
              {item.badge && <span className="ver-count-pill">{item.badge}</span>}
            </button>
          ))}

          <div className="v2-rail-section" style={{ marginTop: 12 }}>
            Active Sessions ({sessions.length})
          </div>
          {sessions.length === 0 ? (
            <div style={{ fontSize: 11, color: "var(--muted)", padding: "4px 8px" }}>
              Create a new session on Studio &amp; Gate.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 4, overflowY: "auto", maxHeight: 340 }}>
              {sessions.slice(0, 12).map((s) => (
                <button
                  key={s.session_id}
                  type="button"
                  className={`v2-nav-btn ${s.session_id === activeSessionId ? "active" : ""}`}
                  style={{ flexDirection: "column", alignItems: "flex-start", gap: 2, padding: "7px 9px" }}
                  onClick={() => {
                    setActivePreview(null);
                    setActiveRev(null);
                    void syncSessionIntoState(s);
                  }}
                >
                  <span style={{ fontSize: 12, fontWeight: 600, maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {s.spec.title}
                  </span>
                  <span style={{ fontSize: 10, color: "var(--muted)" }}>
                    {s.gate_stage} · {Math.round(s.spec.master_bpm)} BPM · {s.spec.language}
                  </span>
                </button>
              ))}
            </div>
          )}
        </aside>

        {/* Routed Page Workspace */}
        <main style={{ minWidth: 0 }}>
          {page === "studio" && (
            <StudioCommandPage
              options={options}
              session={activeSession}
              dirtyStatus={dirtyStatus}
              vocals={vocals}
              busy={busy}
              onCreateSession={handleCreateSession}
              onDirectorCommand={handleDirectorCommand}
              onPatchSpec={handlePatchSpec}
              onRecheck={handleRecheck}
              onApprove={handleApprove}
              onRender={(opts) => handleRender(opts)}
              onNavigate={navigate}
              notify={notify}
            />
          )}

          {page === "arrange" && (
            <ArrangeFxPage
              session={activeSession}
              dirtyStatus={dirtyStatus}
              fxCatalog={fxCatalog}
              selectedSectionId={selectedSectionId}
              busy={busy}
              onSelectSection={setSelectedSectionId}
              onDirectorCommand={handleDirectorCommand}
              onUpdateSection={handleUpdateSection}
              onUpdateLayer={handleUpdateLayer}
              onUpdateBus={handleUpdateBus}
              onAttachFx={handleAttachFx}
              onUpdateFx={handleUpdateFx}
              onDeleteFx={handleDeleteFx}
              onReorderFx={handleReorderFx}
              onPreviewSection={handlePreviewSection}
              onPatchRenderSection={(secId) => handleRender({ section_id: secId })}
              onRecheck={handleRecheck}
              onApprove={handleApprove}
              onRender={(opts) => handleRender(opts)}
              onNavigate={navigate}
            />
          )}

          {page === "vocals" && (
            <VocalsMashupPage
              options={options}
              vocals={vocals}
              busy={busy}
              onRefreshVocals={refreshVocals}
              onRegistryUpdated={loadBootstrap}
              onMashupRendered={async (tid) => {
                await loadBootstrap();
                setReleaseThreadId(tid);
                navigate("release");
              }}
              onLaunchSessionFromVocals={async (paths, mode) => {
                await handleCreateSession({
                  concept: mode === "mashup" ? "Multi-song vocal mashup session" : "Single-song vocal remix session",
                  local_audio_paths: paths,
                  reference_mode: "extract_stems",
                  workflow_intent: mode,
                  target_duration_sec: 180,
                });
                navigate("studio");
              }}
              notify={notify}
            />
          )}

          {page === "release" && (
            <ReleaseDeskPage
              options={options}
              activeSession={activeSession}
              runs={runs}
              libraryTracks={libraryTracks}
              selectedThreadId={releaseThreadId}
              onSelectThreadId={setReleaseThreadId}
              onRefreshAll={loadBootstrap}
              onNavigate={navigate}
              notify={notify}
            />
          )}

          {page === "library" && (
            <LibraryRegistriesPage
              options={options}
              sessions={sessions}
              runs={runs}
              fxCatalog={fxCatalog}
              activeSessionId={activeSessionId}
              busy={busy}
              onSelectSession={(sid) => {
                const found = sessions.find((s) => s.session_id === sid);
                if (found) {
                  setActivePreview(null);
                  setActiveRev(null);
                  void syncSessionIntoState(found);
                  navigate("studio");
                }
              }}
              onOpenRunInRelease={(tid) => {
                setReleaseThreadId(tid);
                navigate("release");
              }}
              onPermanentDelete={handlePermanentDelete}
              onRegistryUpdated={loadBootstrap}
              onFxCatalogUpdated={refreshFxCatalog}
              notify={notify}
            />
          )}
        </main>
      </div>

      <AudioAuditionDock
        session={activeSession}
        activeRev={activeRev}
        activePreview={activePreview}
        libraryAudioUrl={(() => {
          if (!activeSession) return null;
          const match = libraryTracks.find((t) => t.base_slug === activeSession.base_slug);
          const latestVer = match?.versions?.[match.versions.length - 1];
          return latestVer?.master_url || latestVer?.mp3_url || null;
        })()}
        onSelectRev={setActiveRev}
        onClearPreview={() => setActivePreview(null)}
      />
    </div>
  );
}

export default App;
