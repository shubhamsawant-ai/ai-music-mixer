import { useState } from "react";
import { MultiVocalMashupCard } from "../components/MultiVocalMashupCard";
import type { StudioOptions, VocalLibraryItem } from "../types/studio";

interface VocalsMashupPageProps {
  options: StudioOptions | null;
  vocals: VocalLibraryItem[];
  busy: boolean;
  onRefreshVocals: () => Promise<void>;
  onRegistryUpdated: () => Promise<void>;
  onMashupRendered: (threadId: string) => Promise<void>;
  onLaunchSessionFromVocals: (paths: string[], mode: "remix" | "mashup") => Promise<void>;
  notify: (msg: string) => void;
}

export function VocalsMashupPage({
  options,
  vocals,
  busy,
  onRefreshVocals,
  onRegistryUpdated,
  onMashupRendered,
  onLaunchSessionFromVocals,
  notify,
}: VocalsMashupPageProps) {
  const [selectedPaths, setSelectedPaths] = useState<string[]>([]);

  function togglePath(path: string) {
    setSelectedPaths((prev) => (prev.includes(path) ? prev.filter((p) => p !== path) : [...prev, path]));
  }

  return (
    <div className="v2-page">
      <div className="card">
        <h3>
          <span>
            Vocal Stem Library (`vocal/`) · Bridge Directly into Studio v2 Timeline &amp; Verified FX
          </span>
          <div className="btn-row">
            <button type="button" onClick={() => void onRefreshVocals()}>
              ↻ Refresh Library
            </button>
            <button
              type="button"
              className="primary"
              disabled={busy || selectedPaths.length === 0}
              onClick={() =>
                void onLaunchSessionFromVocals(
                  selectedPaths,
                  selectedPaths.length >= 2 ? "mashup" : "remix",
                )
              }
            >
              🎛 Send {selectedPaths.length || ""} Selected to Studio v2 Precision Gate →
            </button>
          </div>
        </h3>

        {vocals.length === 0 ? (
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            No songs in <code>vocal/</code> yet. Upload 1–5 tracks below to extract stems, analyze BPM/Key, and mix.
          </div>
        ) : (
          <div className="v2-chip-row">
            {vocals.map((v) => {
              const active = selectedPaths.includes(v.path);
              return (
                <button
                  key={v.id}
                  type="button"
                  className="v2-chip"
                  style={
                    active
                      ? { borderColor: "#38bdf8", background: "rgba(56,189,248,0.18)", color: "#e2e8f0" }
                      : undefined
                  }
                  onClick={() => togglePath(v.path)}
                >
                  {active ? "✓ " : "+ "}
                  {v.label} {v.bpm ? `· ${v.bpm} BPM` : ""} {v.key ? `· ${v.key}` : ""}
                  {v.has_vocal_stem ? " [Stem ✓]" : ""}
                </button>
              );
            })}
          </div>
        )}
      </div>

      <MultiVocalMashupCard
        forceOpen={true}
        options={options}
        onRegistryUpdated={onRegistryUpdated}
        onMashupRendered={onMashupRendered}
        notify={notify}
      />
    </div>
  );
}
