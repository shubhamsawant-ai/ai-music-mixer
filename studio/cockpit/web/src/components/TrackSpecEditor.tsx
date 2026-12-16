import { useState } from "react";
import { getActiveInterruptType, studioApi } from "../api/client";
import type { RegenScope, RunDetail, StudioOptions, TrackSpec } from "../types/studio";

interface TrackSpecEditorProps {
  detail: RunDetail;
  spec: TrackSpec;
  options: StudioOptions | null;
  onChangeSpec: (patch: Partial<TrackSpec>) => void;
  onResumeHitl: (action: "approve" | "edit" | "cancel") => Promise<void>;
  onRegenerate: (scope: RegenScope, instruction: string, newVersion: boolean, pauseAfter: boolean) => Promise<void>;
  highlightedKeys?: string[];
  notify: (msg: string) => void;
}

export function TrackSpecEditor({
  detail,
  spec,
  options,
  onChangeSpec,
  onResumeHitl,
  onRegenerate,
  highlightedKeys = [],
  notify,
}: TrackSpecEditorProps) {
  const [lyricsInstr, setLyricsInstr] = useState("");
  const [regenInstr, setRegenInstr] = useState("");
  const [newVersion, setNewVersion] = useState(true);
  const [pauseAfter, setPauseAfter] = useState(true);
  const [busyLyrics, setBusyLyrics] = useState(false);

  const isHitl = detail.status === "awaiting_hitl";
  const isPreReview = getActiveInterruptType(detail) === "spec_review";
  const editable = !detail.is_running;
  const hl = (k: string) => (highlightedKeys.includes(k) ? "field-amended" : "");
  const showRegen = !detail.is_running && !isHitl;

  async function handleAiLyrics() {
    setBusyLyrics(true);
    try {
      const res = await studioApi.suggestLyrics({
        user_intent: detail.state?.user_intent || spec.title,
        spec,
        instruction: lyricsInstr.trim() || undefined,
      });
      if (res.lyrics_text) {
        onChangeSpec({ lyrics_text: res.lyrics_text });
        notify("Updated lyrics with AI");
      }
    } catch (err) {
      notify(`Lyrics AI failed: ${(err as Error).message}`);
    } finally {
      setBusyLyrics(false);
    }
  }

  const styleLabelMap = new Map((options?.styles_catalog || []).map((s) => [s.id, s.label]));
  const rawStyles =
    spec.mode === "remix"
      ? options?.remix_styles || options?.styles || []
      : spec.mode === "mashup"
        ? options?.mashup_styles || options?.styles || []
        : options?.create_styles || options?.styles || [];
  const editorStyles =
    spec.style && !rawStyles.includes(spec.style) ? [spec.style, ...rawStyles] : rawStyles;
  const editorLangs =
    options?.languages_catalog && options.languages_catalog.length > 0
      ? options.languages_catalog.map((l) => ({ code: l.code, label: `${l.label} (${l.code})` }))
      : (options?.languages || ["en", "hi"]).map((c) => ({ code: c, label: c }));
  const normalizedLangList =
    spec.lang && !editorLangs.some((l) => l.code === spec.lang)
      ? [{ code: spec.lang, label: spec.lang }, ...editorLangs]
      : editorLangs;

  return (
    <div className="card">
      <h2>
        <span>
          TrackSpec &amp; Lyrics{" "}
          {isHitl && <span className="badge awaiting_hitl">HITL Pause — Editable</span>}
          {showRegen && <span className="badge completed">Editable for Re-Generate</span>}
        </span>
        <span style={{ fontFamily: "var(--mono)", fontSize: 11 }}>
          Spec retries: {detail.state?.spec_retries ?? 0} | Audio retries: {detail.state?.audio_retries ?? 0}
        </span>
      </h2>

      <div className="grid-5">
        <div className="field">
          <label>Title</label>
          <input disabled={!editable} value={spec.title || ""} onChange={(e) => onChangeSpec({ title: e.target.value })} />
        </div>
        <div className="field">
          <label>Slug</label>
          <input readOnly value={spec.slug || ""} />
        </div>
        <div className="field">
          <label>Style Preset</label>
          <select
            className={hl("style")}
            disabled={!editable}
            value={spec.style || ""}
            onChange={(e) => onChangeSpec({ style: e.target.value })}
          >
            {editorStyles.map((st) => (
              <option key={st} value={st}>
                {styleLabelMap.get(st) || st.replace(/_/g, " ")}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>BPM</label>
          <input
            type="number"
            min={60}
            max={220}
            disabled={!editable}
            className={hl("bpm")} value={spec.bpm ?? 148}
            onChange={(e) => onChangeSpec({ bpm: Number(e.target.value) })}
          />
        </div>
        <div className="field">
          <label>Duration (sec)</label>
          <input
            type="number"
            min={30}
            max={300}
            disabled={!editable}
            value={spec.duration ?? 135}
            onChange={(e) => onChangeSpec({ duration: Number(e.target.value) })}
          />
        </div>
      </div>

      <div className="grid-5">
        <div className="field">
          <label>Key</label>
          <input
            disabled={!editable}
            list="reactKeysList"
            value={spec.key || ""}
            onChange={(e) => onChangeSpec({ key: e.target.value })}
          />
        </div>
        <div className="field">
          <label>Target LUFS</label>
          <input
            type="number"
            step={0.5}
            min={-24}
            max={-5}
            disabled={!editable}
            className={hl("target_lufs")} value={spec.target_lufs ?? -8.0}
            onChange={(e) => onChangeSpec({ target_lufs: Number(e.target.value) })}
          />
        </div>
        <div className="field">
          <label>Language</label>
          <select
            className={hl("lang")}
            disabled={!editable}
            value={spec.lang || "en"}
            onChange={(e) => onChangeSpec({ lang: e.target.value })}
          >
            {normalizedLangList.map((l) => (
              <option key={l.code} value={l.code}>
                {l.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Voice Type</label>
          <select
            disabled={!editable}
            value={spec.voice_type || "male"}
            onChange={(e) => onChangeSpec({ voice_type: e.target.value as "male" | "female" | "duet" })}
          >
            <option value="male">male</option>
            <option value="female">female</option>
            <option value="duet">duet</option>
          </select>
        </div>
        <div className="field">
          <label>Video Mode</label>
          <select
            disabled={!editable}
            value={spec.video_mode || "psy_vortex"}
            onChange={(e) => onChangeSpec({ video_mode: e.target.value })}
          >
            {(options?.video_modes || ["psy_vortex", "bass_quake", "cyber_bars", "neon_rings"]).map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="field">
        <label>Voice Description (--voice)</label>
        <input disabled={!editable} value={spec.voice || ""} onChange={(e) => onChangeSpec({ voice: e.target.value })} />
      </div>

      <div className="field">
        <label>Music Prompt (--prompt)</label>
        <textarea rows={3} className={hl("prompt")} disabled={!editable} value={spec.prompt || ""} onChange={(e) => onChangeSpec({ prompt: e.target.value })} />
      </div>

      <div className="field">
        <label>Lyrics &amp; Section Arrangement</label>
        <div className="cover-field-row" style={{ marginBottom: 6 }}>
          <input
            disabled={!editable}
            value={lyricsInstr}
            onChange={(e) => setLyricsInstr(e.target.value)}
            placeholder="AI lyrics tweak (e.g. faster rhythm, Hinglish hook)"
          />
          <button type="button" disabled={!editable || busyLyrics} onClick={handleAiLyrics}>
            ✨ AI Create / Refine Lyrics
          </button>
        </div>
        <textarea rows={6} className={hl("lyrics_text")} disabled={!editable} value={spec.lyrics_text || ""} onChange={(e) => onChangeSpec({ lyrics_text: e.target.value })} />
      </div>

      {isPreReview && (
        <div className="btn-row" style={{ marginTop: 8 }}>
          <button type="button" className="ok" onClick={() => onResumeHitl("approve")}>
            Approve &amp; Render Audio
          </button>
          <button type="button" className="primary" onClick={() => onResumeHitl("edit")}>
            Save Edits &amp; Render
          </button>
          <button type="button" className="danger" onClick={() => onResumeHitl("cancel")}>
            Cancel Run
          </button>
        </div>
      )}

      {showRegen && (
        <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border)" }}>
          <div className="btn-row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
            <strong>Re-Generate / Iterate (Same Thread · &lt;slug&gt;_v&lt;N&gt;)</strong>
            <div className="btn-row">
              <label className="check-inline" style={{ margin: 0 }}>
                <input type="checkbox" checked={newVersion} onChange={(e) => setNewVersion(e.target.checked)} />
                <span>New version (_v2, _v3)</span>
              </label>
              <label className="check-inline" style={{ margin: 0 }}>
                <input type="checkbox" checked={pauseAfter} onChange={(e) => setPauseAfter(e.target.checked)} />
                <span>Post-Approval pause</span>
              </label>
            </div>
          </div>
          <div className="field">
            <input
              value={regenInstr}
              onChange={(e) => setRegenInstr(e.target.value)}
              placeholder="Optional AI direction (e.g. punchier drop, switch to Hinglish)"
            />
          </div>
          <div className="btn-row">
            <button type="button" className="primary" onClick={() => onRegenerate("audio_only", regenInstr, newVersion, pauseAfter)}>
              ↻ Re-Generate Audio (Use Edited Fields)
            </button>
            <button type="button" className="ok" onClick={() => onRegenerate("spec_only", regenInstr, newVersion, pauseAfter)}>
              ✨ Re-Draft Spec &amp; Lyrics
            </button>
            <button type="button" onClick={() => onRegenerate("full", regenInstr, newVersion, pauseAfter)}>
              🚀 Full Re-Generate
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
