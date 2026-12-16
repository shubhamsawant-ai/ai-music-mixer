import type { DawBus, SessionLayer } from "../../types/sessionV2";

interface DawMixerConsoleProps {
  layers: SessionLayer[];
  buses: DawBus[];
  busy?: boolean;
  onUpdateLayer: (layerId: string, patch: Partial<SessionLayer>) => Promise<void>;
  onUpdateBus: (busId: string, patch: Partial<DawBus>) => Promise<void>;
}

export function DawMixerConsole({
  layers,
  buses,
  busy = false,
  onUpdateLayer,
  onUpdateBus,
}: DawMixerConsoleProps) {
  return (
    <div className="card">
      <h3>
        <span>Full-Fledged DAW Mixer Console · Channel Strips, De-Esser, Buses &amp; Aux Sends</span>
        <span style={{ fontSize: 11, color: "var(--muted)" }}>
          Trim · Phase · HPF · De-Esser · 3-Band EQ · Comp · Bus Routing · Aux Reverb/Delay
        </span>
      </h3>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 10, marginBottom: 14 }}>
        {layers.map((layer) => {
          const sends = layer.sends || { aux_reverb: -18, aux_delay: -24 };
          return (
            <div
              key={layer.id}
              style={{
                padding: 10,
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "#080d18",
                display: "flex",
                flexDirection: "column",
                gap: 8,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                <div>
                  <strong style={{ fontSize: 12 }}>{layer.label}</strong>
                  <div style={{ fontSize: 10, color: "var(--muted)" }}>
                    {layer.kind} · Bus: <code>{layer.bus_id || "bus_instrumental"}</code>
                  </div>
                </div>
                <div className="btn-row" style={{ gap: 4 }}>
                  <button
                    type="button"
                    disabled={busy}
                    title="Polarity / Phase Invert (Ø)"
                    style={layer.phase_invert ? { borderColor: "#38bdf8", color: "#7dd3fc", padding: "2px 6px", fontSize: 11 } : { padding: "2px 6px", fontSize: 11 }}
                    onClick={() => void onUpdateLayer(layer.id, { phase_invert: !layer.phase_invert })}
                  >
                    Ø
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    style={layer.muted ? { borderColor: "#f87171", color: "#fca5a5", padding: "2px 7px", fontSize: 11 } : { padding: "2px 7px", fontSize: 11 }}
                    onClick={() => void onUpdateLayer(layer.id, { muted: !layer.muted })}
                  >
                    M
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    style={layer.solo ? { borderColor: "#fcd34d", color: "#fcd34d", padding: "2px 7px", fontSize: 11 } : { padding: "2px 7px", fontSize: 11 }}
                    onClick={() => void onUpdateLayer(layer.id, { solo: !layer.solo })}
                  >
                    S
                  </button>
                </div>
              </div>

              <div className="field" style={{ marginBottom: 0 }}>
                <label>Output Bus Routing</label>
                <select
                  value={layer.bus_id || "bus_instrumental"}
                  disabled={busy}
                  onChange={(e) => void onUpdateLayer(layer.id, { bus_id: e.target.value })}
                >
                  <option value="bus_lead_vocal">Lead Vocal Bus</option>
                  <option value="bus_harmony">Harmony &amp; Ad-Lib Bus</option>
                  <option value="bus_instrumental">Music / Beat Bus</option>
                  <option value="master">Direct Master Bus</option>
                </select>
              </div>

              <div className="grid-2">
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>HPF: {Math.round(layer.hpf_hz ?? 80)} Hz</label>
                  <input
                    type="range"
                    min={25}
                    max={250}
                    step={5}
                    defaultValue={layer.hpf_hz ?? 80}
                    key={`hpf-${layer.id}-${layer.hpf_hz}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, { hpf_hz: Number((e.target as HTMLInputElement).value) })
                    }
                  />
                </div>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>De-Esser: {Math.round((layer.deesser_amount ?? 0) * 100)}%</label>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    defaultValue={layer.deesser_amount ?? 0}
                    key={`deess-${layer.id}-${layer.deesser_amount}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, { deesser_amount: Number((e.target as HTMLInputElement).value) })
                    }
                  />
                </div>
              </div>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 6 }}>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Low {layer.eq_low_db ?? 0}dB</label>
                  <input
                    type="range"
                    min={-9}
                    max={9}
                    step={0.5}
                    defaultValue={layer.eq_low_db ?? 0}
                    key={`eql-${layer.id}-${layer.eq_low_db}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, { eq_low_db: Number((e.target as HTMLInputElement).value) })
                    }
                  />
                </div>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Mid {layer.eq_mid_db ?? 0}dB</label>
                  <input
                    type="range"
                    min={-9}
                    max={9}
                    step={0.5}
                    defaultValue={layer.eq_mid_db ?? 0}
                    key={`eqm-${layer.id}-${layer.eq_mid_db}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, { eq_mid_db: Number((e.target as HTMLInputElement).value) })
                    }
                  />
                </div>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Air {layer.eq_high_db ?? 0}dB</label>
                  <input
                    type="range"
                    min={-9}
                    max={9}
                    step={0.5}
                    defaultValue={layer.eq_high_db ?? 0}
                    key={`eqh-${layer.id}-${layer.eq_high_db}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, { eq_high_db: Number((e.target as HTMLInputElement).value) })
                    }
                  />
                </div>
              </div>

              <div className="grid-2">
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Reverb Send: {sends.aux_reverb ?? -18} dB</label>
                  <input
                    type="range"
                    min={-48}
                    max={0}
                    step={1}
                    defaultValue={sends.aux_reverb ?? -18}
                    key={`rev-${layer.id}-${sends.aux_reverb}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, {
                        sends: { ...sends, aux_reverb: Number((e.target as HTMLInputElement).value) },
                      })
                    }
                  />
                </div>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Delay Send: {sends.aux_delay ?? -24} dB</label>
                  <input
                    type="range"
                    min={-48}
                    max={0}
                    step={1}
                    defaultValue={sends.aux_delay ?? -24}
                    key={`dly-${layer.id}-${sends.aux_delay}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, {
                        sends: { ...sends, aux_delay: Number((e.target as HTMLInputElement).value) },
                      })
                    }
                  />
                </div>
              </div>

              <div className="grid-2">
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Pan: {layer.pan === 0 ? "C" : layer.pan < 0 ? `${Math.round(Math.abs(layer.pan) * 100)}L` : `${Math.round(layer.pan * 100)}R`}</label>
                  <input
                    type="range"
                    min={-1}
                    max={1}
                    step={0.05}
                    defaultValue={layer.pan}
                    key={`pan-${layer.id}-${layer.pan}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, { pan: Number((e.target as HTMLInputElement).value) })
                    }
                  />
                </div>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Fader: {layer.gain_db >= 0 ? "+" : ""}{layer.gain_db} dB</label>
                  <input
                    type="range"
                    min={-18}
                    max={6}
                    step={0.5}
                    defaultValue={layer.gain_db}
                    key={`fader-${layer.id}-${layer.gain_db}`}
                    onMouseUp={(e) =>
                      void onUpdateLayer(layer.id, { gain_db: Number((e.target as HTMLInputElement).value) })
                    }
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {buses.length > 0 && (
        <div>
          <div style={{ fontSize: 11, fontWeight: 700, color: "#7dd3fc", marginBottom: 8 }}>
            GROUP BUSES &amp; AUX RETURNS (STEM BOUNCE BUSES)
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 8 }}>
            {buses.map((bus) => (
              <div
                key={bus.id}
                style={{
                  padding: 8,
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "#0a101d",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                  <strong style={{ fontSize: 11 }}>{bus.label}</strong>
                  <div className="btn-row" style={{ gap: 4 }}>
                    <button
                      type="button"
                      disabled={busy}
                      style={bus.muted ? { borderColor: "#f87171", color: "#fca5a5", padding: "1px 6px", fontSize: 10 } : { padding: "1px 6px", fontSize: 10 }}
                      onClick={() => void onUpdateBus(bus.id, { muted: !bus.muted })}
                    >
                      M
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      style={bus.solo ? { borderColor: "#fcd34d", color: "#fcd34d", padding: "1px 6px", fontSize: 10 } : { padding: "1px 6px", fontSize: 10 }}
                      onClick={() => void onUpdateBus(bus.id, { solo: !bus.solo })}
                    >
                      S
                    </button>
                  </div>
                </div>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label>Bus Gain: {bus.gain_db >= 0 ? "+" : ""}{bus.gain_db} dB</label>
                  <input
                    type="range"
                    min={-18}
                    max={6}
                    step={0.5}
                    defaultValue={bus.gain_db}
                    key={`bgain-${bus.id}-${bus.gain_db}`}
                    onMouseUp={(e) =>
                      void onUpdateBus(bus.id, { gain_db: Number((e.target as HTMLInputElement).value) })
                    }
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
