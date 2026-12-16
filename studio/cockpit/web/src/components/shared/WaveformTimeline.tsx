import { useEffect, useRef } from "react";
import type { ArrangementSection, FxNode } from "../../types/sessionV2";

interface WaveformTimelineProps {
  sections: ArrangementSection[];
  peaks: number[];
  totalDurationSec: number;
  selectedSectionId: string | null;
  masterFx: FxNode[];
  onSelectSection: (sectionId: string) => void;
  onUpdateSection: (patch: Partial<ArrangementSection> & { id: string }) => Promise<void>;
  onPreviewSection: (sectionId: string) => Promise<void>;
  onPatchRenderSection: (sectionId: string) => Promise<void>;
  canRender: boolean;
  hasAudio: boolean;
  busy?: boolean;
}

function fmtSec(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function WaveformTimeline({
  sections,
  peaks,
  totalDurationSec,
  selectedSectionId,
  masterFx,
  onSelectSection,
  onUpdateSection,
  onPreviewSection,
  onPatchRenderSection,
  canRender,
  hasAudio,
  busy = false,
}: WaveformTimelineProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const selected = sections.find((s) => s.id === selectedSectionId) || sections[0] || null;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#070c17";
    ctx.fillRect(0, 0, w, h);

    const safeTotal = Math.max(1, totalDurationSec || sections[sections.length - 1]?.end_sec || 180);

    // Draw section highlight background
    if (selected) {
      const x1 = (selected.start_sec / safeTotal) * w;
      const x2 = (selected.end_sec / safeTotal) * w;
      ctx.fillStyle = "rgba(56, 189, 248, 0.14)";
      ctx.fillRect(x1, 0, Math.max(2, x2 - x1), h);
    }

    // Draw waveform peaks (or energy curve preview before first render)
    const mid = h / 2;
    if (peaks.length > 0) {
      const barW = w / peaks.length;
      for (let i = 0; i < peaks.length; i++) {
        const amp = Math.max(0.05, peaks[i]) * (h * 0.44);
        ctx.fillStyle = "#38bdf8";
        ctx.fillRect(i * barW, mid - amp, Math.max(1, barW - 1), amp * 2);
      }
    } else {
      for (const sec of sections) {
        const x1 = (sec.start_sec / safeTotal) * w;
        const x2 = (sec.end_sec / safeTotal) * w;
        const amp = Math.max(0.15, sec.energy) * (h * 0.36);
        ctx.fillStyle = sec.id === selected?.id ? "rgba(56, 189, 248, 0.55)" : "rgba(148, 163, 184, 0.25)";
        ctx.fillRect(x1 + 1, mid - amp, Math.max(2, x2 - x1 - 2), amp * 2);
      }
    }
  }, [peaks, sections, selected, totalDurationSec]);

  return (
    <div className="card">
      <h3>
        <span>
          ~{Math.round(totalDurationSec)}s Single-Flow Arrangement &amp; Partial Timeframe Editor
        </span>
        <span style={{ fontSize: 11, color: "var(--muted)" }}>
          Click any section to stretch bars, edit mood/energy, preview FX, or patch-render that timeframe
        </span>
      </h3>

      <canvas
        ref={canvasRef}
        width={960}
        height={84}
        style={{ width: "100%", height: 84, borderRadius: 8, border: "1px solid var(--border)" }}
      />

      <div className="v2-timeline-strip">
        {sections.map((sec) => {
          const dur = Math.max(1, sec.end_sec - sec.start_sec);
          const fxCount = masterFx.filter((f) => f.enabled && f.scope === `section:${sec.id}`).length;
          return (
            <div
              key={sec.id}
              className={`v2-sec-block ${selected?.id === sec.id ? "selected" : ""}`}
              style={{ flex: `${dur} 1 0` }}
              onClick={() => onSelectSection(sec.id)}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 4 }}>
                <strong style={{ fontSize: 11 }}>{sec.name}</strong>
                {fxCount > 0 && (
                  <span style={{ fontSize: 10, color: "#6ee7b7" }}>FX×{fxCount}</span>
                )}
              </div>
              <div style={{ fontSize: 10, color: "var(--muted)" }}>
                {fmtSec(sec.start_sec)}–{fmtSec(sec.end_sec)} · {sec.bars}b
              </div>
              <div className="v2-energy-bar">
                <div className="v2-energy-fill" style={{ width: `${Math.round(sec.energy * 100)}%` }} />
              </div>
            </div>
          );
        })}
      </div>

      {selected && (
        <div
          style={{
            marginTop: 12,
            padding: 12,
            borderRadius: 8,
            border: "1px solid var(--border)",
            background: "#0a101d",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8, flexWrap: "wrap", gap: 8 }}>
            <strong style={{ fontSize: 12, color: "#7dd3fc" }}>
              SELECTED TIMEFRAME: {selected.name} ({fmtSec(selected.start_sec)} – {fmtSec(selected.end_sec)} · {selected.bars} bars)
            </strong>
            <div className="btn-row">
              {hasAudio && (
                <button type="button" disabled={busy} onClick={() => void onPreviewSection(selected.id)}>
                  ▶ Fast Audition Section
                </button>
              )}
              {hasAudio && canRender && (
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() => void onPatchRenderSection(selected.id)}
                >
                  ✂️ Patch-Render This Section Only
                </button>
              )}
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "120px 160px 1fr", gap: 10, alignItems: "end" }}>
            <div className="field" style={{ marginBottom: 0 }}>
              <label>Bars (Stretch)</label>
              <input
                type="number"
                min={2}
                max={64}
                step={2}
                defaultValue={selected.bars}
                key={`bars-${selected.id}-${selected.bars}`}
                onBlur={(e) => {
                  const val = Math.max(2, Number(e.target.value) || selected.bars);
                  if (val !== selected.bars) void onUpdateSection({ id: selected.id, bars: val });
                }}
              />
            </div>

            <div className="field" style={{ marginBottom: 0 }}>
              <label>Energy ({Math.round(selected.energy * 100)}%)</label>
              <input
                type="range"
                min={0.1}
                max={1.0}
                step={0.05}
                defaultValue={selected.energy}
                key={`en-${selected.id}-${selected.energy}`}
                onMouseUp={(e) => {
                  const val = Number((e.target as HTMLInputElement).value);
                  if (Math.abs(val - selected.energy) > 0.01) {
                    void onUpdateSection({ id: selected.id, energy: val });
                  }
                }}
              />
            </div>

            <div className="field" style={{ marginBottom: 0 }}>
              <label>Emotional / Production Note (re-runs Analyze → Judge)</label>
              <input
                defaultValue={selected.mood_note}
                key={`note-${selected.id}-${selected.mood_note}`}
                onBlur={(e) => {
                  const v = e.target.value.trim();
                  if (v !== selected.mood_note) void onUpdateSection({ id: selected.id, mood_note: v });
                }}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
