import { useState } from "react";
import { getActiveInterruptType } from "../api/client";
import type { FixSuggestion, RunDetail, TrackSpec } from "../types/studio";

interface PostApprovalCardProps {
  detail: RunDetail;
  onApplyPatch: (patch: Partial<TrackSpec>) => void;
  onAction: (action: "approve" | "rerender" | "cancel", patch?: Partial<TrackSpec>) => Promise<void>;
  onFinalize: () => Promise<void>;
}

export function PostApprovalCard({
  detail,
  onApplyPatch,
  onAction,
  onFinalize,
}: PostApprovalCardProps) {
  const [busyFinalize, setBusyFinalize] = useState(false);

  const isPostHitl = getActiveInterruptType(detail) === "post_render_review";
  const stLower = String(detail.status || detail.state?.status || "").toLowerCase();
  const isAudioRendered =
    !detail.is_running &&
    stLower === "audio_rendered" &&
    Boolean(detail.state?.artifacts?.master_wav || (detail.state?.versions?.length ?? 0) > 0);

  if (!isPostHitl && !isAudioRendered) return null;

  const suggestions: FixSuggestion[] = detail.state?.post_suggestions || [];
  const issues: string[] = detail.state?.post_verdict?.issues || [];
  const hasNoIssues = suggestions.length === 0 && issues.length === 0;

  async function handleFinalizeClick() {
    setBusyFinalize(true);
    try {
      await onFinalize();
    } finally {
      setBusyFinalize(false);
    }
  }

  return (
    <div className="card" style={{ borderColor: hasNoIssues ? "var(--ok)" : "var(--accent)" }}>
      <h2>
        <span>Post-Render Approval &amp; Finalize</span>
        <span className={`badge ${hasNoIssues ? "completed" : "awaiting_hitl"}`}>
          {hasNoIssues ? "No Issues — Ready to Finalize" : "Audition Audio → Pick Action"}
        </span>
      </h2>

      {hasNoIssues ? (
        <p style={{ margin: "0 0 10px", fontSize: 12, color: "#34d399" }}>
          Audio passed with no issues or fix suggestions. Click{" "}
          <strong>Approve &amp; Finalize (Video + SEO)</strong> to render the visualizer MP4 and
          generate your YouTube SEO kit.
        </p>
      ) : (
        <p style={{ margin: "0 0 10px", fontSize: 12, color: "var(--muted)" }}>
          Listen to the rendered master audio above. Apply any AI suggestion card to patch the Spec
          &amp; Lyrics editor, or click <strong>Approve &amp; Finalize (Video + SEO)</strong> to
          finish the project.
        </p>
      )}

      {suggestions.length > 0 && (
        <div className="suggestion-grid">
          {suggestions.map((s, idx) => {
            const patch = s.patch || {};
            const patchKeys = Object.keys(patch);
            const isApproveCard = s.recommended_action === "approve" || patchKeys.length === 0;

            return (
              <div key={s.id || idx} className="suggestion-card" style={{ cursor: "default" }}>
                <div style={{ fontWeight: 700, marginBottom: 4 }}>{s.label}</div>
                <div style={{ fontSize: 11, color: "var(--muted)", marginBottom: 6 }}>
                  {s.reason}
                </div>
                {patchKeys.length > 0 && (
                  <div style={{ fontSize: 11, fontFamily: "var(--mono)", color: "var(--accent-2)", marginBottom: 8 }}>
                    Patches: {patchKeys.join(", ")}
                  </div>
                )}
                <div className="btn-row">
                  {isApproveCard ? (
                    <button type="button" className="ok" disabled={busyFinalize} onClick={handleFinalizeClick}>
                      {busyFinalize ? "Finalizing..." : "Approve & Finalize"}
                    </button>
                  ) : (
                    <>
                      <button type="button" onClick={() => onApplyPatch(patch)}>
                        Apply Patch to Editor
                      </button>
                      <button type="button" className="primary" onClick={() => onAction("rerender", patch)}>
                        Apply &amp; Re-Render
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="btn-row" style={{ marginTop: 10 }}>
        <button type="button" className="ok" disabled={busyFinalize} onClick={handleFinalizeClick}>
          {busyFinalize ? "Rendering Video & Generating SEO..." : "Approve & Finalize (Video + SEO)"}
        </button>
        {isPostHitl && (
          <>
            <button type="button" className="primary" onClick={() => onAction("rerender")}>
              Re-Render Audio with Tweaks
            </button>
            <button type="button" className="danger" onClick={() => onAction("cancel")}>
              Cancel Run
            </button>
          </>
        )}
      </div>
    </div>
  );
}
