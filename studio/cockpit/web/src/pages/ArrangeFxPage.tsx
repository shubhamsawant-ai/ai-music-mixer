import { ApprovalGateCard } from "../components/shared/ApprovalGateCard";
import { DawMixerConsole } from "../components/shared/DawMixerConsole";
import { DirectorBar } from "../components/shared/DirectorBar";
import { FxPillStrip } from "../components/shared/FxPillStrip";
import { WaveformTimeline } from "../components/shared/WaveformTimeline";
import type {
  ArrangementSection,
  CockpitPageId,
  DawBus,
  DirtyStatus,
  FxCatalog,
  SessionLayer,
  SessionManifest,
} from "../types/sessionV2";

interface ArrangeFxPageProps {
  session: SessionManifest | null;
  dirtyStatus: DirtyStatus | null;
  fxCatalog: FxCatalog | null;
  selectedSectionId: string | null;
  busy: boolean;
  onSelectSection: (sectionId: string) => void;
  onDirectorCommand: (instruction: string, targetSectionId?: string | null) => Promise<void>;
  onUpdateSection: (patch: Partial<ArrangementSection> & { id: string }) => Promise<void>;
  onUpdateLayer: (layerId: string, patch: Partial<SessionLayer>) => Promise<void>;
  onUpdateBus: (busId: string, patch: Partial<DawBus>) => Promise<void>;
  onAttachFx: (payload: {
    target_id: string;
    plugin_id?: string;
    recipe_id?: string;
    params?: Record<string, unknown>;
    scope: string;
  }) => Promise<void>;
  onUpdateFx: (
    fxId: string,
    payload: { params?: Record<string, unknown>; scope?: string; enabled?: boolean },
  ) => Promise<void>;
  onDeleteFx: (fxId: string) => Promise<void>;
  onReorderFx: (targetId: string, orderedIds: string[]) => Promise<void>;
  onPreviewSection: (sectionId: string) => Promise<void>;
  onPatchRenderSection: (sectionId: string) => Promise<void>;
  onRecheck: () => Promise<void>;
  onApprove: (opts: { apply_ai_patch: boolean; override: boolean; note: string }) => Promise<void>;
  onRender: (opts: { force_full_regen?: boolean }) => Promise<void>;
  onNavigate: (page: CockpitPageId) => void;
}

export function ArrangeFxPage({
  session,
  dirtyStatus,
  fxCatalog,
  selectedSectionId,
  busy,
  onSelectSection,
  onDirectorCommand,
  onUpdateSection,
  onUpdateLayer,
  onUpdateBus,
  onAttachFx,
  onUpdateFx,
  onDeleteFx,
  onReorderFx,
  onPreviewSection,
  onPatchRenderSection,
  onRecheck,
  onApprove,
  onRender,
  onNavigate,
}: ArrangeFxPageProps) {
  if (!session) {
    return (
      <div className="v2-page">
        <div className="card">
          <h3>No Active Session Selected</h3>
          <p style={{ fontSize: 13, color: "var(--muted)" }}>
            Create a new session (original idea, YouTube vibe/stem, or local track) or open one from Library to arrange sections and attach verified FX.
          </p>
          <div className="btn-row">
            <button type="button" className="primary" onClick={() => onNavigate("studio")}>
              ✨ Go to Studio Intake
            </button>
            <button type="button" onClick={() => onNavigate("library")}>
              📚 Open Library
            </button>
          </div>
        </div>
      </div>
    );
  }

  const rawPeaks = session.artifacts?.waveform_peaks;
  const peaks: number[] = Array.isArray(rawPeaks) ? rawPeaks.map((n) => Number(n) || 0) : [];
  const hasAudio = Boolean(session.artifacts?.master_wav || session.artifacts?.raw_wav);
  const totalDur =
    Number(session.artifacts?.duration_sec) ||
    session.sections[session.sections.length - 1]?.end_sec ||
    session.spec.target_duration_sec;

  return (
    <div className="v2-page">
      <DirectorBar
        sessionTitle={session.spec.title}
        sections={session.sections}
        selectedSectionId={selectedSectionId}
        busy={busy}
        onExecute={onDirectorCommand}
      />

      <WaveformTimeline
        sections={session.sections}
        peaks={peaks}
        totalDurationSec={totalDur}
        selectedSectionId={selectedSectionId}
        masterFx={session.master_fx}
        onSelectSection={onSelectSection}
        onUpdateSection={onUpdateSection}
        onPreviewSection={onPreviewSection}
        onPatchRenderSection={onPatchRenderSection}
        canRender={session.approved_for_render}
        hasAudio={hasAudio}
        busy={busy}
      />

      <DawMixerConsole
        layers={session.layers}
        buses={session.buses || []}
        busy={busy}
        onUpdateLayer={onUpdateLayer}
        onUpdateBus={onUpdateBus}
      />

      <FxPillStrip
        title="Master Bus Verified FX Chain"
        targetId="master"
        nodes={session.master_fx}
        catalog={fxCatalog}
        sections={session.sections}
        busy={busy}
        onAttach={onAttachFx}
        onUpdate={onUpdateFx}
        onDelete={onDeleteFx}
        onReorder={onReorderFx}
      />

      {/* Per-Layer Mixer + Per-Layer Verified FX */}
      <div className="card">
        <h3>
          <span>Session Layers ({session.layers.length})</span>
          <span style={{ fontSize: 11, color: "var(--muted)" }}>
            Adjust gain/mute or attach layer-specific verified FX pills
          </span>
        </h3>
        <div style={{ display: "grid", gap: 12 }}>
          {session.layers.map((layer) => (
            <div
              key={layer.id}
              style={{
                padding: 12,
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "#0a101d",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 8 }}>
                <div>
                  <strong style={{ fontSize: 13 }}>{layer.label}</strong>{" "}
                  <span className="ver-count-pill">{layer.kind}</span>
                  {layer.detected_bpm && (
                    <span style={{ fontSize: 11, color: "var(--muted)", marginLeft: 8 }}>
                      {layer.detected_bpm} BPM ({layer.stretch_ratio}x) · {layer.detected_key || "—"} (
                      {layer.pitch_shift_semitones >= 0 ? "+" : ""}
                      {layer.pitch_shift_semitones} st)
                    </span>
                  )}
                </div>
                <div className="btn-row" style={{ alignItems: "center" }}>
                  <label style={{ fontSize: 11, display: "inline-flex", alignItems: "center", gap: 6, margin: 0 }}>
                    Gain {layer.gain_db >= 0 ? "+" : ""}
                    {layer.gain_db} dB
                    <input
                      type="range"
                      min={-12}
                      max={6}
                      step={0.5}
                      defaultValue={layer.gain_db}
                      key={`gain-${layer.id}-${layer.gain_db}`}
                      style={{ width: 96 }}
                      onMouseUp={(e) =>
                        void onUpdateLayer(layer.id, { gain_db: Number((e.target as HTMLInputElement).value) })
                      }
                    />
                  </label>
                  <button
                    type="button"
                    disabled={busy}
                    style={layer.muted ? { borderColor: "#f87171", color: "#fca5a5" } : undefined}
                    onClick={() => void onUpdateLayer(layer.id, { muted: !layer.muted })}
                  >
                    {layer.muted ? "Muted" : "Mute"}
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    style={layer.solo ? { borderColor: "#fcd34d", color: "#fcd34d" } : undefined}
                    onClick={() => void onUpdateLayer(layer.id, { solo: !layer.solo })}
                  >
                    {layer.solo ? "Soloed" : "Solo"}
                  </button>
                </div>
              </div>

              <FxPillStrip
                title={`${layer.label} FX`}
                targetId={layer.id}
                nodes={layer.fx_chain}
                catalog={fxCatalog}
                sections={session.sections}
                busy={busy}
                onAttach={onAttachFx}
                onUpdate={onUpdateFx}
                onDelete={onDeleteFx}
                onReorder={onReorderFx}
              />
            </div>
          ))}
        </div>
      </div>

      <ApprovalGateCard
        session={session}
        dirtyStatus={dirtyStatus}
        busy={busy}
        onRecheck={onRecheck}
        onApprove={onApprove}
        onRender={onRender}
      />
    </div>
  );
}
