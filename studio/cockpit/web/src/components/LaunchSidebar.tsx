import { useState, type FormEvent } from "react";
import { normalizeCoverName, studioApi } from "../api/client";
import type { RunSummary, StudioOptions, WorkflowMode } from "../types/studio";

interface LaunchSidebarProps {
  options: StudioOptions | null;
  runs: RunSummary[];
  activeThreadId: string | null;
  onSelectRun: (threadId: string) => void;
  onLaunch: (payload: Record<string, unknown>) => Promise<void>;
  notify: (msg: string) => void;
  onOpenMashupStudio?: () => void;
  onPermanentDeleteRun?: (threadId: string) => Promise<void>;
}

export function LaunchSidebar({
  options,
  runs,
  activeThreadId,
  onSelectRun,
  onLaunch,
  notify,
  onOpenMashupStudio,
  onPermanentDeleteRun,
}: LaunchSidebarProps) {
  const [userIntent, setUserIntent] = useState("");
  const [referenceQuery, setReferenceQuery] = useState("");
  const [mode, setMode] = useState<WorkflowMode>("create");
  const [category, setCategory] = useState("");
  const [inputAudioPath, setInputAudioPath] = useState("");
  const [pauseAfterRender, setPauseAfterRender] = useState(true);
  const [autoApprove, setAutoApprove] = useState(false);

  const [ovTitle, setOvTitle] = useState("");
  const [ovStyle, setOvStyle] = useState("");
  const [ovLang, setOvLang] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [ovBpm, setOvBpm] = useState("");
  const [ovDuration, setOvDuration] = useState("135");
  const [ovKey, setOvKey] = useState("");
  const [ovCover, setOvCover] = useState("");
  const [ovPrompt, setOvPrompt] = useState("");
  const [ovLyrics, setOvLyrics] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleSuggest() {
    if (!userIntent.trim()) {
      notify("Enter a Mood / Track Concept first");
      return;
    }
    setBusy(true);
    try {
      const res = await studioApi.suggestSpec({
        user_intent: userIntent.trim(),
        mode,
        category: category || undefined,
      });
      const s = res.spec || {};
      if (s.title) setOvTitle(s.title);
      if (s.style) setOvStyle(s.style);
      if (s.lang) setOvLang(s.lang);
      if (s.bpm) setOvBpm(String(s.bpm));
      if (s.duration) setOvDuration(String(s.duration));
      if (s.key) setOvKey(s.key);
      if (s.prompt) setOvPrompt(s.prompt);
      if (s.lyrics_text) setOvLyrics(s.lyrics_text);
      notify("Drafted fields & lyrics with AI");
    } catch (err) {
      notify(`AI Suggest failed: ${(err as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!userIntent.trim()) return;
    setBusy(true);
    try {
      const initialSpec: Record<string, unknown> = {};
      if (ovTitle.trim()) initialSpec.title = ovTitle.trim();
      if (ovStyle.trim()) initialSpec.style = ovStyle.trim();
      if (ovLang.trim()) initialSpec.lang = ovLang.trim();
      if (ovBpm.trim()) initialSpec.bpm = Number(ovBpm);
      if (ovDuration.trim()) initialSpec.duration = Number(ovDuration);
      if (ovKey.trim()) initialSpec.key = ovKey.trim();
      if (ovCover.trim()) initialSpec.cover_path = normalizeCoverName(ovCover);
      if (ovPrompt.trim()) initialSpec.prompt = ovPrompt.trim();
      if (ovLyrics.trim()) initialSpec.lyrics_text = ovLyrics.trim();

      await onLaunch({
        user_intent: userIntent.trim(),
        reference_query: referenceQuery.trim() || undefined,
        mode,
        input_audio_path: mode === "remix" ? inputAudioPath.trim() || undefined : undefined,
        auto_approve: autoApprove,
        pause_after_render: pauseAfterRender,
        initial_spec: Object.keys(initialSpec).length ? initialSpec : undefined,
      });
    } finally {
      setBusy(false);
    }
  }

  const styleLabelMap = new Map((options?.styles_catalog || []).map((s) => [s.id, s.label]));
  const sidebarStyles =
    mode === "remix"
      ? options?.remix_styles || options?.styles || []
      : mode === "mashup"
        ? options?.mashup_styles || options?.styles || []
        : options?.create_styles || options?.styles || [];
  const sidebarLangs =
    options?.languages_catalog && options.languages_catalog.length > 0
      ? options.languages_catalog.map((l) => ({ code: l.code, label: `${l.label} (${l.code})` }))
      : (options?.languages || ["en", "hi"]).map((c) => ({ code: c, label: c }));

  return (
    <aside>
      <div className="card">
        <h2>New Production Run</h2>
        <form onSubmit={handleSubmit}>
          <div className="field">
            <label>Mood / Track Concept</label>
            <textarea
              rows={2}
              value={userIntent}
              onChange={(e) => setUserIntent(e.target.value)}
              placeholder="e.g. Fast Om Mangalam shamanic psytrance phonk, 148 BPM"
              required
            />
          </div>
          <div className="field">
            <label>Trend / Reference Search (optional)</label>
            <input
              value={referenceQuery}
              onChange={(e) => setReferenceQuery(e.target.value)}
              placeholder="e.g. Sanatani phonk konnakol bass"
            />
          </div>
          <div className="grid-2">
            <div className="field">
              <label>Workflow</label>
              <select value={mode} onChange={(e) => setMode(e.target.value as WorkflowMode)}>
                <option value="create">Create (Original)</option>
                <option value="remix">Remix (Input Audio)</option>
                              <option value="mashup">Mashup (Multi-Song Vocals)</option>
              </select>
            </div>
            <div className="field">
              <label>Category / Goal</label>
              <select value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="">Auto-Detect</option>
                {(options?.categories || []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* MUSIC_STYLE_LANG_ROW */}
          <div className="grid-2" style={{ marginBottom: 8 }}>
            <div className="field" style={{ marginBottom: 0 }}>
              <label>Music Style</label>
              <select value={ovStyle} onChange={(e) => setOvStyle(e.target.value)}>
                <option value="">Auto (AI Pick Style)</option>
                {sidebarStyles.map((st) => (
                  <option key={st} value={st}>
                    {styleLabelMap.get(st) || st.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
            </div>
            <div className="field" style={{ marginBottom: 0 }}>
              <label>Language</label>
              <select value={ovLang} onChange={(e) => setOvLang(e.target.value)}>
                <option value="">Auto (Concept)</option>
                {sidebarLangs.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {mode === "mashup" && (
            <div
              style={{
                marginBottom: 8,
                padding: 8,
                borderRadius: 8,
                border: "1px solid var(--accent-2)",
                background: "rgba(56, 189, 248, 0.08)",
                fontSize: 12,
              }}
            >
              <div style={{ marginBottom: 6, color: "var(--text)" }}>
                Mix vocals &amp; lyrics from 2–5 songs with BPM/Key lock &amp; auto YouTube SEO:
              </div>
              <button
                type="button"
                className="primary"
                style={{ width: "100%" }}
                onClick={() => onOpenMashupStudio?.()}
              >
                🎛️ Open Multi-Song Vocal Mashup &amp; Style Studio
              </button>
            </div>
          )}

          {mode === "remix" && (
            <div className="field">
              <label>Input Audio Path</label>
              <input
                value={inputAudioPath}
                onChange={(e) => setInputAudioPath(e.target.value)}
                placeholder="input/song.mp3"
              />
            </div>
          )}

          <button
            type="button"
            style={{ width: "100%", marginBottom: 8 }}
            disabled={busy}
            onClick={handleSuggest}
          >
            ✨ AI Suggest Fields &amp; Lyrics
          </button>

          <details style={{ marginBottom: 8 }}>
            <summary style={{ cursor: "pointer", fontSize: 12, color: "var(--accent-2)" }}>
              Customize Fields Before Launch (Optional)
            </summary>
            <div style={{ marginTop: 8 }}>
              <div className="grid-2">
                <div className="field">
                  <label>Title</label>
                  <input value={ovTitle} onChange={(e) => setOvTitle(e.target.value)} placeholder="Auto" />
                </div>
                <div className="field">
                  <label>Style Preset</label>
                  <input
                    value={ovStyle}
                    onChange={(e) => setOvStyle(e.target.value)}
                    list="reactStylesList"
                    placeholder="Select or type..."
                  />
                </div>
                <div className="field">
                  <label>BPM</label>
                  <input type="number" min={60} max={220} value={ovBpm} onChange={(e) => setOvBpm(e.target.value)} placeholder="148" />
                </div>
                <div className="field">
                  <label>Duration (sec)</label>
                  <input type="number" min={30} max={300} value={ovDuration} onChange={(e) => setOvDuration(e.target.value)} />
                </div>
              </div>
              <div className="field">
                <label>Key</label>
                <input value={ovKey} onChange={(e) => setOvKey(e.target.value)} list="reactKeysList" placeholder="G minor" />
              </div>
              <div className="field">
                <label>Cover Filename (from cover_image/)</label>
                <input value={ovCover} onChange={(e) => setOvCover(e.target.value)} placeholder="gym_cover.png" />
              </div>
              <div className="field">
                <label>Prompt (--prompt)</label>
                <textarea rows={2} value={ovPrompt} onChange={(e) => setOvPrompt(e.target.value)} placeholder="Auto" />
              </div>
              <div className="field">
                <label>Lyrics</label>
                <textarea rows={3} value={ovLyrics} onChange={(e) => setOvLyrics(e.target.value)} placeholder="Auto" />
              </div>
            </div>
          </details>

          <label className="check-inline">
            <input
              type="checkbox"
              checked={pauseAfterRender}
              onChange={(e) => setPauseAfterRender(e.target.checked)}
            />
            <span>Post-Approval Gate (Audition &amp; AI Fix)</span>
          </label>
          <label className="check-inline">
            <input
              type="checkbox"
              checked={autoApprove}
              onChange={(e) => setAutoApprove(e.target.checked)}
            />
            <span>Auto-Approve All</span>
          </label>

          <button type="submit" className="primary" style={{ width: "100%", marginTop: 6 }} disabled={busy}>
            Launch Orchestrator
          </button>
        </form>
      </div>

      <div className="card">
        <h2>Runs &amp; History ({runs.length})</h2>
        <div className="run-list">
          {runs.length === 0 && <div style={{ color: "var(--muted)" }}>No runs yet.</div>}
          {runs.map((r) => (
            <div
              key={r.thread_id}
              style={{ display: "flex", flexDirection: "column", gap: 4, marginBottom: 6 }}
            >
              <div
              className={`run-item ${activeThreadId === r.thread_id ? "active" : ""}`}
              onClick={() => onSelectRun(r.thread_id)}
            >
              <div className="run-item-top">
                <span className="run-title" title={r.title || r.slug}>
                  {r.title || r.slug || r.thread_id}
                </span>
              </div>
              <div className="run-meta">
                <span className={`badge ${r.status}`}>{r.status}</span>
                <span>
                  {r.pre_score != null ? `Pre:${r.pre_score}` : ""}{" "}
                  {r.post_score != null ? `Post:${r.post_score}` : ""}
                </span>
              </div>
            </div>
              {/* PERM_DELETE_ROW_CONTROLS */}
              {onPermanentDeleteRun && (
                confirmDeleteId === r.thread_id ? (
                  <div
                    onClick={(e) => e.stopPropagation()}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 6,
                      padding: "6px 8px",
                      borderRadius: 6,
                      border: "1px solid rgba(239, 68, 68, 0.55)",
                      background: "rgba(127, 29, 29, 0.28)",
                      fontSize: 11,
                    }}
                  >
                    <span style={{ color: "#fca5a5" }}>
                      Delete run + ALL versions permanently?
                    </span>
                    <div style={{ display: "flex", gap: 4 }}>
                      <button
                        type="button"
                        disabled={deletingId === r.thread_id}
                        onClick={async (e) => {
                          e.stopPropagation();
                          setDeletingId(r.thread_id);
                          try {
                            await onPermanentDeleteRun(r.thread_id);
                          } finally {
                            setDeletingId(null);
                            setConfirmDeleteId(null);
                          }
                        }}
                        style={{
                          padding: "2px 7px",
                          fontSize: 11,
                          background: "#dc2626",
                          borderColor: "#ef4444",
                          color: "#fff",
                        }}
                      >
                        {deletingId === r.thread_id ? "Deleting..." : "Confirm"}
                      </button>
                      <button
                        type="button"
                        disabled={deletingId === r.thread_id}
                        onClick={(e) => {
                          e.stopPropagation();
                          setConfirmDeleteId(null);
                        }}
                        style={{ padding: "2px 7px", fontSize: 11 }}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : (
                  <div style={{ display: "flex", justifyContent: "flex-end" }}>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setConfirmDeleteId(r.thread_id);
                      }}
                      style={{
                        padding: "2px 7px",
                        fontSize: 10,
                        color: "#fca5a5",
                        borderColor: "rgba(239, 68, 68, 0.35)",
                        background: "transparent",
                      }}
                      title="Permanently delete this run and ALL related versions (v1..vN) from disk, checkpoints, and history"
                    >
                      🗑 Permanent Delete (All Versions)
                    </button>
                  </div>
                )
              )}
            </div>
          ))}
        </div>
      </div>
    </aside>
  );
}
