import { useState } from "react";
import type { DirtyStatus, SessionManifest } from "../../types/sessionV2";

interface ApprovalGateCardProps {
  session: SessionManifest;
  dirtyStatus: DirtyStatus | null;
  busy?: boolean;
  onRecheck: () => Promise<void>;
  onApprove: (opts: { apply_ai_patch: boolean; override: boolean; note: string }) => Promise<void>;
  onRender: (opts: { force_full_regen?: boolean }) => Promise<void>;
}

const STAGES: Array<{ id: string; label: string }> = [
  { id: "analyze", label: "01 Analyze" },
  { id: "judge", label: "02 Judge" },
  { id: "ai_update", label: "03 AI Update" },
  { id: "approve", label: "04 Human Approval" },
  { id: "render", label: "05 Create / Mix" },
];

function getStepState(stage: SessionManifest["gate_stage"], idx: number): "done" | "current" | "idle" {
  const rankMap: Record<SessionManifest["gate_stage"], number> = {
    draft: 0,
    analyzed: 1,
    judged: 2,
    ai_updated: 3,
    awaiting_approval: 3,
    approved: 4,
    rendering: 4,
    rendered: 5,
    released: 5,
  };
  const rank = rankMap[stage] ?? 0;
  if (idx < rank) return "done";
  if (idx === rank) return "current";
  return "idle";
}

function summarizeVal(v: unknown): string {
  if (typeof v === "string") return v.length > 90 ? `${v.slice(0, 90)}…` : v;
  if (Array.isArray(v)) return `${v.length} structured item(s)`;
  return String(v ?? "");
}

export function ApprovalGateCard({
  session,
  dirtyStatus,
  busy = false,
  onRecheck,
  onApprove,
  onRender,
}: ApprovalGateCardProps) {
  const [note, setNote] = useState("");
  const judge = session.judge;
  const analysis = session.analysis;
  const patch = session.ai_patch;
  const patchEntries = patch ? Object.entries(patch.changes || {}) : [];
  const hasUnappliedPatch = Boolean(patch && !patch.applied && patchEntries.length > 0);
  const canApproveCleanly = Boolean(judge?.passed || (hasUnappliedPatch && patch?.projected_passed));

  const renderBadge =
    dirtyStatus?.recommended_render_mode === "incremental_dsp"
      ? "Fast Incremental DSP (Skips ACE-Step)"
      : dirtyStatus?.recommended_render_mode === "up_to_date"
        ? "Up to Date (Re-Mix Optional)"
        : "Full 3-Min Creation + Master";

  return (
    <div className="card">
      <h3>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span>Precision Gate · Analyze → Judge → AI Update → Approval → Render</span>
          {judge && (
            <span
              className="ver-count-pill"
              style={{
                background: judge.passed ? "rgba(16,185,129,0.2)" : "rgba(245,158,11,0.2)",
                color: judge.passed ? "#6ee7b7" : "#fcd34d",
              }}
            >
              Judge {judge.score}/10 {judge.passed ? "PASS" : "NEEDS REVIEW"}
            </span>
          )}
          <span className="ver-count-pill">
            Try {session.refinement_count}/{session.max_refinements}
          </span>
        </span>
        <button type="button" disabled={busy} onClick={() => void onRecheck()}>
          ↻ Re-Analyze &amp; Judge
        </button>
      </h3>

      <div className="v2-gate-steps">
        {STAGES.map((st, idx) => (
          <div key={st.id} className={`v2-gate-step ${getStepState(session.gate_stage, idx)}`}>
            {st.label}
          </div>
        ))}
      </div>

      {/* Analysis Summary + Judge Checks */}
      <div className="grid-2" style={{ marginBottom: 12 }}>
        <div style={{ padding: 10, borderRadius: 8, background: "#0a101d", border: "1px solid var(--border)" }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: "#7dd3fc", marginBottom: 6 }}>
            01 ANALYSIS FINDINGS
          </div>
          <div style={{ fontSize: 12, marginBottom: 6 }}>{analysis?.intake_summary || "Pending analysis"}</div>
          <div style={{ fontSize: 11, color: "var(--muted)", marginBottom: 4 }}>
            {analysis?.dynamic_contrast_note}
          </div>
          {(analysis?.findings || []).map((f, i) => (
            <div key={i} style={{ fontSize: 11, color: "var(--muted)" }}>
              • {f}
            </div>
          ))}
          {(analysis?.blocking_issues || []).map((b, i) => (
            <div key={i} style={{ fontSize: 11, color: "#fbbf24", marginTop: 2 }}>
              ⚠ {b}
            </div>
          ))}
        </div>

        <div style={{ padding: 10, borderRadius: 8, background: "#0a101d", border: "1px solid var(--border)" }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: "#7dd3fc", marginBottom: 6 }}>
            02 JUDGE CHECKLIST ({judge?.summary || "—"})
          </div>
          <div style={{ display: "grid", gap: 4 }}>
            {(judge?.checks || []).map((c) => (
              <div key={c.id} style={{ fontSize: 11, display: "flex", gap: 6, alignItems: "flex-start" }}>
                <span style={{ color: c.passed ? "#34d399" : c.severity === "fix_required" ? "#f87171" : "#fbbf24" }}>
                  {c.passed ? "✓" : c.severity === "fix_required" ? "✕" : "!"}
                </span>
                <div>
                  <strong style={{ color: "var(--text)" }}>{c.dimension}:</strong>{" "}
                  <span style={{ color: "var(--muted)" }}>{c.message}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* 03 AI Update Proposal Diff */}
      {hasUnappliedPatch && patch && (
        <div
          style={{
            marginBottom: 12,
            padding: 10,
            borderRadius: 8,
            border: "1px solid rgba(56, 189, 248, 0.4)",
            background: "rgba(56, 189, 248, 0.08)",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6, flexWrap: "wrap", gap: 6 }}>
            <span style={{ fontSize: 11, fontWeight: 700, color: "#7dd3fc" }}>
              03 AI RECOMMENDED UPDATE (Projected Score: {patch.projected_score ?? "—"}/10{" "}
              {patch.projected_passed ? "✓ PASS" : ""})
            </span>
            <span style={{ fontSize: 11, color: "var(--muted)" }}>{patch.rationale}</span>
          </div>
          <div style={{ display: "grid", gap: 6 }}>
            {patchEntries.map(([field, diff]) => (
              <div key={field} style={{ fontSize: 11, padding: "5px 8px", borderRadius: 6, background: "#090f1c" }}>
                <strong style={{ color: "#fcd34d" }}>{field}</strong>:{" "}
                <span style={{ color: "#94a3b8", textDecoration: "line-through" }}>
                  {summarizeVal(diff.before) || "(empty)"}
                </span>{" "}
                → <span style={{ color: "#6ee7b7" }}>{summarizeVal(diff.after)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 04 Approval & 05 Render Action Bar (Never a dead-end!) */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", justifyContent: "space-between" }}>
        <input
          style={{ flex: "1 1 220px", maxWidth: 340 }}
          value={note}
          disabled={busy}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Optional approval note (saved to revision history)..."
        />

        <div className="btn-row" style={{ flexWrap: "wrap" }}>
          {!session.approved_for_render ? (
            <>
              {hasUnappliedPatch && (
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() => void onApprove({ apply_ai_patch: true, override: false, note })}
                >
                  ✅ Apply AI Update &amp; Approve
                </button>
              )}
              {judge?.passed && (
                <button
                  type="button"
                  className={hasUnappliedPatch ? "" : "primary"}
                  disabled={busy}
                  onClick={() => void onApprove({ apply_ai_patch: false, override: false, note })}
                >
                  ✅ Approve Current Spec
                </button>
              )}
              {!canApproveCleanly && (
                <button
                  type="button"
                  disabled={busy}
                  style={{ borderColor: "rgba(245, 158, 11, 0.6)", color: "#fcd34d" }}
                  onClick={() => void onApprove({ apply_ai_patch: hasUnappliedPatch, override: true, note })}
                >
                  ⚡ Override Judge &amp; Approve
                </button>
              )}
            </>
          ) : (
            <>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => void onRender({ force_full_regen: false })}
              >
                {busy ? "Rendering..." : `🚀 Start Creation / Mix · ${renderBadge}`}
              </button>
              {dirtyStatus?.has_cached_base && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void onRender({ force_full_regen: true })}
                >
                  🔄 Force Fresh Full Render
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
