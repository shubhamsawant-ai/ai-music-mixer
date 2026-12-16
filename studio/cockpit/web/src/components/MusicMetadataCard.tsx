import { useEffect, useState } from "react";
import { studioApi } from "../api/client";
import type {
  EmbeddedFileProbe,
  MetadataReviewReport,
  MusicMetadata,
  RunDetail,
  TrackSpec,
} from "../types/studio";

interface MusicMetadataCardProps {
  detail: RunDetail;
  spec: TrackSpec;
  selectedVersion: number;
  notify: (msg: string) => void;
}

interface CustomTagRow {
  id: string;
  key: string;
  value: string;
}

const QUICK_CUSTOM_KEYS = ["channel", "language", "mood", "isrc", "producer", "youtube_category"];

function buildInitialMetaFromSpec(spec: TrackSpec): MusicMetadata {
  return {
    title: spec.title || "",
    artist: "",
    album: "",
    album_artist: "",
    genre: (spec.style || "").replace(/_/g, " ").trim(),
    date: String(new Date().getFullYear()),
    bpm: spec.bpm ? String(spec.bpm) : "",
    initial_key: spec.key || "",
    composer: "",
    publisher: "",
    copyright: "",
    comment: "",
    keywords: [],
    hashtags: [],
    lyrics: spec.lyrics_text || "",
    youtube_url: "",
    embed_cover: true,
    custom_tags: spec.lang ? { language: spec.lang } : {},
  };
}

function recordToRows(rec?: Record<string, string>): CustomTagRow[] {
  return Object.entries(rec || {}).map(([key, value], idx) => ({
    id: `${idx}-${key}`,
    key,
    value,
  }));
}

function rowsToRecord(rows: CustomTagRow[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const r of rows) {
    const k = r.key.trim();
    const v = r.value.trim();
    if (k && v) out[k] = v;
  }
  return out;
}

function badgeTone(score: number): { color: string; border: string; bg: string } {
  if (score >= 82) {
    return { color: "#34d399", border: "rgba(16, 185, 129, 0.5)", bg: "rgba(16, 185, 129, 0.12)" };
  }
  if (score >= 60) {
    return { color: "#fbbf24", border: "rgba(245, 158, 11, 0.5)", bg: "rgba(245, 158, 11, 0.12)" };
  }
  return { color: "#f87171", border: "rgba(239, 68, 68, 0.5)", bg: "rgba(239, 68, 68, 0.12)" };
}

function fmtSize(bytes?: number): string {
  if (!bytes) return "—";
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

export function MusicMetadataCard({
  detail,
  spec,
  selectedVersion,
  notify,
}: MusicMetadataCardProps) {
  const [meta, setMeta] = useState<MusicMetadata>(() => buildInitialMetaFromSpec(spec));
  const [ytPreset, setYtPreset] = useState<MusicMetadata | null>(null);
  const [keywordsText, setKeywordsText] = useState("");
  const [hashtagsText, setHashtagsText] = useState("");
  const [customRows, setCustomRows] = useState<CustomTagRow[]>(() =>
    recordToRows(spec.lang ? { language: spec.lang } : {}),
  );
  const [embeddedFiles, setEmbeddedFiles] = useState<Record<string, EmbeddedFileProbe>>({});
  const [review, setReview] = useState<MetadataReviewReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [busyReview, setBusyReview] = useState(false);
  const [busySave, setBusySave] = useState(false);
  const [busyDefaults, setBusyDefaults] = useState(false);
  const [showFileInspector, setShowFileInspector] = useState(true);

  function applyMetaState(next: MusicMetadata) {
    setMeta(next);
    setKeywordsText((next.keywords || []).join(", "));
    setHashtagsText((next.hashtags || []).join(" "));
    setCustomRows(recordToRows(next.custom_tags));
  }

  function buildCurrentPayload(): MusicMetadata {
    return {
      ...meta,
      keywords: keywordsText
        .split(",")
        .map((k) => k.trim())
        .filter(Boolean),
      hashtags: hashtagsText
        .split(/[\s,]+/)
        .map((h) => h.trim())
        .filter(Boolean),
      custom_tags: rowsToRecord(customRows),
    };
  }

  async function loadMetadata() {
    setLoading(true);
    try {
      const res = await studioApi.getMetadata(detail.thread_id, selectedVersion);
      applyMetaState(res.metadata);
      if (res.youtube_optimized) setYtPreset(res.youtube_optimized);
      setEmbeddedFiles(res.embedded_files || {});
      setReview(res.review || null);
    } catch {
      applyMetaState(buildInitialMetaFromSpec(spec));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadMetadata();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail.thread_id, selectedVersion, detail.state?.seo_report?.updated_at, detail.state?.artifacts?.video_mp4]);

  function handleFillYouTubeOptimized() {
    if (!ytPreset) {
      notify("Run 'Search & Prepare YouTube SEO' first or refresh metadata.");
      return;
    }
    applyMetaState(ytPreset);
    notify(`Loaded YouTube-Optimized Metadata for v${selectedVersion} — click Verify & Review to audit.`);
  }

  async function handleSaveAsDefaults() {
    setBusyDefaults(true);
    try {
      const cur = buildCurrentPayload();
      const firstHash = cur.hashtags[0] || "";
      await studioApi.saveMetadataDefaults({
        artist: cur.artist,
        album_artist: cur.album_artist || cur.artist,
        composer: cur.composer,
        publisher: cur.publisher,
        default_hashtag: firstHash,
        custom_tags: cur.custom_tags,
      });
      await loadMetadata();
      notify(`Saved '${cur.artist || "Studio"}' as dynamic default metadata for future tracks.`);
    } catch (err) {
      notify(`Save defaults failed: ${(err as Error).message}`);
    } finally {
      setBusyDefaults(false);
    }
  }

  async function handleVerifyAndReview() {
    setBusyReview(true);
    try {
      notify(`Verifying & reviewing v${selectedVersion} metadata via SEO Optimizer...`);
      const payload = buildCurrentPayload();
      const res = await studioApi.reviewMetadata(detail.thread_id, {
        version: selectedVersion,
        metadata: payload,
        spec,
        use_llm: true,
      });
      setReview(res.review);
      notify(
        `Metadata Review: ${res.review.score}/100 (${res.review.grade}) · ${res.review.verdict.replace("_", " ")}`,
      );
    } catch (err) {
      notify(`Metadata review failed: ${(err as Error).message}`);
    } finally {
      setBusyReview(false);
    }
  }

  function handleApplyOptimizerFixes() {
    if (!review?.suggested_patch || Object.keys(review.suggested_patch).length === 0) return;
    const current = buildCurrentPayload();
    const p = review.suggested_patch;
    const patchCustom =
      p.custom_tags && typeof p.custom_tags === "object" && !Array.isArray(p.custom_tags)
        ? { ...current.custom_tags, ...(p.custom_tags as Record<string, string>) }
        : current.custom_tags;

    const merged: MusicMetadata = {
      ...current,
      ...(typeof p.title === "string" ? { title: p.title } : {}),
      ...(typeof p.artist === "string" ? { artist: p.artist } : {}),
      ...(typeof p.album === "string" ? { album: p.album } : {}),
      ...(typeof p.genre === "string" ? { genre: p.genre } : {}),
      ...(typeof p.date === "string" ? { date: p.date } : {}),
      ...(typeof p.bpm === "string" ? { bpm: p.bpm } : {}),
      ...(typeof p.initial_key === "string" ? { initial_key: p.initial_key } : {}),
      ...(typeof p.composer === "string" ? { composer: p.composer } : {}),
      ...(typeof p.publisher === "string" ? { publisher: p.publisher } : {}),
      ...(typeof p.copyright === "string" ? { copyright: p.copyright } : {}),
      ...(typeof p.comment === "string" ? { comment: p.comment } : {}),
      ...(Array.isArray(p.keywords) ? { keywords: p.keywords.map(String) } : {}),
      ...(Array.isArray(p.hashtags) ? { hashtags: p.hashtags.map(String) } : {}),
      custom_tags: patchCustom,
    };
    applyMetaState(merged);
    notify("Applied SEO Optimizer fixes — click 'Verify & Review' or 'Save & Embed into Files'.");
  }

  async function handleSaveAndEmbed() {
    setBusySave(true);
    try {
      notify(`Saving & embedding verified metadata into v${selectedVersion} audio/video files...`);
      const payload = buildCurrentPayload();
      const res = await studioApi.saveMetadata(detail.thread_id, {
        version: selectedVersion,
        metadata: payload,
        spec,
        embed_files: true,
      });
      applyMetaState(res.metadata);
      setEmbeddedFiles(res.embedded_files || {});
      setReview(res.review);
      const okCount = (res.embed_results || []).filter((r) => r.embedded).length;
      const failCount = (res.embed_results || []).filter((r) => !r.embedded).length;
      notify(
        `Metadata saved (Score: ${res.review.score}/100) · Embedded into ${okCount} file(s)` +
          (failCount ? ` (${failCount} skipped)` : ""),
      );
    } catch (err) {
      notify(`Save metadata failed: ${(err as Error).message}`);
    } finally {
      setBusySave(false);
    }
  }

  function addCustomRow(presetKey = "") {
    if (presetKey && customRows.some((r) => r.key.toLowerCase() === presetKey.toLowerCase())) {
      return;
    }
    setCustomRows((prev) => [
      ...prev,
      { id: `${Date.now()}-${Math.random()}`, key: presetKey, value: "" },
    ]);
  }

  const tone = review ? badgeTone(review.score) : null;
  const fileEntries = Object.entries(embeddedFiles).filter(([, f]) => f?.exists);
  const patchCount = Object.keys(review?.suggested_patch || {}).length;

  return (
    <div className="card">
      <h3>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span>Music File Metadata &amp; YouTube Tag Optimizer</span>
          <span className="ver-count-pill">v{selectedVersion}</span>
          {review && tone && (
            <span
              className="badge"
              style={{ color: tone.color, borderColor: tone.border, background: tone.bg }}
            >
              Meta Score: {review.score}/100 · {review.grade} ({review.verdict.replace("_", " ")})
            </span>
          )}
        </span>
        <div className="btn-row">
          <button type="button" onClick={() => setShowFileInspector((s) => !s)}>
            {showFileInspector ? "Hide File Tags" : "Inspect File Tags"}
          </button>
          <button type="button" disabled={loading} onClick={loadMetadata}>
            {loading ? "Reading..." : "↻ Re-Read Disk"}
          </button>
        </div>
      </h3>

      {/* Live Embedded File Inspector */}
      {showFileInspector && (
        <div
          style={{
            marginBottom: 12,
            padding: 10,
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "#0c121e",
          }}
        >
          <div style={{ fontSize: 11, fontWeight: 700, color: "var(--accent-2)", marginBottom: 6 }}>
            EMBEDDED FILE METADATA ON DISK (FFPROBE)
          </div>
          {fileEntries.length === 0 ? (
            <div style={{ fontSize: 12, color: "var(--muted)" }}>
              No rendered audio/video files found on disk for v{selectedVersion} yet. You can still draft &amp; verify metadata now.
            </div>
          ) : (
            <div style={{ display: "grid", gap: 8 }}>
              {fileEntries.map(([kind, f]) => {
                const t = f.technical || {};
                const allTags = { ...(f.tags || {}), ...(f.custom_tags || {}) };
                const tagList = Object.entries(allTags).filter(([, v]) => Boolean(v));
                return (
                  <div
                    key={kind}
                    style={{
                      padding: 8,
                      borderRadius: 6,
                      border: "1px solid rgba(148, 163, 184, 0.16)",
                      background: "rgba(15, 23, 42, 0.6)",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        flexWrap: "wrap",
                        gap: 8,
                        fontSize: 12,
                      }}
                    >
                      <strong>
                        {kind.toUpperCase()}: {f.filename}
                      </strong>
                      <span style={{ fontFamily: "var(--mono)", fontSize: 11, color: "var(--muted)" }}>
                        {t.codec || f.ext} · {t.sample_rate_hz ? `${t.sample_rate_hz} Hz` : "—"} ·{" "}
                        {t.bit_rate_kbps ? `${t.bit_rate_kbps} kbps` : "—"} ·{" "}
                        {t.duration_sec ? `${t.duration_sec}s` : "—"} · {fmtSize(f.size_bytes)} ·{" "}
                        {f.has_embedded_cover ? "Cover Embedded" : "No Cover"}
                      </span>
                    </div>
                    <div style={{ marginTop: 4, fontSize: 11, color: "var(--muted)" }}>
                      {tagList.length > 0 ? (
                        tagList.map(([k, v]) => (
                          <span key={k} style={{ marginRight: 10 }}>
                            <strong style={{ color: "var(--text)" }}>{k}:</strong>{" "}
                            {v.length > 48 ? `${v.slice(0, 48)}…` : v}
                          </span>
                        ))
                      ) : (
                        <span>No embedded ID3/RIFF/MP4 tags written yet.</span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Action CTA Toolbar */}
      <div className="btn-row" style={{ marginBottom: 12, flexWrap: "wrap" }}>
        <button type="button" onClick={handleFillYouTubeOptimized}>
          ⚡ Fill YouTube-Optimized Meta
        </button>
        <button
          type="button"
          className="primary"
          disabled={busyReview}
          onClick={handleVerifyAndReview}
        >
          {busyReview ? "Reviewing via SEO Optimizer..." : "🛡️ Verify & Review (SEO Optimizer)"}
        </button>
        {patchCount > 0 && (
          <button type="button" className="ok" onClick={handleApplyOptimizerFixes}>
            ✨ Apply Optimizer Fixes ({patchCount})
          </button>
        )}
        <button
          type="button"
          className="ok"
          disabled={busySave}
          onClick={handleSaveAndEmbed}
        >
          {busySave ? "Embedding Tags..." : "💾 Save & Embed into Audio/Video Files"}
        </button>
        <button type="button" disabled={busyDefaults} onClick={handleSaveAsDefaults}>
          {busyDefaults ? "Saving Defaults..." : "★ Save Brand as Default"}
        </button>
      </div>

      {/* Core Metadata Grid */}
      <div className="grid-2">
        <div className="field">
          <label>Track / YouTube Title (TIT2)</label>
          <input
            value={meta.title}
            onChange={(e) => setMeta({ ...meta, title: e.target.value })}
            placeholder="Track title or YouTube-optimized title"
          />
        </div>
        <div className="field">
          <label>Artist / Channel (TPE1)</label>
          <input
            value={meta.artist}
            onChange={(e) => setMeta({ ...meta, artist: e.target.value })}
            placeholder="Channel or artist name"
          />
        </div>
        <div className="field">
          <label>Album / Release Series (TALB)</label>
          <input
            value={meta.album}
            onChange={(e) => setMeta({ ...meta, album: e.target.value })}
            placeholder="Album or release series"
          />
        </div>
        <div className="field">
          <label>Genre (TCON)</label>
          <input
            value={meta.genre}
            onChange={(e) => setMeta({ ...meta, genre: e.target.value })}
            placeholder="Genre (Title Case)"
          />
        </div>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
          gap: 10,
        }}
      >
        <div className="field">
          <label>BPM (TBPM)</label>
          <input
            value={meta.bpm}
            onChange={(e) => setMeta({ ...meta, bpm: e.target.value })}
            placeholder="BPM"
          />
        </div>
        <div className="field">
          <label>Key (TKEY)</label>
          <input
            value={meta.initial_key}
            onChange={(e) => setMeta({ ...meta, initial_key: e.target.value })}
            placeholder="Key"
          />
        </div>
        <div className="field">
          <label>Release Year</label>
          <input
            value={meta.date}
            onChange={(e) => setMeta({ ...meta, date: e.target.value })}
            placeholder="YYYY"
          />
        </div>
        <div className="field">
          <label>Publisher</label>
          <input
            value={meta.publisher}
            onChange={(e) => setMeta({ ...meta, publisher: e.target.value })}
            placeholder="Publisher / Label"
          />
        </div>
      </div>

      <div className="grid-2">
        <div className="field">
          <label>Copyright (TCOP)</label>
          <input
            value={meta.copyright}
            onChange={(e) => setMeta({ ...meta, copyright: e.target.value })}
            placeholder="© YYYY Rights Holder"
          />
        </div>
        <div className="field">
          <label>Composer</label>
          <input
            value={meta.composer}
            onChange={(e) => setMeta({ ...meta, composer: e.target.value })}
            placeholder="Composer / Producer"
          />
        </div>
      </div>

      <div className="field">
        <label>Comment / YouTube Description Hook (COMM)</label>
        <textarea
          rows={3}
          value={meta.comment}
          onChange={(e) => setMeta({ ...meta, comment: e.target.value })}
          placeholder="Concise YouTube hook, mood keywords, production notes, and credits..."
        />
      </div>

      <div className="grid-2">
        <div className="field">
          <label>Embedded SEO Keywords (comma-separated)</label>
          <input
            value={keywordsText}
            onChange={(e) => setKeywordsText(e.target.value)}
            placeholder="Comma-separated search keywords..."
          />
        </div>
        <div className="field">
          <label>Hashtags</label>
          <input
            value={hashtagsText}
            onChange={(e) => setHashtagsText(e.target.value)}
            placeholder="#Tag1 #Tag2 #Tag3"
          />
        </div>
      </div>

      {/* Dynamic Custom Metadata Key-Value Editor */}
      <div
        style={{
          marginBottom: 12,
          padding: 10,
          borderRadius: 8,
          border: "1px solid var(--border)",
          background: "#0c121e",
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 8,
            marginBottom: 8,
          }}
        >
          <span style={{ fontSize: 11, fontWeight: 700, color: "var(--accent-2)" }}>
            DYNAMIC CUSTOM METADATA FIELDS
          </span>
          <div className="btn-row" style={{ flexWrap: "wrap" }}>
            {QUICK_CUSTOM_KEYS.map((k) => (
              <button
                key={k}
                type="button"
                style={{ padding: "2px 7px", fontSize: 11 }}
                onClick={() => addCustomRow(k)}
              >
                + {k}
              </button>
            ))}
            <button
              type="button"
              style={{ padding: "2px 8px", fontSize: 11 }}
              onClick={() => addCustomRow("")}
            >
              + Custom Field
            </button>
          </div>
        </div>

        {customRows.length === 0 ? (
          <div style={{ fontSize: 11, color: "var(--muted)" }}>
            No custom metadata fields added yet. Click any preset above or “+ Custom Field” to embed arbitrary tags.
          </div>
        ) : (
          <div style={{ display: "grid", gap: 6 }}>
            {customRows.map((row) => (
              <div key={row.id} style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input
                  style={{ flex: "0 0 180px" }}
                  value={row.key}
                  onChange={(e) =>
                    setCustomRows((prev) =>
                      prev.map((r) => (r.id === row.id ? { ...r, key: e.target.value } : r)),
                    )
                  }
                  placeholder="Field key (e.g. isrc)"
                />
                <input
                  style={{ flex: 1 }}
                  value={row.value}
                  onChange={(e) =>
                    setCustomRows((prev) =>
                      prev.map((r) => (r.id === row.id ? { ...r, value: e.target.value } : r)),
                    )
                  }
                  placeholder="Field value"
                />
                <button
                  type="button"
                  style={{ padding: "4px 8px", fontSize: 11 }}
                  onClick={() => setCustomRows((prev) => prev.filter((r) => r.id !== row.id))}
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
        <input
          id="metaEmbedCover"
          type="checkbox"
          checked={meta.embed_cover}
          onChange={(e) => setMeta({ ...meta, embed_cover: e.target.checked })}
          style={{ width: "auto" }}
        />
        <label htmlFor="metaEmbedCover" style={{ margin: 0, fontSize: 12 }}>
          Embed attached Cover / Thumbnail artwork into MP3 file on save
        </label>
      </div>

      {/* SEO Optimizer Review Report */}
      {review && (
        <div
          style={{
            padding: 10,
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "#0c121e",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <span style={{ fontSize: 11, fontWeight: 700, color: "var(--accent-2)" }}>
              SEO OPTIMIZER VERIFICATION &amp; REVIEW ({review.source.toUpperCase()})
            </span>
            <span style={{ fontSize: 11, color: "var(--muted)" }}>
              Identity {review.identity_score}/25 · YouTube {review.youtube_alignment_score}/25 · DJ/Tags{" "}
              {review.dj_streaming_score}/20 · Packaging {review.packaging_score}/15 · Format{" "}
              {review.formatting_score}/15
            </span>
          </div>

          {review.llm_notes && (
            <div style={{ fontSize: 12, color: "var(--text)", marginBottom: 8, fontStyle: "italic" }}>
              AI Optimizer Note: {review.llm_notes}
            </div>
          )}

          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 8 }}>
            {review.checks.map((c, idx) => {
              const color =
                c.status === "pass" ? "#34d399" : c.status === "warn" ? "#fbbf24" : "#f87171";
              return (
                <span
                  key={`${c.field}-${idx}`}
                  style={{
                    fontSize: 11,
                    padding: "2px 8px",
                    borderRadius: 999,
                    border: `1px solid ${color}`,
                    color,
                  }}
                >
                  {c.status === "pass" ? "✓" : c.status === "warn" ? "⚠" : "✕"} {c.field}: {c.message}
                </span>
              );
            })}
          </div>

          {review.recommendations.length > 0 && (
            <div>
              {review.recommendations.map((rec, i) => (
                <div key={i} style={{ fontSize: 11, color: "var(--muted)", marginBottom: 2 }}>
                  → {rec}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
