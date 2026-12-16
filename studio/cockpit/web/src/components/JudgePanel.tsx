import { useState } from "react";
import { studioApi } from "../api/client";
import type {
  FixSuggestion,
  JudgeAiPlan,
  RunDetail,
  StudioOptions,
  TrackSpec,
} from "../types/studio";
import {
  amendLyricsWithBuildSteps,
  amendLyricsWithTemplate,
  amendPrompt,
  amendSpecPatch,
  type BuildStep,
} from "../utils/specAmend";

interface JudgePanelProps {
  detail: RunDetail;
  spec: TrackSpec;
  options: StudioOptions | null;
  selectedVersion: number;
  onSelectVersion: (v: number) => void;
  onSyncJudge: (version: number) => Promise<void>;
  onApplySpec: (nextSpec: TrackSpec, changedKeys: string[], summary: string) => void;
  notify: (msg: string) => void;
}

export function JudgePanel({
  detail,
  spec,
  options,
  selectedVersion,
  onSelectVersion,
  onSyncJudge,
  onApplySpec,
  notify,
}: JudgePanelProps) {
  const [category, setCategory] = useState("");
  const [plan, setPlan] = useState<JudgeAiPlan | null>(null);
  const [busySync, setBusySync] = useState(false);
  const [busyPlan, setBusyPlan] = useState(false);

  const metrics = detail.state?.audio_metrics;
  const pre = detail.state?.pre_verdict;
  const post = detail.state?.post_verdict;
  const trend = detail.state?.trend_brief;
  const versions = detail.state?.versions || [];

  async function handleSync() {
    setBusySync(true);
    try {
      await onSyncJudge(selectedVersion);
    } finally {
      setBusySync(false);
    }
  }

  async function handleBuildPlan() {
    setBusyPlan(true);
    try {
      const res = await studioApi.judgeFixPlan({
        user_intent: detail.state?.user_intent || spec.title,
        category: category || undefined,
        spec,
        audio_metrics: metrics || undefined,
        pre_verdict: pre || undefined,
        post_verdict: post || undefined,
      });
      setPlan(res);
      notify(`Loaded AI Fix & Build Plan (${res.category_label || res.category})`);
    } catch (err) {
      notify(`AI Fix Plan failed: ${(err as Error).message}`);
    } finally {
      setBusyPlan(false);
    }
  }

  function handleApplySuggestion(s: FixSuggestion, mode: "amend" | "replace") {
    const { next, changedKeys } = amendSpecPatch(
      spec,
      s.patch as Record<string, unknown> | undefined,
      mode,
    );
    if (!changedKeys.length) {
      notify(`"${s.label}" is already reflected in TrackSpec & Lyrics`);
      return;
    }
    const verb = mode === "replace" ? "Replaced" : "Amended";
    onApplySpec(next, changedKeys, `${verb} ${changedKeys.join(", ")} from "${s.label}"`);
  }

  function handleAmendBuildSteps(steps: BuildStep[], label: string) {
    const cues = steps
      .map((st) => String(st.music_cue || "").trim())
      .filter(Boolean)
      .join(", ");

    const nextPrompt = cues ? amendPrompt(spec.prompt || "", cues) : spec.prompt;
    const nextLyrics = amendLyricsWithBuildSteps(spec.lyrics_text || "", steps);

    const changed: string[] = [];
    if (nextPrompt !== spec.prompt) changed.push("prompt");
    if (nextLyrics !== spec.lyrics_text) changed.push("lyrics_text");

    if (!changed.length) {
      notify(`${label}: cues are already amended into Prompt & Lyrics`);
      return;
    }
    onApplySpec(
      { ...spec, prompt: nextPrompt, lyrics_text: nextLyrics },
      changed,
      `Amended ${label} into ${changed.join(" & ")} (existing lyrics preserved)`,
    );
  }

  function handleScriptToLyrics(mode: "amend" | "replace") {
    const tpl = String(plan?.suggested_lyrics || plan?.script_template || "").trim();
    if (!tpl) return;

    const nextLyrics =
      mode === "replace" ? tpl : amendLyricsWithTemplate(spec.lyrics_text || "", tpl);
    if (nextLyrics === spec.lyrics_text) {
      notify("Script structure & cues are already present in your lyrics");
      return;
    }
    onApplySpec(
      { ...spec, lyrics_text: nextLyrics },
      ["lyrics_text"],
      mode === "replace"
        ? "Replaced Lyrics with category script template"
        : "Amended script cues into existing Lyrics (original lines kept)",
    );
  }

  return (
    <>
      <div className="card">
        <h3>
          <span>Librosa DSP Audio Metrics</span>
          {versions.length > 0 && <span className="ver-count-pill">Active: v{selectedVersion}</span>}
        </h3>
        {metrics ? (
          <div className="metric-grid">
            <div className="metric"><div className="k">Detected BPM</div><div className="v">{metrics.detected_bpm ?? "—"}</div></div>
            <div className="metric"><div className="k">BPM Delta</div><div className="v">{metrics.bpm_delta ?? "—"}</div></div>
            <div className="metric"><div className="k">Onsets / sec</div><div className="v">{metrics.onset_density_per_sec ?? "—"}</div></div>
            <div className="metric"><div className="k">Sub-Bass Ratio</div><div className="v">{metrics.sub_bass_ratio ?? "—"}</div></div>
            <div className="metric"><div className="k">Vocal Mid</div><div className="v">{metrics.vocal_mid_ratio ?? "—"}</div></div>
            <div className="metric"><div className="k">RMS (dB)</div><div className="v">{metrics.rms_db ?? "—"}</div></div>
            <div className="metric"><div className="k">Crest (dB)</div><div className="v">{metrics.crest_factor_db ?? "—"}</div></div>
            <div className="metric"><div className="k">Max Silence (s)</div><div className="v">{metrics.max_silence_gap_sec ?? "—"}</div></div>
          </div>
        ) : (
          <div style={{ color: "var(--muted)", fontSize: 12 }}>Audio metrics populate after render.</div>
        )}
      </div>

      <div className="card">
        <h3>
          <span>Pre-Render &amp; Post-Render Judge</span>
          <select
            style={{ width: "auto" }}
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">Auto Category</option>
            {(options?.categories || []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </select>
        </h3>

        {versions.length > 0 && (
          <div className="version-toolbar">
            <div className="version-select-group">
              <span style={{ fontSize: 11, color: "var(--muted)" }}>Judge Version:</span>
              <span className="ver-count-pill">{versions.length} available</span>
              <select
                value={selectedVersion}
                onChange={(e) => onSelectVersion(Number(e.target.value))}
              >
                {versions.map((v) => (
                  <option key={v.version} value={v.version}>
                    v{v.version} — {v.folder_name || `v${v.version}`}
                    {v.score != null ? ` (${Number(v.score).toFixed(1)}/10)` : ""}
                  </option>
                ))}
              </select>
            </div>
            <button type="button" disabled={busySync} onClick={handleSync}>
              {busySync ? "Syncing..." : `↻ Sync & Judge v${selectedVersion}`}
            </button>
          </div>
        )}

        <div className="metric-grid" style={{ marginBottom: 10 }}>
          <div className="metric">
            <div className="k">Pre-Judge Score</div>
            <div className="v">{pre ? `${pre.score}/10` : "—"}</div>
          </div>
          <div className="metric">
            <div className="k">Post-Judge Score</div>
            <div className="v">{post ? `${post.score}/10` : "—"}</div>
          </div>
          <div className="metric">
            <div className="k">Trend BPM Target</div>
            <div className="v">
              {trend?.bpm_range ? `${trend.bpm_range[0]}–${trend.bpm_range[1]}` : "—"}
            </div>
          </div>
        </div>

        {trend?.cadence_notes && (
          <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 8 }}>
            {trend.cadence_notes}
          </div>
        )}

        {(post?.issues || pre?.issues || []).map((issue, idx) => (
          <div key={idx} style={{ fontSize: 12, color: "#fbbf24", marginBottom: 4 }}>
            • {issue}
          </div>
        ))}

        <div className="btn-row" style={{ marginTop: 10 }}>
          <button type="button" className="primary" disabled={busyPlan} onClick={handleBuildPlan}>
            {busyPlan ? "Generating Plan..." : "✨ AI Fix & Build Plan"}
          </button>
        </div>

        {plan && (
          <div style={{ marginTop: 12 }}>
            <div style={{ fontSize: 12, color: "var(--accent-2)", marginBottom: 8 }}>
              {plan.relatability_summary}
            </div>

            <div className="suggestion-grid">
              {(plan.fix_suggestions || []).map((s: FixSuggestion, idx: number) => {
                const patchObj = (s.patch || {}) as Record<string, unknown>;
                const patchKeys = Object.keys(patchObj);
                const hasTextField = Boolean(patchObj.lyrics_text || patchObj.lyrics || patchObj.prompt);

                return (
                  <div key={s.id || idx} className="suggestion-card" style={{ cursor: "default" }}>
                    <div style={{ fontWeight: 700, marginBottom: 4 }}>{s.label}</div>
                    <div style={{ fontSize: 11, color: "var(--muted)", marginBottom: 6 }}>
                      {s.reason}
                    </div>
                    {patchKeys.length > 0 && (
                      <div style={{ fontSize: 10, fontFamily: "var(--mono)", color: "var(--accent-2)", marginBottom: 8 }}>
                        Fields: {patchKeys.join(", ")}
                      </div>
                    )}
                    <div className="btn-row">
                      <button
                        type="button"
                        className="primary"
                        onClick={() => handleApplySuggestion(s, "amend")}
                      >
                        + Amend Fields
                      </button>
                      {hasTextField && (
                        <button
                          type="button"
                          onClick={() => handleApplySuggestion(s, "replace")}
                          title="Overwrite Prompt / Lyrics instead of merging"
                        >
                          Replace
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>

            {plan.build_steps?.length > 0 && (
              <div style={{ marginTop: 12, paddingTop: 10, borderTop: "1px solid var(--border)" }}>
                <div className="btn-row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                  <strong style={{ fontSize: 12 }}>Build Steps ({plan.category_label})</strong>
                  <div className="btn-row">
                    <button
                      type="button"
                      className="primary"
                      onClick={() => handleAmendBuildSteps(plan.build_steps, "all Build Steps")}
                    >
                      + Amend All Steps to Prompt &amp; Lyrics
                    </button>
                    {(plan.suggested_lyrics || plan.script_template) && (
                      <>
                        <button type="button" className="ok" onClick={() => handleScriptToLyrics("amend")}>
                          + Amend Script to Lyrics
                        </button>
                        <button
                          type="button"
                          onClick={() => handleScriptToLyrics("replace")}
                          title="Overwrite entire Lyrics box with template"
                        >
                          Replace Lyrics
                        </button>
                      </>
                    )}
                  </div>
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {plan.build_steps.map((st) => (
                    <div key={st.step} className="build-step-row">
                      <div style={{ fontSize: 11, color: "var(--muted)", flex: 1 }}>
                        <strong style={{ color: "var(--text)" }}>{st.section}</strong> — {st.goal} ·{" "}
                        <em style={{ color: "var(--accent-2)" }}>{st.music_cue}</em>
                      </div>
                      <button
                        type="button"
                        style={{ padding: "3px 8px", fontSize: 11, whiteSpace: "nowrap" }}
                        onClick={() => handleAmendBuildSteps([st], st.section)}
                      >
                        + Amend Step
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
}
