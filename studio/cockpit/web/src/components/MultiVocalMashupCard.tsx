import { useEffect, useRef, useState } from "react";
import { studioApi } from "../api/client";
import type {
  MashupPlanResult,
  StudioOptions,
  VocalLibraryItem,
  VocalSourceSlot,
} from "../types/studio";

interface MultiVocalMashupCardProps {
  options: StudioOptions | null;
  onRegistryUpdated: () => Promise<void>;
  onMashupRendered: (threadId: string) => Promise<void>;
  notify: (msg: string) => void;
  forceOpen?: boolean;
}

export function MultiVocalMashupCard({
  options,
  onRegistryUpdated,
  onMashupRendered,
  notify,
  forceOpen,
}: MultiVocalMashupCardProps) {
  const [open, setOpen] = useState(Boolean(forceOpen));
  useEffect(() => { if (forceOpen) setOpen(true); }, [forceOpen]);
  const [tab, setTab] = useState<"mashup" | "registry">("mashup");

  // Multi-song mashup state
  const [vocals, setVocals] = useState<VocalLibraryItem[]>([]);
  const [title, setTitle] = useState("Desi Vocal Club Mashup");
  const [style, setStyle] = useState("bollywood_club_mashup");
  const [language, setLanguage] = useState("hinglish");
  const [masterBpm, setMasterBpm] = useState("");
  const [masterKey, setMasterKey] = useState("");
  const [backingMode, setBackingMode] = useState<"source_instrumental" | "none">("source_instrumental");
  const [customLyrics, setCustomLyrics] = useState("");
  const [seoQuery, setSeoQuery] = useState("");
  const [extractStems, setExtractStems] = useState(false);
  const [autoSeo, setAutoSeo] = useState(true);
  const [autoMeta, setAutoMeta] = useState(true);
  const [slots, setSlots] = useState<VocalSourceSlot[]>([]);
  const [plan, setPlan] = useState<MashupPlanResult | null>(null);
  const [busyUpload, setBusyUpload] = useState(false);
  const [busyPlan, setBusyPlan] = useState(false);
  const [busyRender, setBusyRender] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  // Dynamic Language & Style creator state
  const [newLangLabel, setNewLangLabel] = useState("");
  const [newLangCode, setNewLangCode] = useState("");
  const [newLangSeoKw, setNewLangSeoKw] = useState("");
  const [newLangHashtags, setNewLangHashtags] = useState("");

  const [newStyleLabel, setNewStyleLabel] = useState("");
  const [newStyleBpm, setNewStyleBpm] = useState("128");
  const [newStyleLufs, setNewStyleLufs] = useState("-9.0");
  const [newStyleTags, setNewStyleTags] = useState("");
  const [newStyleSeoKw, setNewStyleSeoKw] = useState("");
  const [busyReg, setBusyReg] = useState(false);

  async function refreshVocals() {
    try {
      const res = await studioApi.listVocals(false);
      setVocals(res.items || []);
    } catch {
      // ignore if vocal/ is empty
    }
  }

  useEffect(() => {
    if (open) refreshVocals();
  }, [open]);

  function addSourceToMashup(item: VocalLibraryItem) {
    const nextOffset = slots.length === 0 ? 0 : slots.length * 16;
    const role: VocalSourceSlot["role"] =
      slots.length === 0 ? "lead_vocal" : slots.length === 1 ? "hook_vocal" : "harmony_layer";
    setSlots((prev) => [
      ...prev,
      {
        source_path: item.path,
        label: item.label,
        role,
        use_stem: item.has_vocal_stem ? "vocals" : "full",
        start_sec: 0,
        end_sec: null,
        target_offset_sec: nextOffset,
        gain_db: 0,
        fade_sec: 0.35,
        detected_bpm: item.bpm ?? null,
        detected_key: item.key ?? null,
        source_duration_sec: item.duration_sec ?? null,
        lyrics_snippet: (item.lyric_lines || []).slice(0, 2).join(" / "),
        pulled_lines: (item.lyric_lines || []).slice(0, 2),
      },
    ]);
    notify(`Added '${item.label}' to Multi-Song Vocal Rack`);
  }

  async function handleUploadFile(file: File) {
    setBusyUpload(true);
    try {
      const dataUrl = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(new Error("Failed to read audio file"));
        reader.readAsDataURL(file);
      });
      const res = await studioApi.uploadVocal(file.name, dataUrl);
      setVocals(res.items || []);
      addSourceToMashup(res.item);
      notify(`Uploaded '${file.name}' (${res.item.bpm ?? "—"} BPM · ${res.item.key ?? "—"})`);
    } catch (err) {
      notify(`Vocal upload failed: ${(err as Error).message}`);
    } finally {
      setBusyUpload(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleAnalyzePlan() {
    if (slots.length === 0) {
      notify("Add at least 1 song (2+ for multi-song mashup) from the vocal library first.");
      return;
    }
    setBusyPlan(true);
    try {
      const res = await studioApi.planMashup({
        title,
        style,
        language,
        master_bpm: masterBpm.trim() ? Number(masterBpm) : null,
        master_key: masterKey.trim() || null,
        backing_mode: backingMode,
        custom_lyrics: customLyrics,
        sources: slots,
      });
      setPlan(res);
      notify(`Harmony plan ready: ${res.master_bpm} BPM · ${res.master_key} (${res.tracks.length} tracks)`);
    } catch (err) {
      notify(`Plan failed: ${(err as Error).message}`);
    } finally {
      setBusyPlan(false);
    }
  }

  async function handleRenderMashup() {
    if (slots.length === 0) {
      notify("Add song inputs before rendering a mashup.");
      return;
    }
    setBusyRender(true);
    try {
      notify(`Rendering multi-song vocal mashup '${title}' + binding YouTube SEO & Metadata...`);
      const res = await studioApi.renderMashup({
        title,
        style,
        language,
        master_bpm: masterBpm.trim() ? Number(masterBpm) : null,
        master_key: masterKey.trim() || null,
        backing_mode: backingMode,
        custom_lyrics: customLyrics,
        sources: slots,
        extract_stems_if_missing: extractStems,
        auto_generate_seo: autoSeo,
        auto_embed_metadata: autoMeta,
        search_query: seoQuery.trim() || undefined,
      });
      const sc = res.seo_report?.seo_score;
      notify(
        `Mashup v${res.version} rendered!${sc ? ` YouTube SEO Score: ${sc.total_score}/100 (${sc.grade})` : ""}`,
      );
      await onMashupRendered(res.thread_id);
    } catch (err) {
      notify(`Mashup render failed: ${(err as Error).message}`);
    } finally {
      setBusyRender(false);
    }
  }

  async function handleAddLanguage() {
    if (!newLangLabel.trim()) return;
    setBusyReg(true);
    try {
      const res = await studioApi.upsertLanguage({
        code: newLangCode.trim() || undefined,
        label: newLangLabel.trim(),
        seo_keywords: newLangSeoKw.trim() || undefined,
        seo_hashtags: newLangHashtags.trim() || undefined,
      });
      await onRegistryUpdated();
      setLanguage(res.language.code);
      setNewLangLabel("");
      setNewLangCode("");
      setNewLangSeoKw("");
      setNewLangHashtags("");
      notify(`Added dynamic language '${res.language.label}' (${res.language.code})`);
    } catch (err) {
      notify(`Add language failed: ${(err as Error).message}`);
    } finally {
      setBusyReg(false);
    }
  }

  async function handleAddStyle() {
    if (!newStyleLabel.trim()) return;
    setBusyReg(true);
    try {
      const res = await studioApi.upsertStyle({
        label: newStyleLabel.trim(),
        default_bpm: Number(newStyleBpm) || 128,
        target_lufs: Number(newStyleLufs) || -9.0,
        acestep_tags: newStyleTags.trim() || undefined,
        seo_keywords: newStyleSeoKw.trim() || undefined,
        modes: ["create", "remix", "mashup"],
      });
      await onRegistryUpdated();
      setStyle(res.style.id);
      setNewStyleLabel("");
      setNewStyleTags("");
      setNewStyleSeoKw("");
      notify(`Added dynamic style '${res.style.label}' (${res.style.id})`);
    } catch (err) {
      notify(`Add style failed: ${(err as Error).message}`);
    } finally {
      setBusyReg(false);
    }
  }

  const mashupStyles = options?.styles_catalog?.filter((s) => s.modes.includes("mashup")) || [];
  const langCatalog = options?.languages_catalog || [];

  return (
    <div className="card">
      <h3>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span>Multi-Song Vocal &amp; Lyrics Mashup Studio + Dynamic Languages/Styles</span>
          <span className="ver-count-pill">{langCatalog.length || options?.languages?.length || 17} Langs</span>
          <span className="ver-count-pill">{mashupStyles.length || 12} Vocal-Mix Styles</span>
        </span>
        <div className="btn-row">
          <button type="button" onClick={() => setOpen((o) => !o)}>
            {open ? "Collapse Workbench" : "Open Multi-Vocal & Style Studio"}
          </button>
        </div>
      </h3>

      {!open ? (
        <div style={{ fontSize: 12, color: "var(--muted)" }}>
          Mix vocals &amp; lyrics from 2–5 songs with automatic BPM/Key lock, Demucs stem reuse from <code>vocal/</code>,
          auto-bound YouTube SEO + file metadata, or add new dynamic languages &amp; music styles live.
        </div>
      ) : (
        <>
          <div className="btn-row" style={{ marginBottom: 12 }}>
            <button
              type="button"
              className={tab === "mashup" ? "primary" : ""}
              onClick={() => setTab("mashup")}
            >
              🎛️ Multi-Song Vocal Mashup
            </button>
            <button
              type="button"
              className={tab === "registry" ? "primary" : ""}
              onClick={() => setTab("registry")}
            >
              ➕ Dynamic Languages &amp; Music Styles
            </button>
          </div>

          {tab === "mashup" ? (
            <>
              {/* Song Library Picker + Upload */}
              <div
                style={{
                  marginBottom: 12,
                  padding: 10,
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "#0c121e",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                  <span style={{ fontSize: 11, fontWeight: 700, color: "var(--accent-2)" }}>
                    1. VOCAL / SONG INPUT LIBRARY (vocal/)
                  </span>
                  <div className="btn-row">
                    <input
                      ref={fileRef}
                      type="file"
                      accept=".wav,.mp3,.flac,.m4a,.ogg"
                      style={{ display: "none" }}
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) handleUploadFile(f);
                      }}
                    />
                    <button type="button" disabled={busyUpload} onClick={() => fileRef.current?.click()}>
                      {busyUpload ? "Uploading..." : "⬆ Upload Song to vocal/"}
                    </button>
                    <button type="button" onClick={refreshVocals}>↻ Refresh vocal/</button>
                  </div>
                </div>

                {vocals.length === 0 ? (
                  <div style={{ fontSize: 12, color: "var(--muted)" }}>
                    No audio files found in <code>vocal/</code> yet. Click “Upload Song to vocal/” to add 2+ songs.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {vocals.map((v) => (
                      <button
                        key={v.id}
                        type="button"
                        style={{ fontSize: 11, padding: "4px 8px" }}
                        onClick={() => addSourceToMashup(v)}
                      >
                        + {v.label} {v.bpm ? `(${v.bpm} BPM` : ""}
                        {v.key ? ` · ${v.key})` : v.bpm ? ")" : ""}
                        {v.has_vocal_stem ? " [Stem ✓]" : ""}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Mashup Mix Config */}
              <div className="grid-2">
                <div className="field">
                  <label>Mashup Title</label>
                  <input value={title} onChange={(e) => setTitle(e.target.value)} />
                </div>
                <div className="field">
                  <label>Vocal-Mix Style Preset</label>
                  <select value={style} onChange={(e) => setStyle(e.target.value)}>
                    {mashupStyles.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.label} ({s.default_bpm} BPM · {s.target_lufs} LUFS)
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Primary / Blended Language</label>
                  <select value={language} onChange={(e) => setLanguage(e.target.value)}>
                    {langCatalog.map((l) => (
                      <option key={l.code} value={l.code}>
                        {l.label} ({l.code})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Backing Bed Mode</label>
                  <select
                    value={backingMode}
                    onChange={(e) => setBackingMode(e.target.value as "source_instrumental" | "none")}
                  >
                    <option value="source_instrumental">Reuse Lead Song Instrumental Stem</option>
                    <option value="none">Vocal-Only / Custom Backing Slot</option>
                  </select>
                </div>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
                <div className="field">
                  <label>Master BPM (optional override)</label>
                  <input value={masterBpm} onChange={(e) => setMasterBpm(e.target.value)} placeholder="Auto from style" />
                </div>
                <div className="field">
                  <label>Master Key (optional override)</label>
                  <input value={masterKey} onChange={(e) => setMasterKey(e.target.value)} placeholder="Auto from Song 1" />
                </div>
                <div className="field">
                  <label>YouTube SEO Query (optional)</label>
                  <input
                    value={seoQuery}
                    onChange={(e) => setSeoQuery(e.target.value)}
                    placeholder="e.g. bollywood punjabi bass mashup 2026"
                  />
                </div>
              </div>

              {/* Active Vocal Slots Rack */}
              {slots.length > 0 && (
                <div style={{ display: "grid", gap: 8, marginBottom: 12 }}>
                  {slots.map((slot, idx) => (
                    <div
                      key={`${slot.source_path}-${idx}`}
                      style={{
                        padding: 8,
                        borderRadius: 8,
                        border: "1px solid var(--border)",
                        background: "#0c121e",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                        <strong style={{ fontSize: 12 }}>
                          Track {idx + 1}: {slot.label} ({slot.source_path})
                        </strong>
                        <button
                          type="button"
                          style={{ padding: "2px 7px", fontSize: 11 }}
                          onClick={() => setSlots((prev) => prev.filter((_, i) => i !== idx))}
                        >
                          Remove
                        </button>
                      </div>
                      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(115px, 1fr))", gap: 6 }}>
                        <select
                          value={slot.role}
                          onChange={(e) =>
                            setSlots((prev) =>
                              prev.map((s, i) =>
                                i === idx ? { ...s, role: e.target.value as VocalSourceSlot["role"] } : s,
                              ),
                            )
                          }
                        >
                          <option value="lead_vocal">Lead Vocal</option>
                          <option value="hook_vocal">Hook / Chorus</option>
                          <option value="harmony_layer">Harmony Layer</option>
                          <option value="backing_bed">Backing Bed</option>
                        </select>
                        <select
                          value={slot.use_stem}
                          onChange={(e) =>
                            setSlots((prev) =>
                              prev.map((s, i) =>
                                i === idx ? { ...s, use_stem: e.target.value as VocalSourceSlot["use_stem"] } : s,
                              ),
                            )
                          }
                        >
                          <option value="vocals">Vocal Stem</option>
                          <option value="no_vocals">Instrumental Stem</option>
                          <option value="full">Full Audio</option>
                        </select>
                        <input
                          type="number"
                          step="1"
                          value={slot.start_sec}
                          onChange={(e) =>
                            setSlots((prev) =>
                              prev.map((s, i) => (i === idx ? { ...s, start_sec: Number(e.target.value) } : s)),
                            )
                          }
                          placeholder="Start (s)"
                          title="Start second in source song"
                        />
                        <input
                          type="number"
                          step="1"
                          value={slot.end_sec ?? ""}
                          onChange={(e) =>
                            setSlots((prev) =>
                              prev.map((s, i) =>
                                i === idx ? { ...s, end_sec: e.target.value ? Number(e.target.value) : null } : s,
                              ),
                            )
                          }
                          placeholder="End (s)"
                          title="End second in source song (blank = full)"
                        />
                        <input
                          type="number"
                          step="1"
                          value={slot.target_offset_sec}
                          onChange={(e) =>
                            setSlots((prev) =>
                              prev.map((s, i) =>
                                i === idx ? { ...s, target_offset_sec: Number(e.target.value) } : s,
                              ),
                            )
                          }
                          placeholder="Offset (s)"
                          title="Placement second on mashup timeline"
                        />
                        <input
                          type="number"
                          step="0.5"
                          value={slot.gain_db}
                          onChange={(e) =>
                            setSlots((prev) =>
                              prev.map((s, i) => (i === idx ? { ...s, gain_db: Number(e.target.value) } : s)),
                            )
                          }
                          placeholder="Gain dB"
                          title="Vocal gain in dB"
                        />
                      </div>
                      <input
                        style={{ marginTop: 6 }}
                        value={slot.lyrics_snippet}
                        onChange={(e) =>
                          setSlots((prev) =>
                            prev.map((s, i) => (i === idx ? { ...s, lyrics_snippet: e.target.value } : s)),
                          )
                        }
                        placeholder="Optional lyric lines from this song (used for YouTube SEO chapters & embedded lyrics)"
                      />
                    </div>
                  ))}
                </div>
              )}

              <div className="field">
                <label>Custom Blended Lyrics / Drop Chant (optional)</label>
                <textarea
                  rows={3}
                  value={customLyrics}
                  onChange={(e) => setCustomLyrics(e.target.value)}
                  placeholder="Add custom bridge/hook lyrics or bilingual rap lines for SEO chapters & metadata..."
                />
              </div>

              <div style={{ display: "flex", flexWrap: "wrap", gap: 14, marginBottom: 10, fontSize: 12 }}>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
                  <input
                    type="checkbox"
                    style={{ width: "auto" }}
                    checked={extractStems}
                    onChange={(e) => setExtractStems(e.target.checked)}
                  />
                  Auto-run Demucs stem separation if missing
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
                  <input
                    type="checkbox"
                    style={{ width: "auto" }}
                    checked={autoSeo}
                    onChange={(e) => setAutoSeo(e.target.checked)}
                  />
                  Auto-Generate Scored YouTube SEO Kit
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
                  <input
                    type="checkbox"
                    style={{ width: "auto" }}
                    checked={autoMeta}
                    onChange={(e) => setAutoMeta(e.target.checked)}
                  />
                  Auto-Embed YouTube-Optimized File Metadata
                </label>
              </div>

              <div className="btn-row" style={{ marginBottom: 10 }}>
                <button type="button" disabled={busyPlan} onClick={handleAnalyzePlan}>
                  {busyPlan ? "Analyzing Harmony..." : "🎼 Analyze BPM & Harmonic Compatibility"}
                </button>
                <button type="button" className="primary" disabled={busyRender} onClick={handleRenderMashup}>
                  {busyRender ? "Rendering Mashup + SEO..." : "🚀 Render Multi-Vocal Mashup + Bind SEO"}
                </button>
              </div>

              {plan && (
                <div
                  style={{
                    padding: 10,
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    background: "#0c121e",
                    fontSize: 12,
                  }}
                >
                  <div style={{ fontWeight: 700, color: "var(--accent-2)", marginBottom: 6 }}>
                    HARMONY &amp; AUTO-DURATION PLAN: {plan.master_bpm} BPM · {plan.master_key} · {plan.calculated_duration_label || "Auto-Calculated"} · Target {plan.target_lufs} LUFS
                  </div>
                  {plan.tracks.map((t) => (
                    <div key={t.index} style={{ marginBottom: 3, color: "var(--muted)" }}>
                      <strong style={{ color: "var(--text)" }}>{t.label}</strong> ({t.role}) — {t.detected_bpm} BPM →{" "}
                      {t.stretch_ratio}x · {t.detected_key} ({t.pitch_shift_semitones >= 0 ? "+" : ""}
                      {t.pitch_shift_semitones} st ·{" "}
                      <span style={{ color: t.harmonic_compatibility === "caution" ? "#fbbf24" : "#34d399" }}>
                        {t.harmonic_compatibility}
                      </span>
                      )
                    </div>
                  ))}
                  {plan.warnings.map((w, i) => (
                    <div key={i} style={{ color: "#fbbf24", fontSize: 11, marginTop: 4 }}>
                      ⚠ {w}
                    </div>
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="grid-2">
              {/* Add Dynamic Language */}
              <div
                style={{
                  padding: 10,
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "#0c121e",
                }}
              >
                <div style={{ fontSize: 11, fontWeight: 700, color: "var(--accent-2)", marginBottom: 8 }}>
                  ADD DYNAMIC LANGUAGE
                </div>
                <div className="field">
                  <label>Language Name</label>
                  <input value={newLangLabel} onChange={(e) => setNewLangLabel(e.target.value)} placeholder="e.g. Bhojpuri" />
                </div>
                <div className="field">
                  <label>Short Code (optional)</label>
                  <input value={newLangCode} onChange={(e) => setNewLangCode(e.target.value)} placeholder="e.g. bho" />
                </div>
                <div className="field">
                  <label>YouTube SEO Keywords</label>
                  <input
                    value={newLangSeoKw}
                    onChange={(e) => setNewLangSeoKw(e.target.value)}
                    placeholder="bhojpuri dj remix, bhojpuri bass mashup"
                  />
                </div>
                <div className="field">
                  <label>YouTube Hashtags</label>
                  <input
                    value={newLangHashtags}
                    onChange={(e) => setNewLangHashtags(e.target.value)}
                    placeholder="#BhojpuriRemix #DesiDJ"
                  />
                </div>
                <button type="button" className="primary" disabled={busyReg} onClick={handleAddLanguage}>
                  + Save Dynamic Language
                </button>
              </div>

              {/* Add Dynamic Music Style */}
              <div
                style={{
                  padding: 10,
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "#0c121e",
                }}
              >
                <div style={{ fontSize: 11, fontWeight: 700, color: "var(--accent-2)", marginBottom: 8 }}>
                  ADD DYNAMIC MUSIC / VOCAL-MIX STYLE
                </div>
                <div className="field">
                  <label>Style Name</label>
                  <input
                    value={newStyleLabel}
                    onChange={(e) => setNewStyleLabel(e.target.value)}
                    placeholder="e.g. Garba Bass House"
                  />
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
                  <label>ACE-Step / Mix Sound Tags</label>
                  <input
                    value={newStyleTags}
                    onChange={(e) => setNewStyleTags(e.target.value)}
                    placeholder="dholak groove, bass house sub, wide vocal pocket"
                  />
                </div>
                <div className="field">
                  <label>YouTube SEO Keywords</label>
                  <input
                    value={newStyleSeoKw}
                    onChange={(e) => setNewStyleSeoKw(e.target.value)}
                    placeholder="garba bass house, navratri dj mashup"
                  />
                </div>
                <button type="button" className="primary" disabled={busyReg} onClick={handleAddStyle}>
                  + Save Dynamic Style
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
