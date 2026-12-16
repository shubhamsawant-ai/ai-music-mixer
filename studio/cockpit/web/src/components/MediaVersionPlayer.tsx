import { useEffect, useState } from "react";
import { outputFileUrl } from "../api/client";
import type { LibraryTrack, RunDetail, VersionEntry } from "../types/studio";

interface MediaVersionPlayerProps {
  detail: RunDetail | null;
  libraryTracks: LibraryTrack[];
  selectedVersion: number;
  onSelectVersion: (versionNum: number) => void;
  onRefreshLibrary: () => void;
  onDeleteVersion: (slug: string, version: number) => Promise<void>;
  mediaRefreshKey: number;
}

export function MediaVersionPlayer({
  detail,
  libraryTracks,
  selectedVersion,
  onSelectVersion,
  onRefreshLibrary,
  onDeleteVersion,
  mediaRefreshKey,
}: MediaVersionPlayerProps) {
  const [browseAll, setBrowseAll] = useState(false);
  const [libSlug, setLibSlug] = useState("");
  const [libVersion, setLibVersion] = useState(1);
  const [deleteMode, setDeleteMode] = useState<"keep" | "delete">("keep");
  const [busyDelete, setBusyDelete] = useState(false);

  const activeBaseSlug = detail?.state?.base_slug || detail?.state?.spec?.slug || "";
  const activeVersions: VersionEntry[] = detail?.state?.versions || [];

  // Default library selector to active track or newest library track
  useEffect(() => {
    if (!libraryTracks.length) return;
    if (!libSlug || !libraryTracks.some((t) => t.base_slug === libSlug)) {
      const preferred =
        libraryTracks.find((t) => t.base_slug === activeBaseSlug) || libraryTracks[0];
      setLibSlug(preferred.base_slug);
      setLibVersion(preferred.latest_version);
    }
  }, [libraryTracks, activeBaseSlug, libSlug]);

  const currentLibTrack = libraryTracks.find((t) => t.base_slug === libSlug) || null;
  const displayVersions = browseAll ? currentLibTrack?.versions || [] : activeVersions;
  const activeVerNum = browseAll ? libVersion : selectedVersion;
  const currentEntry =
    displayVersions.find((v) => v.version === activeVerNum) ||
    displayVersions[displayVersions.length - 1] ||
    null;


  useEffect(() => {
    setDeleteMode("keep");
  }, [currentEntry?.base_slug, currentEntry?.version, browseAll]);

  async function handleRemoveVersion() {
    if (!currentEntry || deleteMode !== "delete") return;
    setBusyDelete(true);
    try {
      await onDeleteVersion(currentEntry.base_slug, currentEntry.version);
      setDeleteMode("keep");
    } finally {
      setBusyDelete(false);
    }
  }

  const fallbackArts = detail?.state?.artifacts || {};
  const masterSrc =
    outputFileUrl(currentEntry?.master_url || currentEntry?.master_wav || (!browseAll ? String(fallbackArts.master_url || fallbackArts.master_wav || "") : ""), mediaRefreshKey);
  const rawSrc =
    outputFileUrl(currentEntry?.raw_url || currentEntry?.raw_wav || (!browseAll ? String(fallbackArts.raw_url || fallbackArts.raw_wav || "") : ""), mediaRefreshKey);
  const mp3Src =
    outputFileUrl(currentEntry?.mp3_url || currentEntry?.mp3 || (!browseAll ? String(fallbackArts.mp3_url || fallbackArts.mp3 || "") : ""), mediaRefreshKey);
  const videoSrc =
    outputFileUrl(currentEntry?.video_url || currentEntry?.video_mp4 || (!browseAll ? String(fallbackArts.video_url || fallbackArts.video_mp4 || "") : ""), mediaRefreshKey);

  return (
    <div className="card">
      <h3>
        <span>Studio A/B Audio &amp; Video Preview</span>
        <div className="btn-row">
          <button
            type="button"
            className={!browseAll ? "primary" : ""}
            onClick={() => setBrowseAll(false)}
          >
            Active Run ({activeVersions.length} v)
          </button>
          <button
            type="button"
            className={browseAll ? "primary" : ""}
            onClick={() => {
              setBrowseAll(true);
              onRefreshLibrary();
            }}
          >
            All Generated Songs ({libraryTracks.length})
          </button>
        </div>
      </h3>

      <div className="version-toolbar">
        {browseAll && (
          <div className="version-select-group">
            <span style={{ fontSize: 11, color: "var(--muted)" }}>Track Folder:</span>
            <select
              value={libSlug}
              onChange={(e) => {
                const nextSlug = e.target.value;
                setLibSlug(nextSlug);
                const t = libraryTracks.find((x) => x.base_slug === nextSlug);
                if (t) setLibVersion(t.latest_version);
              }}
            >
              {libraryTracks.map((t) => (
                <option key={t.base_slug} value={t.base_slug}>
                  {t.base_slug} ({t.version_count} {t.version_count === 1 ? "version" : "versions"})
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="version-select-group">
          <span style={{ fontSize: 11, color: "var(--muted)" }}>Version:</span>
          <span className="ver-count-pill">
            {displayVersions.length} {displayVersions.length === 1 ? "version" : "versions"}
          </span>
          {displayVersions.length > 0 ? (
            <select
              value={currentEntry?.version ?? ""}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (browseAll) setLibVersion(v);
                else onSelectVersion(v);
              }}
            >
              {displayVersions.map((v) => (
                <option key={v.version} value={v.version}>
                  v{v.version} — {v.folder_name || `v${v.version}`}
                  {v.score != null ? ` (Score: ${Number(v.score).toFixed(1)})` : ""}
                </option>
              ))}
            </select>
          ) : (
            <span style={{ color: "var(--muted)", fontSize: 12 }}>No versions rendered yet.</span>
          )}
        </div>
      </div>

      {currentEntry && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 10,
            marginBottom: 12,
            padding: "8px 10px",
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "#0a0f18",
          }}
        >
          <span style={{ fontSize: 11, color: "var(--muted)", fontFamily: "var(--mono)" }}>
            Folder: {currentEntry.track_dir}
          </span>
          <div className="btn-row" style={{ gap: 12 }}>
            <label className="check-inline" style={{ margin: 0, fontSize: 11 }}>
              <input
                type="radio"
                name="versionDeleteConfirm"
                checked={deleteMode === "keep"}
                onChange={() => setDeleteMode("keep")}
              />
              <span>Keep v{currentEntry.version}</span>
            </label>
            <label className="check-inline" style={{ margin: 0, fontSize: 11, color: "#fca5a5" }}>
              <input
                type="radio"
                name="versionDeleteConfirm"
                checked={deleteMode === "delete"}
                onChange={() => setDeleteMode("delete")}
              />
              <span>Permanently delete v{currentEntry.version}</span>
            </label>
            <button
              type="button"
              className="danger"
              disabled={deleteMode !== "delete" || busyDelete}
              onClick={handleRemoveVersion}
            >
              {busyDelete ? "Removing..." : `Remove v${currentEntry.version}`}
            </button>
          </div>
        </div>
      )}

      <div className="grid-2">
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div className="field">
            <label>Mastered Audio (_master.wav)</label>
            {masterSrc ? (
              <audio key={masterSrc} controls preload="metadata" src={masterSrc} />
            ) : (
              <div style={{ color: "var(--muted)", fontSize: 12 }}>Not rendered for this version.</div>
            )}
          </div>

          <div className="field">
            <label>Raw AI Output (_raw.wav)</label>
            {rawSrc ? (
              <audio key={rawSrc} controls preload="metadata" src={rawSrc} />
            ) : (
              <div style={{ color: "var(--muted)", fontSize: 12 }}>Not available.</div>
            )}
          </div>

          {mp3Src && (
            <div className="field">
              <label>MP3 Master (.mp3)</label>
              <audio key={mp3Src} controls preload="metadata" src={mp3Src} />
            </div>
          )}
        </div>

        <div className="field">
          <label>Rendered Visualizer (.mp4)</label>
          {videoSrc ? (
            <video key={videoSrc} controls preload="metadata" src={videoSrc} style={{ maxHeight: 280 }} />
          ) : (
            <div style={{ color: "var(--muted)", fontSize: 12 }}>
              Render a visualizer MP4 below to preview video for v{currentEntry?.version || 1}.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
