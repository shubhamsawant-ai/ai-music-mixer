import { useEffect, useState } from "react";
import { sessionV2Api, type CreateSessionPayload } from "../api/sessionV2Client";
import { ApprovalGateCard } from "../components/shared/ApprovalGateCard";
import { DirectorBar } from "../components/shared/DirectorBar";
import type {
  CockpitPageId,
  DirtyStatus,
  IntakePreviewResult,
  CreationMode,
  ReferenceMode,
  SessionManifest,
} from "../types/sessionV2";
import type { StudioOptions, VocalLibraryItem } from "../types/studio";

interface StudioCommandPageProps {
  options: StudioOptions | null;
  session: SessionManifest | null;
  dirtyStatus: DirtyStatus | null;
  vocals: VocalLibraryItem[];
  busy: boolean;
  onCreateSession: (payload: CreateSessionPayload) => Promise<void>;
  onDirectorCommand: (instruction: string, targetSectionId?: string | null) => Promise<void>;
  onPatchSpec: (specUpdates: Record<string, unknown>) => Promise<void>;
  onRecheck: () => Promise<void>;
  onApprove: (opts: { apply_ai_patch: boolean; override: boolean; note: string }) => Promise<void>;
  onRender: (opts: { force_full_regen?: boolean }) => Promise<void>;
  onNavigate: (page: CockpitPageId) => void;
  notify: (msg: string) => void;
}

export function StudioCommandPage({
  options,
  session,
  dirtyStatus,
  vocals,
  busy,
  onCreateSession,
  onDirectorCommand,
  onPatchSpec,
  onRecheck,
  onApprove,
  onRender,
  onNavigate,
  notify,
}: StudioCommandPageProps) {
  // Intake form state (works for New Idea, YouTube URL, Local Audio, or Hybrid)
  const [showNewForm, setShowNewForm] = useState(!session);
  const [intakeTab, setIntakeTab] = useState<"new_idea" | "youtube" | "local" | "hybrid">("new_idea");
  const [concept, setConcept] = useState("");
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const [selectedLocals, setSelectedLocals] = useState<string[]>([]);
  const [refMode, setRefMode] = useState<ReferenceMode>("original_idea");
  const [creationMode, setCreationMode] = useState<CreationMode>("ai_script");
  const [attachedLyrics, setAttachedLyrics] = useState("");
  const [style, setStyle] = useState("");
  const [language, setLanguage] = useState("");
  const [targetDuration, setTargetDuration] = useState(180);
  const [masterBpm, setMasterBpm] = useState("");
  const [masterKey, setMasterKey] = useState("");
  const [downloadYtAudio, setDownloadYtAudio] = useState(false);
  const [extractStems, setExtractStems] = useState(false);
  const [skipLyrics, setSkipLyrics] = useState(false);
  const [preview, setPreview] = useState<IntakePreviewResult | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);

  // Pro Inspector editable state synced with active SessionManifest
  const [showInspector, setShowInspector] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editStyle, setEditStyle] = useState("");
  const [editLang, setEditLang] = useState("en");
  const [editBpm, setEditBpm] = useState("124");
  const [editKey, setEditKey] = useState("A minor");
  const [editDur, setEditDur] = useState("180");
  const [editLufs, setEditLufs] = useState("-10");
  const [editVoiceType, setEditVoiceType] = useState<"male" | "female" | "duet" | "instrumental">("female");
  const [editVoiceDesc, setEditVoiceDesc] = useState("");
  const [editPrompt, setEditPrompt] = useState("");
  const [editLyrics, setEditLyrics] = useState("");

  useEffect(() => {
    if (!session) {
      setShowNewForm(true);
      return;
    }
    setEditTitle(session.spec.title);
    setEditStyle(session.spec.style);
    setEditLang(session.spec.language);
    setEditBpm(String(session.spec.master_bpm));
    setEditKey(session.spec.master_key);
    setEditDur(String(session.spec.target_duration_sec));
    setEditLufs(String(session.spec.target_lufs));
    setEditVoiceType(session.spec.voice_type);
    setEditVoiceDesc(session.spec.voice_description);
    setEditPrompt(session.spec.music_prompt);
    setEditLyrics(session.spec.lyrics_text);
  }, [session]);

  function selectIntakeTab(next: "new_idea" | "youtube" | "local" | "hybrid") {
    setIntakeTab(next);
    setPreview(null);
    if (next === "new_idea") setRefMode("original_idea");
    else if (next === "youtube") setRefMode("vibe_reference");
    else if (next === "local") setRefMode("extract_stems");
    else setRefMode("hybrid_vibe_and_stems");
  }

  function buildIntakePayload(): CreateSessionPayload {
    const useYt = intakeTab === "youtube" || intakeTab === "hybrid";
    const useLoc = intakeTab === "local" || intakeTab === "hybrid";
    return {
      concept: concept.trim(),
      youtube_url: useYt && youtubeUrl.trim() ? youtubeUrl.trim() : null,
      local_audio_paths: useLoc ? selectedLocals : [],
      reference_mode: refMode,
      style: style || null,
      language: language || null,
      master_bpm: masterBpm.trim() ? Number(masterBpm) : null,
      master_key: masterKey.trim() || null,
      workflow_intent: useLoc && selectedLocals.length === 1 && intakeTab === "local" ? "remix" : (useLoc && selectedLocals.length >= 2 ? "mashup" : "original"),
      creation_mode: creationMode,
      target_duration_sec: useLoc && selectedLocals.length > 0 ? null : targetDuration,
      lyrics_text: creationMode === "attached_lyrics" ? attachedLyrics.trim() : null,
      download_youtube_audio: useYt && downloadYtAudio,
      extract_stems: extractStems,
      skip_lyrics: skipLyrics,
    };
  }

  async function handlePreviewIntake() {
    setPreviewBusy(true);
    try {
      const res = await sessionV2Api.previewIntake(buildIntakePayload());
      setPreview(res);
      notify(
        `Intake analyzed: ${res.suggested_spec.title} · ${res.suggested_spec.style_label} · ${res.suggested_spec.master_bpm} BPM`,
      );
    } catch (err) {
      notify(`Intake preview failed: ${(err as Error).message}`);
    } finally {
      setPreviewBusy(false);
    }
  }

  async function handleCreateSubmit() {
    const payload = buildIntakePayload();
    if (!payload.concept && !payload.youtube_url && !(payload.local_audio_paths || []).length) {
      notify("Enter a musical idea, paste a YouTube reference link, or pick a local vocal track.");
      return;
    }
    await onCreateSession(payload);
    setShowNewForm(false);
    setPreview(null);
  }

  async function handleSaveInspector() {
    await onPatchSpec({
      title: editTitle.trim(),
      style: editStyle,
      language: editLang,
      master_bpm: Number(editBpm) || 124,
      master_key: editKey.trim() || "A minor",
      target_duration_sec: Number(editDur) || 180,
      target_lufs: Number(editLufs) || -10,
      voice_type: editVoiceType,
      voice_description: editVoiceDesc.trim(),
      music_prompt: editPrompt.trim(),
      lyrics_text: editLyrics,
    });
  }

  const allStyles = options?.styles_catalog || [];
  const allLangs = options?.languages_catalog || [];

  return (
    <div className="v2-page">
      {/* Start New Creation / Reference Intake Card */}
      <div className="card">
        <h3>
          <span>Start New Track · Original Idea, YouTube Reference, or Local Audio</span>
          {session && (
            <button type="button" onClick={() => setShowNewForm((v) => !v)}>
              {showNewForm ? "Hide Intake" : "+ New Session"}
            </button>
          )}
        </h3>

        {showNewForm && (
          <>
            <div className="btn-row" style={{ marginBottom: 12, flexWrap: "wrap" }}>
              <button
                type="button"
                className={intakeTab === "new_idea" ? "primary" : ""}
                onClick={() => selectIntakeTab("new_idea")}
              >
                💡 Brand-New Original Idea
              </button>
              <button
                type="button"
                className={intakeTab === "youtube" ? "primary" : ""}
                onClick={() => selectIntakeTab("youtube")}
              >
                🎬 YouTube Reference Link
              </button>
              <button
                type="button"
                className={intakeTab === "local" ? "primary" : ""}
                onClick={() => selectIntakeTab("local")}
              >
                🎙 Local Song / Vocal (`vocal/`)
              </button>
              <button
                type="button"
                className={intakeTab === "hybrid" ? "primary" : ""}
                onClick={() => selectIntakeTab("hybrid")}
              >
                🔀 Hybrid (Link Vibe + Local Vocals)
              </button>
            </div>

            <div className="field">
              <label>
                {intakeTab === "new_idea"
                  ? "Musical Concept, Emotion, Groove & Story (free-hand)"
                  : "Creative Direction / Mood / Twist (optional alongside reference)"}
              </label>
              <textarea
                rows={3}
                value={concept}
                onChange={(e) => setConcept(e.target.value)}
                placeholder="e.g. Heartfelt midnight rain Hinglish Sufi deep house journey about chasing dreams, warm bansuri flute & intimate chorus, 122 BPM, D minor, 3 minutes"
              />
            </div>

            {(intakeTab === "youtube" || intakeTab === "hybrid") && (
              <div
                style={{
                  padding: 10,
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "#0a101d",
                  marginBottom: 10,
                }}
              >
                <div className="grid-2">
                  <div className="field" style={{ marginBottom: 0 }}>
                    <label>YouTube Link (auto-sanitized, never leaks into title/slug)</label>
                    <input
                      value={youtubeUrl}
                      onChange={(e) => setYoutubeUrl(e.target.value)}
                      placeholder="https://www.youtube.com/watch?v=..."
                    />
                  </div>
                  <div className="field" style={{ marginBottom: 0 }}>
                    <label>How should Studio use this YouTube link?</label>
                    <select value={refMode} onChange={(e) => setRefMode(e.target.value as ReferenceMode)}>
                      <option value="vibe_reference">Option 1: Analyze Vibe / Mood / Instrumentation (Original)</option>
                      <option value="extract_stems">Option 2: Extract Vocals / Stems for Remix / Mashup</option>
                      <option value="hybrid_vibe_and_stems">Option 3: Both (Vibe DNA + Extracted Stems)</option>
                    </select>
                  </div>
                </div>
                {refMode !== "vibe_reference" && (
                  <div style={{ display: "flex", gap: 16, marginTop: 8, fontSize: 12, flexWrap: "wrap" }}>
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
                      <input
                        type="checkbox"
                        style={{ width: "auto" }}
                        checked={downloadYtAudio}
                        onChange={(e) => setDownloadYtAudio(e.target.checked)}
                      />
                      Pull audio via local <code>yt-dlp</code> into <code>vocal/youtube/</code> (falls back gracefully if unavailable)
                    </label>
                    <label style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
                      <input
                        type="checkbox"
                        style={{ width: "auto" }}
                        checked={extractStems}
                        onChange={(e) => setExtractStems(e.target.checked)}
                      />
                      Run Demucs stem separation on intake
                    </label>
                  </div>
                )}
              </div>
            )}

            {(intakeTab === "local" || intakeTab === "hybrid") && (
              <div
                style={{
                  padding: 10,
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "#0a101d",
                  marginBottom: 10,
                }}
              >
                <div style={{ fontSize: 11, fontWeight: 700, color: "#7dd3fc", marginBottom: 6 }}>
                  SELECT LOCAL TRACKS FROM vocal/ ({selectedLocals.length} selected)
                </div>
                {vocals.length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--muted)" }}>
                    No tracks in <code>vocal/</code> yet. Upload songs on the{" "}
                    <button
                      type="button"
                      style={{ padding: "2px 6px", fontSize: 11 }}
                      onClick={() => onNavigate("vocals")}
                    >
                      Vocals &amp; Mashup
                    </button>{" "}
                    page.
                  </div>
                ) : (
                  <div className="v2-chip-row">
                    {vocals.map((v) => {
                      const active = selectedLocals.includes(v.path);
                      return (
                        <button
                          key={v.id}
                          type="button"
                          className="v2-chip"
                          style={
                            active
                              ? { borderColor: "#38bdf8", background: "rgba(56,189,248,0.18)", color: "#e2e8f0" }
                              : undefined
                          }
                          onClick={() =>
                            setSelectedLocals((prev) =>
                              prev.includes(v.path) ? prev.filter((x) => x !== v.path) : [...prev, v.path],
                            )
                          }
                        >
                          {active ? "✓ " : "+ "}
                          {v.label} {v.bpm ? `(${v.bpm} BPM)` : ""}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 10, marginBottom: 10 }}>
              <div className="field" style={{ marginBottom: 0 }}>
                <label>Music Style</label>
                <select value={style} onChange={(e) => setStyle(e.target.value)}>
                  <option value="">Auto-Detect from Concept</option>
                  {allStyles.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.label} ({s.default_bpm} BPM)
                    </option>
                  ))}
                </select>
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                <label>Language</label>
                <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                  <option value="">Auto-Detect from Concept</option>
                  {allLangs.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.label} ({l.code})
                    </option>
                  ))}
                </select>
              </div>
              {intakeTab === "new_idea" && (
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Creation Mode</label>
                  <select
                    value={creationMode}
                    onChange={(e) => {
                      const cm = e.target.value as CreationMode;
                      setCreationMode(cm);
                      setSkipLyrics(cm === "instrumental_only");
                    }}
                  >
                    <option value="ai_script">✨ AI Write Script / Lyrics + Music</option>
                    <option value="instrumental_only">🎹 Instrumental / Music Only</option>
                    <option value="attached_lyrics">📝 Attach My Script / Lyrics</option>
                  </select>
                </div>
              )}

              <div className="field" style={{ marginBottom: 0 }}>
                <label>{intakeTab === "local" && selectedLocals.length > 0 ? "Duration (Auto-Locked / N/A)" : "Target Flow Duration"}</label>
                <select value={targetDuration} onChange={(e) => setTargetDuration(Number(e.target.value))}>
                  <option value={120}>~2 Min (120s)</option>
                  <option value={180}>~3 Min Single Flow (180s · Default)</option>
                  <option value={210}>~3.5 Min Extended (210s)</option>
                  <option value={240}>~4 Min Club / Journey (240s)</option>
                </select>
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                <label>BPM Override (optional)</label>
                <input value={masterBpm} onChange={(e) => setMasterBpm(e.target.value)} placeholder="Auto" />
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                <label>Key Override (optional)</label>
                <input value={masterKey} onChange={(e) => setMasterKey(e.target.value)} placeholder="Auto (e.g. D minor)" />
              </div>
            </div>

            <div style={{ display: "flex", gap: 16, marginBottom: 10, fontSize: 12, flexWrap: "wrap" }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
                <input
                  type="checkbox"
                  style={{ width: "auto" }}
                  checked={skipLyrics}
                  onChange={(e) => setSkipLyrics(e.target.checked)}
                />
                Skip Lyrics &amp; Bypass Judge <code>lyrics_prosody</code> check
              </label>
            </div>

            <div className="btn-row" style={{ flexWrap: "wrap" }}>
              <button type="button" disabled={previewBusy || busy} onClick={() => void handlePreviewIntake()}>
                {previewBusy ? "Analyzing..." : "🔍 Preview Intake Analysis"}
              </button>
              <button type="button" className="primary" disabled={busy} onClick={() => void handleCreateSubmit()}>
                {busy ? "Building Session..." : "✨ Create Session & Run Analyze → Judge → AI Update"}
              </button>
            </div>

            {preview && (
              <div
                style={{
                  marginTop: 10,
                  padding: 10,
                  borderRadius: 8,
                  border: "1px solid rgba(56,189,248,0.4)",
                  background: "#0a101d",
                  fontSize: 12,
                }}
              >
                <strong style={{ color: "#7dd3fc" }}>
                  INTAKE PREVIEW: {preview.suggested_spec.title} ({preview.suggested_spec.slug})
                </strong>
                <div style={{ color: "var(--muted)", marginTop: 4 }}>
                  Type: {preview.intake.intake_type} · Mode: {preview.intake.reference_mode} · Workflow:{" "}
                  {preview.suggested_spec.workflow_intent} · Style: {preview.suggested_spec.style_label} · Language:{" "}
                  {preview.suggested_spec.language_label} · {preview.suggested_spec.master_bpm} BPM ·{" "}
                  {preview.suggested_spec.master_key} · {preview.suggested_spec.target_duration_sec}s
                </div>
                {preview.intake.warnings.map((w, i) => (
                  <div key={i} style={{ color: "#fbbf24", fontSize: 11, marginTop: 4 }}>
                    ⚠ {w}
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>

      {/* Active Session Command Surface */}
      {session && (
        <>
          <DirectorBar
            sessionTitle={session.spec.title}
            sections={session.sections}
            busy={busy}
            onExecute={onDirectorCommand}
          />

          <ApprovalGateCard
            session={session}
            dirtyStatus={dirtyStatus}
            busy={busy}
            onRecheck={onRecheck}
            onApprove={onApprove}
            onRender={onRender}
          />

          {/* Always-Accessible Render & Release / Video CTA Bar */}
          <div
            className="card"
            style={{
              padding: "10px 14px",
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 10,
              borderColor: "rgba(56, 189, 248, 0.35)",
            }}
          >
            <div style={{ fontSize: 12 }}>
              <strong>Render &amp; Video Flow:</strong>{" "}
              <span style={{ color: "var(--muted)" }}>
                Stage <code>{session.gate_stage}</code> ·{" "}
                {session.approved_for_render ? "Approved for render" : "Will auto-approve & render on click"}
              </span>
            </div>
            <div className="btn-row" style={{ flexWrap: "wrap", margin: 0 }}>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => {
                  void (async () => {
                    if (!session.approved_for_render) {
                      await onApprove({
                        apply_ai_patch: false,
                        override: session.judge?.passed === false,
                        note: "Quick-approved from Render CTA",
                      });
                    }
                    await onRender({ force_full_regen: false });
                  })();
                }}
              >
                {busy ? "Rendering..." : "🚀 Render Audio / New Version"}
              </button>
              <button type="button" onClick={() => onNavigate("release")}>
                🎬 Create Video &amp; Finalize Release →
              </button>
            </div>
          </div>

          {/* Quick Jump Actions */}
          <div className="btn-row" style={{ flexWrap: "wrap" }}>
            <button type="button" onClick={() => setShowInspector((v) => !v)}>
              {showInspector ? "Hide Pro Spec & Lyrics Inspector" : "🎛 Open Pro Spec & Lyrics Inspector"}
            </button>
            <button type="button" onClick={() => onNavigate("arrange")}>
              🎚 Open Timeline, Partial Timeframe &amp; Verified FX ({session.master_fx.length} Master FX) →
            </button>
            <button type="button" onClick={() => onNavigate("release")}>
              🚀 Open Release Desk (Video + SEO + Metadata) →
            </button>
          </div>

          {/* Collapsible Pro Inspector */}
          {showInspector && (
            <div className="card">
              <h3>
                <span>Pro Spec &amp; Lyrics Inspector (Single Source of Truth: session.json)</span>
                <button type="button" className="primary" disabled={busy} onClick={() => void handleSaveInspector()}>
                  💾 Save Manual Edits &amp; Re-Run Analyze → Judge
                </button>
              </h3>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 10 }}>
                <div className="field">
                  <label>Title</label>
                  <input value={editTitle} onChange={(e) => setEditTitle(e.target.value)} />
                </div>
                <div className="field">
                  <label>Style Preset</label>
                  <select value={editStyle} onChange={(e) => setEditStyle(e.target.value)}>
                    {allStyles.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Language</label>
                  <select value={editLang} onChange={(e) => setEditLang(e.target.value)}>
                    {allLangs.map((l) => (
                      <option key={l.code} value={l.code}>
                        {l.label} ({l.code})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Master BPM</label>
                  <input value={editBpm} onChange={(e) => setEditBpm(e.target.value)} />
                </div>
                <div className="field">
                  <label>Master Key</label>
                  <input value={editKey} onChange={(e) => setEditKey(e.target.value)} />
                </div>
                <div className="field">
                  <label>Duration (sec)</label>
                  <input value={editDur} onChange={(e) => setEditDur(e.target.value)} />
                </div>
                <div className="field">
                  <label>Target LUFS</label>
                  <input value={editLufs} onChange={(e) => setEditLufs(e.target.value)} />
                </div>
                <div className="field">
                  <label>Voice Type</label>
                  <select
                    value={editVoiceType}
                    onChange={(e) => setEditVoiceType(e.target.value as "male" | "female" | "duet" | "instrumental")}
                  >
                    <option value="female">Female</option>
                    <option value="male">Male</option>
                    <option value="duet">Duet</option>
                    <option value="instrumental">Instrumental</option>
                  </select>
                </div>
              </div>

              <div className="field">
                <label>Voice Description &amp; Intimacy Cues</label>
                <input value={editVoiceDesc} onChange={(e) => setEditVoiceDesc(e.target.value)} />
              </div>

              <div className="field">
                <label>Music Production Prompt</label>
                <textarea rows={3} value={editPrompt} onChange={(e) => setEditPrompt(e.target.value)} />
              </div>

              <div className="field">
                <label>Lyrics &amp; Section Arrangement</label>
                <textarea rows={8} value={editLyrics} onChange={(e) => setEditLyrics(e.target.value)} />
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
