import { useState } from "react";
import type { ArrangementSection, FxCatalog, FxNode } from "../../types/sessionV2";

interface FxPillStripProps {
  title: string;
  targetId: string;
  nodes: FxNode[];
  catalog: FxCatalog | null;
  sections: ArrangementSection[];
  busy?: boolean;
  onAttach: (payload: {
    target_id: string;
    plugin_id?: string;
    recipe_id?: string;
    params?: Record<string, unknown>;
    scope: string;
  }) => Promise<void>;
  onUpdate: (
    fxId: string,
    payload: { params?: Record<string, unknown>; scope?: string; enabled?: boolean },
  ) => Promise<void>;
  onDelete: (fxId: string) => Promise<void>;
  onReorder: (targetId: string, orderedIds: string[]) => Promise<void>;
}

export function FxPillStrip({
  title,
  targetId,
  nodes,
  catalog,
  sections,
  busy = false,
  onAttach,
  onUpdate,
  onDelete,
  onReorder,
}: FxPillStripProps) {
  const [selectedFxId, setSelectedFxId] = useState<string | null>(null);
  const [showAdd, setShowAdd] = useState(false);
  const [addKind, setAddKind] = useState<"recipe" | "plugin">("recipe");
  const [chosenId, setChosenId] = useState<string>("bollywood_hall_shimmer");
  const [scope, setScope] = useState<string>("full");
  const [draftParams, setDraftParams] = useState<Record<string, unknown>>({});

  const selectedNode = nodes.find((n) => n.id === selectedFxId) || null;
  const selectedSchema = selectedNode
    ? catalog?.plugins.find((p) => p.id === selectedNode.plugin_id) || null
    : null;

  function openNode(node: FxNode) {
    if (selectedFxId === node.id) {
      setSelectedFxId(null);
      return;
    }
    setSelectedFxId(node.id);
    setDraftParams({ ...(node.params || {}) });
  }

  async function movePill(idx: number, delta: -1 | 1) {
    const nextIdx = idx + delta;
    if (nextIdx < 0 || nextIdx >= nodes.length) return;
    const ids = nodes.map((n) => n.id);
    const [item] = ids.splice(idx, 1);
    ids.splice(nextIdx, 0, item);
    await onReorder(targetId, ids);
  }

  async function handleAttachSubmit() {
    if (!chosenId) return;
    await onAttach({
      target_id: targetId,
      plugin_id: addKind === "plugin" ? chosenId : undefined,
      recipe_id: addKind === "recipe" ? chosenId : undefined,
      scope,
    });
    setShowAdd(false);
  }

  return (
    <div className="card">
      <h3>
        <span>
          {title} <span className="ver-count-pill">{nodes.length} Verified FX</span>
        </span>
        <button type="button" className="primary" disabled={busy} onClick={() => setShowAdd((v) => !v)}>
          {showAdd ? "Close FX Picker" : "+ Add Verified Effect"}
        </button>
      </h3>

      {nodes.length === 0 ? (
        <div style={{ fontSize: 12, color: "var(--muted)" }}>
          No effects attached yet. Click <strong>+ Add Verified Effect</strong> or type any effect into the Director Bar.
        </div>
      ) : (
        <div className="v2-fx-strip">
          {nodes.map((node, idx) => (
            <div
              key={node.id}
              className={`v2-fx-pill ${!node.enabled ? "bypassed" : ""} ${selectedFxId === node.id ? "selected" : ""}`}
            >
              <button
                type="button"
                style={{ background: "transparent", border: "none", padding: 0, color: "inherit", fontWeight: 600 }}
                onClick={() => openNode(node)}
                title={node.verification_notes || "Verified DSP node"}
              >
                {node.verified ? "✓" : "!"} {node.label}
              </button>
              <span style={{ fontSize: 10, color: "#7dd3fc" }}>[{node.scope}]</span>
              <button
                type="button"
                disabled={busy}
                style={{ padding: "1px 5px", fontSize: 10 }}
                onClick={() => void onUpdate(node.id, { enabled: !node.enabled })}
                title="Toggle Bypass"
              >
                {node.enabled ? "ON" : "OFF"}
              </button>
              {idx > 0 && (
                <button type="button" disabled={busy} style={{ padding: "1px 4px", fontSize: 10 }} onClick={() => void movePill(idx, -1)}>
                  ←
                </button>
              )}
              {idx < nodes.length - 1 && (
                <button type="button" disabled={busy} style={{ padding: "1px 4px", fontSize: 10 }} onClick={() => void movePill(idx, 1)}>
                  →
                </button>
              )}
              <button
                type="button"
                disabled={busy}
                style={{ padding: "1px 5px", fontSize: 10, color: "#fca5a5" }}
                onClick={() => {
                  if (selectedFxId === node.id) setSelectedFxId(null);
                  void onDelete(node.id);
                }}
              >
                ✕
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Dynamic Schema-Driven Parameter Popover */}
      {selectedNode && selectedSchema && (
        <div
          style={{
            marginTop: 12,
            padding: 12,
            borderRadius: 8,
            border: "1px solid rgba(56, 189, 248, 0.4)",
            background: "#0a101d",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <strong style={{ fontSize: 12, color: "#7dd3fc" }}>
              TUNE VERIFIED FX: {selectedNode.label} ({selectedNode.verification_notes})
            </strong>
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() => void onUpdate(selectedNode.id, { params: draftParams })}
            >
              ✓ Verify &amp; Apply Changes
            </button>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 10 }}>
            {selectedSchema.params.map((p) => {
              const cur = draftParams[p.name] ?? p.default;
              return (
                <div key={p.name} className="field" style={{ marginBottom: 0 }}>
                  <label>
                    {p.label}: <strong>{String(cur)}</strong> {p.unit}
                  </label>
                  {p.param_type === "choice" ? (
                    <select
                      value={String(cur)}
                      onChange={(e) => setDraftParams((prev) => ({ ...prev, [p.name]: e.target.value }))}
                    >
                      {p.choices.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="range"
                      min={p.min_val ?? 0}
                      max={p.max_val ?? 1}
                      step={p.step ?? 0.05}
                      value={Number(cur)}
                      onChange={(e) => setDraftParams((prev) => ({ ...prev, [p.name]: Number(e.target.value) }))}
                    />
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Pre-Attach Verified Effect Picker */}
      {showAdd && catalog && (
        <div
          style={{
            marginTop: 12,
            padding: 12,
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "#0a101d",
          }}
        >
          <div className="btn-row" style={{ marginBottom: 10 }}>
            <button
              type="button"
              className={addKind === "recipe" ? "primary" : ""}
              onClick={() => {
                setAddKind("recipe");
                setChosenId(catalog.recipes[0]?.id || "");
              }}
            >
              🎨 Creative FX Recipes ({catalog.recipes.length})
            </button>
            <button
              type="button"
              className={addKind === "plugin" ? "primary" : ""}
              onClick={() => {
                setAddKind("plugin");
                setChosenId(catalog.plugins[0]?.id || "");
              }}
            >
              🔧 Atomic DSP Plugins ({catalog.plugins.length})
            </button>
          </div>

          <div className="grid-2" style={{ marginBottom: 10 }}>
            <div className="field" style={{ marginBottom: 0 }}>
              <label>{addKind === "recipe" ? "Verified FX Recipe" : "Atomic DSP Plugin"}</label>
              <select value={chosenId} onChange={(e) => setChosenId(e.target.value)}>
                {addKind === "recipe"
                  ? catalog.recipes.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.label} ({r.steps.length} steps)
                      </option>
                    ))
                  : catalog.plugins.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label} [{p.category}]
                      </option>
                    ))}
              </select>
            </div>

            <div className="field" style={{ marginBottom: 0 }}>
              <label>Time / Section Automation Scope</label>
              <select value={scope} onChange={(e) => setScope(e.target.value)}>
                <option value="full">Full Track (Continuous Flow)</option>
                {sections.map((s) => (
                  <option key={s.id} value={`section:${s.id}`}>
                    Section: {s.name} ({Math.round(s.start_sec)}s–{Math.round(s.end_sec)}s)
                  </option>
                ))}
              </select>
            </div>
          </div>

          <button type="button" className="primary" disabled={busy} onClick={() => void handleAttachSubmit()}>
            ✓ Verify DSP Safety &amp; Attach to {title}
          </button>
        </div>
      )}
    </div>
  );
}
