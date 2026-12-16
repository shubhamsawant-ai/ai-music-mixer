import { useEffect, useState } from "react";
import { studioApi } from "../api/client";
import type { RunDetail, TrackSpec, YouTubeSeoKit } from "../types/studio";

interface SeoAndLogCardsProps {
  detail: RunDetail;
  spec: TrackSpec;
  selectedVersion: number;
  liveEvents: string[];
  onSeoDetailSynced: (detail: RunDetail) => void;
  onSendToThumbnail: (hook: string, badge: string) => void;
  notify: (msg: string) => void;
}

function scoreTone(total: number): { color: string; border: string; bg: string } {
  if (total >= 80) {
    return { color: "#34d399", border: "rgba(16, 185, 129, 0.5)", bg: "rgba(16, 185, 129, 0.12)" };
  }
  if (total >= 60) {
    return { color: "#fbbf24", border: "rgba(245, 158, 11, 0.5)", bg: "rgba(245, 158, 11, 0.12)" };
  }
  return { color: "#f87171", border: "rgba(239, 68, 68, 0.5)", bg: "rgba(239, 68, 68, 0.12)" };
}

export function SeoAndLogCards({
  detail,
  spec,
  selectedVersion,
  liveEvents,
  onSeoDetailSynced,
  onSendToThumbnail,
  notify,
}: SeoAndLogCardsProps) {
  const [seo, setSeo] = useState<YouTubeSeoKit | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [hashtagsText, setHashtagsText] = useState("");
  const [thumbHook, setThumbHook] = useState("");
  const [thumbBadge, setThumbBadge] = useState("");
  const [busyGen, setBusyGen] = useState(false);
  const [busyImprove, setBusyImprove] = useState(false);
  const [busySave, setBusySave] = useState(false);

  const allEvents = [...(detail.state?.events || []), ...liveEvents];

  function hydrateFields(kit: YouTubeSeoKit | null) {
    setSeo(kit);
    setSearchQuery(kit?.search_query || "");
    setTitle(kit?.title || "");
    setDescription(kit?.description || "");
    setTagsText(Array.isArray(kit?.tags) ? kit.tags.join(", ") : "");
    setHashtagsText(Array.isArray(kit?.hashtags) ? kit.hashtags.join(" ") : "");
    setThumbHook(kit?.thumbnail_hook || "");
    setThumbBadge(kit?.thumbnail_badge || "");
  }

  // Sync SEO fields whenever active thread or selectedVersion changes
  useEffect(() => {
    let cancelled = false;
    const byVer = detail.state?.seo_by_version || {};
    const localKit = byVer[String(selectedVersion)] || detail.state?.seo_report || null;
    hydrateFields(localKit);

    studioApi
      .getSeo(detail.thread_id, selectedVersion)
      .then((res) => {
        if (!cancelled && res.seo_report) {
          hydrateFields(res.seo_report);
        }
      })
      .catch(() => {
        // keep hydrated state
      });

    return () => {
      cancelled = true;
    };
  }, [detail.thread_id, selectedVersion, detail.state?.seo_report, detail.state?.seo_by_version]);

  function copy(label: string, text: string) {
    if (!text.trim()) {
      notify(`Nothing to copy for ${label}`);
      return;
    }
    navigator.clipboard.writeText(text).then(() => notify(`Copied ${label}`));
  }

  async function handleGenerate(improveExisting: boolean) {
    if (improveExisting) setBusyImprove(true);
    else setBusyGen(true);
    try {
      notify(
        improveExisting
          ? `Improving YouTube SEO for v${selectedVersion}...`
          : `Searching trends & preparing YouTube SEO for v${selectedVersion}...`,
      );
      const res = await studioApi.generateSeo(detail.thread_id, {
        version: selectedVersion,
        search_query: searchQuery.trim() || undefined,
        spec,
        improve_existing: improveExisting,
      });
      hydrateFields(res.seo_report);
      if (res.detail) onSeoDetailSynced(res.detail);
      const sc = res.seo_report.seo_score;
      notify(
        `YouTube SEO ready for v${selectedVersion} — Score: ${sc?.total_score ?? "—"}/100 (${sc?.grade ?? "—"})`,
      );
    } catch (err) {
      notify(`SEO generation failed: ${(err as Error).message}`);
    } finally {
      setBusyGen(false);
      setBusyImprove(false);
    }
  }

  async function handleSaveEdits() {
    setBusySave(true);
    try {
      const tagsArr = tagsText
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      const hashesArr = hashtagsText
        .split(/[\s,]+/)
        .map((h) => h.trim())
        .filter(Boolean);
      const res = await studioApi.saveSeo(detail.thread_id, {
        version: selectedVersion,
        search_query: searchQuery.trim(),
        keywords_used: seo?.keywords_used || [],
        title,
        description,
        tags: tagsArr,
        hashtags: hashesArr,
        alternate_titles: seo?.alternate_titles || [],
        chapters: seo?.chapters || [],
        thumbnail_hook: thumbHook,
        thumbnail_badge: thumbBadge,
      });
      hydrateFields(res.seo_report);
      if (res.detail) onSeoDetailSynced(res.detail);
      notify(
        `Saved SEO edits for v${selectedVersion} (Score: ${res.seo_report.seo_score?.total_score ?? "—"}/100)`,
      );
    } catch (err) {
      notify(`Save SEO failed: ${(err as Error).message}`);
    } finally {
      setBusySave(false);
    }
  }

  const score = seo?.seo_score;
  const tone = score ? scoreTone(score.total_score) : null;
  const titleLen = title.trim().length;
  const titleSweetSpot = titleLen >= 45 && titleLen <= 70;
  const liveTagChars = tagsText
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean)
    .join(", ").length;

  return (
    <>
      <div className="card">
        <h3>
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span>YouTube Release &amp; SEO Kit</span>
            <span className="ver-count-pill">v{selectedVersion}</span>
            {score && tone && (
              <span
                className="badge"
                style={{ color: tone.color, borderColor: tone.border, background: tone.bg }}
              >
                SEO Score: {score.total_score}/100 · Grade {score.grade}
              </span>
            )}
          </span>
          <div className="btn-row">
            <button type="button" onClick={() => copy("Title", title)}>Copy Title</button>
            <button type="button" onClick={() => copy("Description", description)}>Copy Description</button>
            <button type="button" onClick={() => copy("Tags", tagsText)}>Copy Tags</button>
            <button type="button" onClick={() => copy("Hashtags", hashtagsText)}>Copy Hashtags</button>
          </div>
        </h3>

        {/* Search & Prepare Toolbar */}
        <div className="version-toolbar" style={{ marginBottom: 12 }}>
          <div className="version-select-group">
            <input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Optional YouTube trend / keyword search query (e.g. hardstyle gym phonk 150 bpm)"
            />
          </div>
          <div className="btn-row">
            <button
              type="button"
              className="primary"
              disabled={busyGen || busyImprove}
              onClick={() => handleGenerate(false)}
            >
              {busyGen ? "Searching & Preparing..." : "🔍 Search & Prepare YouTube SEO"}
            </button>
            {score && (score.total_score < 90 || score.issues.length > 0) && (
              <button
                type="button"
                className="ok"
                disabled={busyGen || busyImprove}
                onClick={() => handleGenerate(true)}
              >
                {busyImprove ? "Improving..." : "✨ Improve SEO Score"}
              </button>
            )}
            <button
              type="button"
              disabled={busySave || (!title.trim() && !description.trim())}
              onClick={handleSaveEdits}
            >
              {busySave ? "Saving..." : "💾 Save Edits"}
            </button>
          </div>
        </div>

        {/* SEO Score Breakdown */}
        {score && (
          <div
            style={{
              marginBottom: 12,
              padding: 10,
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "#0c121e",
            }}
          >
            <div className="metric-grid" style={{ marginBottom: 8 }}>
              <div className="metric">
                <div className="k">Title CTR</div>
                <div className="v">{score.title_score} / 25</div>
              </div>
              <div className="metric">
                <div className="k">Keywords</div>
                <div className="v">{score.keyword_score} / 20</div>
              </div>
              <div className="metric">
                <div className="k">Description</div>
                <div className="v">{score.description_score} / 20</div>
              </div>
              <div className="metric">
                <div className="k">Tags</div>
                <div className="v">{score.tags_score} / 15</div>
              </div>
              <div className="metric">
                <div className="k">Packaging</div>
                <div className="v">{score.packaging_score} / 20</div>
              </div>
              <div className="metric">
                <div className="k">Tag Chars</div>
                <div className="v" style={{ color: liveTagChars > 500 ? "var(--danger)" : "inherit" }}>
                  {liveTagChars} / 500
                </div>
              </div>
            </div>

            {(seo?.keywords_used?.length ?? 0) > 0 && (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 8, alignItems: "center" }}>
                <span style={{ fontSize: 11, color: "var(--muted)" }}>Keywords:</span>
                {seo!.keywords_used!.map((kw) => (
                  <span key={kw} className="ver-count-pill">
                    {kw}
                  </span>
                ))}
              </div>
            )}

            {score.issues.length > 0 && (
              <div style={{ marginTop: 4 }}>
                {score.issues.map((iss, i) => (
                  <div key={i} style={{ fontSize: 11, color: "#fbbf24", marginBottom: 2 }}>
                    • {iss}
                  </div>
                ))}
              </div>
            )}
            {score.recommendations.length > 0 && (
              <div style={{ marginTop: 4 }}>
                {score.recommendations.slice(0, 3).map((rec, i) => (
                  <div key={i} style={{ fontSize: 11, color: "var(--muted)", marginBottom: 2 }}>
                    → {rec}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Editable Primary Title + Alternate Title Chips */}
        <div className="field">
          <label style={{ display: "flex", justifyContent: "space-between" }}>
            <span>Primary Title</span>
            <span style={{ fontFamily: "var(--mono)", color: titleSweetSpot ? "var(--ok)" : "var(--muted)" }}>
              {titleLen} / 100 {titleSweetSpot ? "(Optimal 45–70)" : "(Target 45–70)"}
            </span>
          </label>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Click 'Search & Prepare YouTube SEO' or type your title"
          />
        </div>

        {(seo?.alternate_titles?.length ?? 0) > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10, alignItems: "center" }}>
            <span style={{ fontSize: 11, color: "var(--muted)" }}>Alternate Titles (click to swap):</span>
            {seo!.alternate_titles!.map((alt, idx) => (
              <button
                key={idx}
                type="button"
                style={{ padding: "3px 8px", fontSize: 11, fontWeight: 500 }}
                onClick={() => {
                  setTitle(alt);
                  notify("Swapped Primary Title — click Save Edits to re-score & persist");
                }}
              >
                {alt}
              </button>
            ))}
          </div>
        )}

        <div className="field">
          <label>Description</label>
          <textarea
            rows={6}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="YouTube description with opening hook, chapters, CTA, and hashtags..."
          />
        </div>

        <div className="grid-2">
          <div className="field">
            <label style={{ display: "flex", justifyContent: "space-between" }}>
              <span>Tags (comma-separated)</span>
              <span style={{ fontFamily: "var(--mono)", color: liveTagChars > 500 ? "var(--danger)" : "var(--muted)" }}>
                {liveTagChars} / 500 chars
              </span>
            </label>
            <input
              value={tagsText}
              onChange={(e) => setTagsText(e.target.value)}
              placeholder="hardstyle, 150 bpm, workout music, MFX..."
            />
          </div>
          <div className="field">
            <label>Hashtags</label>
            <input
              value={hashtagsText}
              onChange={(e) => setHashtagsText(e.target.value)}
              placeholder="#MFX #Hardstyle #150BPM"
            />
          </div>
        </div>

        {/* Thumbnail Hooks Strip */}
        <div
          style={{
            marginTop: 8,
            padding: 10,
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "#0c121e",
          }}
        >
          <div className="btn-row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
            <span style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "var(--accent-2)" }}>
              Thumbnail Text Hooks
            </span>
            <button
              type="button"
              disabled={!thumbHook.trim() && !thumbBadge.trim()}
              onClick={() => onSendToThumbnail(thumbHook, thumbBadge)}
            >
              ↗ Send Hook to Thumbnail Generator
            </button>
          </div>
          <div className="grid-2">
            <div className="field" style={{ margin: 0 }}>
              <label>Hook Title</label>
              <input value={thumbHook} onChange={(e) => setThumbHook(e.target.value)} placeholder="THE HARDEST GYM MUSIC" />
            </div>
            <div className="field" style={{ margin: 0 }}>
              <label>Soft Info Badge</label>
              <input value={thumbBadge} onChange={(e) => setThumbBadge(e.target.value)} placeholder="150 BPM · HARDSTYLE" />
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <h3><span>Live Orchestrator Stream</span></h3>
        <div className="event-log">
          {allEvents.length ? allEvents.join("\n") : "Waiting for events..."}
        </div>
      </div>
    </>
  );
}
