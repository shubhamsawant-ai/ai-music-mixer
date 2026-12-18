import { useEffect, useState } from "react";
import { studioApi } from "../api/client";
import { MediaVersionPlayer } from "../components/MediaVersionPlayer";
import { MusicMetadataCard } from "../components/MusicMetadataCard";
import { SeoAndLogCards } from "../components/SeoAndLogCards";
import { VisualizerCard } from "../components/VisualizerCard";
import type { CockpitPageId, SessionManifest } from "../types/sessionV2";
import type { LibraryTrack, RunDetail, RunSummary, StudioOptions, TrackSpec } from "../types/studio";

interface ReleaseDeskPageProps {
  options: StudioOptions | null;
  activeSession: SessionManifest | null;
  runs: RunSummary[];
  libraryTracks: LibraryTrack[];
  selectedThreadId: string | null;
  onSelectThreadId: (threadId: string) => void;
  onRefreshAll: () => Promise<void>;
  onNavigate: (page: CockpitPageId) => void;
  notify: (msg: string) => void;
}

function extractSpec(detail: RunDetail | null): TrackSpec | null {
  if (!detail) return null;
  const raw = detail as unknown as Record<string, unknown>;
  const direct = raw.spec as TrackSpec | undefined;
  if (direct && typeof direct === "object") return direct;
  const nested = (raw.values as Record<string, unknown> | undefined)?.spec as TrackSpec | undefined;
  return nested && typeof nested === "object" ? nested : null;
}

function extractCurrentVersion(detail: RunDetail | null): number {
  if (!detail) return 1;
  const raw = detail as unknown as Record<string, unknown>;
  const st = (raw.state || {}) as Record<string, unknown>;
  const arts = (st.artifacts || {}) as Record<string, unknown>;
  const vers = Array.isArray(st.versions) ? (st.versions as Array<Record<string, unknown>>) : [];
  const latestFromList = vers.length > 0 ? Number(vers[vers.length - 1]?.version ?? 1) : 1;
  const v = Number(
    st.current_version ?? arts.version ?? raw.current_version ?? raw.version ?? latestFromList ?? 1,
  );
  return Number.isFinite(v) && v >= 1 ? v : 1;
}

export function ReleaseDeskPage({
  options,
  activeSession,
  runs,
  libraryTracks,
  selectedThreadId,
  onSelectThreadId,
  onRefreshAll,
  onNavigate,
  notify,
}: ReleaseDeskPageProps) {
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [spec, setSpec] = useState<TrackSpec | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<number>(1);
  const [loading, setLoading] = useState(false);
  const [finalizing, setFinalizing] = useState(false);
  const [mediaRefreshKey, setMediaRefreshKey] = useState(0);
  const [thumbPrefill, setThumbPrefill] = useState<{ hook: string; badge: string; nonce: number } | null>(null);
  const [liveEvents, setLiveEvents] = useState<string[]>([]);

  const effectiveThreadId =
    selectedThreadId ||
    (activeSession?.artifacts?.master_wav ? `disk_${activeSession.base_slug}` : null) ||
    runs[0]?.thread_id ||
    null;

  async function loadDetail(tid: string | null) {
    if (!tid) {
      setDetail(null);
      setSpec(null);
      return;
    }
    setLoading(true);
    try {
      const d = await studioApi.getRun(tid);
      const rawD = d as unknown as Record<string, unknown>;
      const stD = { ...((rawD.state as Record<string, unknown>) || {}) };
      const slug = String(stD.base_slug || (stD.spec as Record<string, unknown> | undefined)?.slug || tid.replace(/^disk_/, ""));
      const libMatch = libraryTracks.find((lt) => lt.base_slug === slug);
      if ((!Array.isArray(stD.versions) || stD.versions.length === 0) && libMatch?.versions?.length) {
        stD.versions = libMatch.versions;
      }
      if (!stD.current_version && libMatch?.latest_version) {
        stD.current_version = libMatch.latest_version;
      }
      if (!stD.thread_id) {
        stD.thread_id = String(rawD.thread_id || tid || "");
      }
      const hydratedDetail = { ...d, state: stD } as unknown as RunDetail;
      setDetail(hydratedDetail);
      const extracted = extractSpec(hydratedDetail);
      setSpec(
        extracted ||
          (slug
            ? ({
                mode: "create",
                slug,
                title: slug.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
                style: "shamanic_psy_mantra",
                bpm: 128,
                duration: 180,
                key: "A minor",
                target_lufs: -10,
                lang: "en",
                voice_type: "female",
                voice: "",
                prompt: "",
                lyrics_text: "",
                video_mode: "psy_vortex",
              } as TrackSpec)
            : null),
      );
      setSelectedVersion(extractCurrentVersion(hydratedDetail));
    } catch (err) {
      setDetail(null);
      setSpec(null);
      notify(`Release Desk could not load '${tid}': ${(err as Error).message}`);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadDetail(effectiveThreadId);
  }, [effectiveThreadId]);

  async function handleFinalizeRelease() {
    if (!effectiveThreadId || !spec) return;
    setFinalizing(true);
    try {
      setLiveEvents((prev) => [...prev, `[Release Desk] Finalizing v${selectedVersion} (MP4 + YouTube SEO)...`]);
      await studioApi.finalizeRun(effectiveThreadId, {
        spec,
        version: selectedVersion,
        video_mode: spec.video_mode || "psy_vortex",
        force_video: true,
        generate_seo: true,
      });
      await loadDetail(effectiveThreadId);
      await onRefreshAll();
      setMediaRefreshKey((k) => k + 1);
      setLiveEvents((prev) => [...prev, `[Release Desk] Track v${selectedVersion} completed and finalized.`]);
      notify(`Track v${selectedVersion} completed (Visualizer MP4 + YouTube SEO synced)`);
    } catch (err) {
      notify(`Finalize failed: ${(err as Error).message}`);
    } finally {
      setFinalizing(false);
    }
  }

  async function handleDeleteVersion(slug: string, version: number) {
    try {
      await studioApi.deleteTrackVersion(slug, version, effectiveThreadId || undefined);
      await onRefreshAll();
      await loadDetail(effectiveThreadId);
      setMediaRefreshKey((k) => k + 1);
      notify(`Deleted ${slug} v${version}`);
    } catch (err) {
      notify(`Delete version failed: ${(err as Error).message}`);
    }
  }

  const selectableRuns: Array<{ id: string; label: string }> = [];
  if (activeSession?.artifacts?.master_wav) {
    selectableRuns.push({
      id: `disk_${activeSession.base_slug}`,
      label: `★ Active Session: ${activeSession.spec.title} (v${String(activeSession.artifacts.version ?? 1)})`,
    });
  }
  for (const r of runs) {
    if (!selectableRuns.some((x) => x.id === r.thread_id)) {
      selectableRuns.push({
        id: r.thread_id,
        label: `${r.title || r.slug || r.thread_id} [${String(r.status || "").toUpperCase()}]`,
      });
    }
  }
  for (const lt of libraryTracks) {
    const tid = `disk_${lt.base_slug}`;
    if (!selectableRuns.some((x) => x.id === tid)) {
      selectableRuns.push({
        id: tid,
        label: `${lt.base_slug} (v${lt.latest_version} · ${lt.version_count} ver)`,
      });
    }
  }

  return (
    <div className="v2-page">
      <div className="card">
        <h3>
          <span>Release Desk · Visualizer MP4, Cover/Thumbnail, YouTube SEO &amp; Embedded Metadata</span>
          <div className="btn-row" style={{ flexWrap: "wrap" }}>
            <select
              style={{ width: "auto", minWidth: 240 }}
              value={effectiveThreadId || ""}
              onChange={(e) => onSelectThreadId(e.target.value)}
            >
              {selectableRuns.length === 0 ? (
                <option value="">No rendered tracks yet</option>
              ) : (
                selectableRuns.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))
              )}
            </select>
            <button
              type="button"
              onClick={() => {
                void loadDetail(effectiveThreadId);
                setMediaRefreshKey((k) => k + 1);
              }}
            >
              ↻ Reload Release
            </button>
            <button
              type="button"
              className="primary"
              disabled={finalizing || !effectiveThreadId}
              onClick={() => {
                if (spec) {
                  void handleFinalizeRelease();
                } else {
                  onNavigate("studio");
                }
              }}
            >
              {finalizing
                ? "Finalizing MP4 + SEO..."
                : spec
                  ? `🚀 Render & Finalize v${selectedVersion} (MP4 + SEO)`
                  : "🚀 Render in Studio"}
            </button>
          </div>
        </h3>

        {activeSession && !activeSession.artifacts?.master_wav && (
          <div style={{ fontSize: 12, color: "#fbbf24" }}>
            Active session <strong>{activeSession.spec.title}</strong> is currently at{" "}
            <code>{activeSession.gate_stage}</code> and has no rendered master audio yet.{" "}
            <button
              type="button"
              style={{ padding: "2px 8px", fontSize: 11, marginLeft: 6 }}
              onClick={() => onNavigate("studio")}
            >
              Approve &amp; Render v1 in Studio →
            </button>
          </div>
        )}
      </div>

      {loading && (
        <div className="card" style={{ fontSize: 13, color: "var(--muted)" }}>
          Loading release artifacts, versions, SEO kit, and embedded file metadata...
        </div>
      )}

      {!loading && (!detail || !spec) && (
        <div className="card">
          <h3>No Rendered Track Selected</h3>
          <p style={{ fontSize: 13, color: "var(--muted)" }}>
            Render v1 of a Studio session or select a completed track from Library to generate Visualizer MP4, scored YouTube SEO, and embedded audio/video metadata.
          </p>
          <div className="btn-row">
            <button type="button" className="primary" onClick={() => onNavigate("studio")}>
              ✨ Go to Studio
            </button>
            <button type="button" onClick={() => onNavigate("library")}>
              📚 Browse Library
            </button>
          </div>
        </div>
      )}

      {!loading && detail && spec && (
        <>
          <MediaVersionPlayer
            detail={detail}
            libraryTracks={libraryTracks}
            selectedVersion={selectedVersion}
            onSelectVersion={setSelectedVersion}
            onRefreshLibrary={() => {
              void onRefreshAll();
              setMediaRefreshKey((k) => k + 1);
            }}
            onDeleteVersion={handleDeleteVersion}
            mediaRefreshKey={mediaRefreshKey}
          />

          <VisualizerCard
            detail={detail}
            spec={spec}
            options={options}
            selectedVersion={selectedVersion}
            onChangeSpec={(patch) => setSpec((prev) => (prev ? { ...prev, ...patch } : prev))}
            onVideoRendered={async () => {
              await loadDetail(effectiveThreadId);
              await onRefreshAll();
              setMediaRefreshKey((k) => k + 1);
            }}
            thumbnailPrefill={thumbPrefill}
            notify={notify}
          />

          <SeoAndLogCards
            detail={detail}
            spec={spec}
            selectedVersion={selectedVersion}
            liveEvents={liveEvents}
            onSeoDetailSynced={(nextDetail) => {
              setDetail(nextDetail);
              const nextSpec = extractSpec(nextDetail);
              if (nextSpec) setSpec(nextSpec);
            }}
            onSendToThumbnail={(hook, badge) => {
              setThumbPrefill({ hook, badge, nonce: Date.now() });
              notify("Sent SEO hook & badge to Visualizer / Thumbnail studio");
            }}
            notify={notify}
          />

          <MusicMetadataCard
            detail={detail}
            spec={spec}
            selectedVersion={selectedVersion}
            notify={notify}
          />
        </>
      )}
    </div>
  );
}
