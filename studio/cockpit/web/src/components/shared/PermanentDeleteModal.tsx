interface PermanentDeleteModalProps {
  open: boolean;
  targetLabel: string;
  rootSlugs: string[];
  outputPaths: string[];
  busy?: boolean;
  onConfirm: () => Promise<void>;
  onCancel: () => void;
}

export function PermanentDeleteModal({
  open,
  targetLabel,
  rootSlugs,
  outputPaths,
  busy = false,
  onConfirm,
  onCancel,
}: PermanentDeleteModalProps) {
  if (!open) return null;

  return (
    <div className="v2-modal-backdrop" onClick={onCancel}>
      <div className="v2-modal" onClick={(e) => e.stopPropagation()}>
        <h3 style={{ margin: 0, color: "#fca5a5" }}>Permanent Delete (All Related Versions)</h3>
        <div style={{ fontSize: 13 }}>
          Permanently delete <strong>{targetLabel}</strong> and every related version (<code>v1..vN</code>,
          nested/flat folders, checkpoints, catalog rows, and generated lyrics)?
        </div>
        {rootSlugs.length > 0 && (
          <div style={{ fontSize: 11, color: "var(--muted)" }}>
            Root slugs: <code>{rootSlugs.join(", ")}</code>
          </div>
        )}
        {outputPaths.length > 0 && (
          <div
            style={{
              maxHeight: 120,
              overflow: "auto",
              fontSize: 11,
              padding: 8,
              borderRadius: 6,
              background: "#070b14",
              color: "#cbd5e1",
            }}
          >
            {outputPaths.map((p) => (
              <div key={p}>• {p}</div>
            ))}
          </div>
        )}
        <div style={{ fontSize: 11, color: "#6ee7b7" }}>
          Safe: Reusable source audio inside <code>vocal/</code> and images inside <code>cover_image/</code> are kept untouched.
        </div>
        <div className="btn-row" style={{ justifyContent: "flex-end" }}>
          <button type="button" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
          <button
            type="button"
            disabled={busy}
            style={{ background: "#dc2626", borderColor: "#ef4444", color: "#fff" }}
            onClick={() => void onConfirm()}
          >
            {busy ? "Deleting Permanently..." : "🗑 Confirm Permanent Delete"}
          </button>
        </div>
      </div>
    </div>
  );
}
