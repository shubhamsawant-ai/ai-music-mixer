import { useState } from "react";
import type { ArrangementSection } from "../../types/sessionV2";

interface DirectorBarProps {
  sessionTitle?: string;
  sections?: ArrangementSection[];
  selectedSectionId?: string | null;
  busy?: boolean;
  onExecute: (instruction: string, targetSectionId?: string | null) => Promise<void>;
}

const QUICK_DIRECTIONS = [
  "Add Bollywood hall shimmer on Drop 1",
  "Make breakdown dreamy underwater and intimate",
  "Add pre-drop riser sweep on Pre-Drop Build",
  "Stretch Drop 1 by 4 bars and lift energy",
  "Add warm analog tape feel at -11.5 LUFS",
  "Add telephone radio intro vibe on Intro",
];

export function DirectorBar({
  sessionTitle,
  sections = [],
  selectedSectionId,
  busy = false,
  onExecute,
}: DirectorBarProps) {
  const [instruction, setInstruction] = useState("");
  const [targetSec, setTargetSec] = useState<string>(selectedSectionId || "");

  async function submit(textOverride?: string) {
    const cmd = (textOverride ?? instruction).trim();
    if (!cmd || busy) return;
    await onExecute(cmd, targetSec || selectedSectionId || null);
    if (!textOverride) setInstruction("");
  }

  return (
    <div className="v2-director-bar">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontSize: 11, fontWeight: 700, color: "#7dd3fc", letterSpacing: "0.06em" }}>
          FREE-HAND DIRECTOR BAR {sessionTitle ? `· ${sessionTitle.toUpperCase()}` : ""}
        </span>
        <span style={{ fontSize: 11, color: "var(--muted)" }}>
          Every command runs: Analyze → Judge → AI Update → Your Approval
        </span>
      </div>

      <div className="v2-director-row">
        <input
          className="v2-director-input"
          value={instruction}
          disabled={busy}
          onChange={(e) => setInstruction(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void submit();
            }
          }}
          placeholder="Tell the studio what to change (e.g. 'Add 1/8d vocal echo throw before drop, warm 122 BPM Sufi groove, stretch Drop 1 by 4 bars')..."
        />
        {sections.length > 0 && (
          <select
            style={{ width: "auto", minWidth: 150 }}
            value={targetSec}
            disabled={busy}
            onChange={(e) => setTargetSec(e.target.value)}
          >
            <option value="">Auto Scope</option>
            {sections.map((s) => (
              <option key={s.id} value={s.id}>
                Section: {s.name}
              </option>
            ))}
          </select>
        )}
        <button
          type="button"
          className="primary"
          disabled={busy || !instruction.trim()}
          onClick={() => void submit()}
        >
          {busy ? "Analyzing..." : "✨ Direct & Analyze"}
        </button>
      </div>

      <div className="v2-chip-row">
        {QUICK_DIRECTIONS.map((preset) => (
          <button
            key={preset}
            type="button"
            className="v2-chip"
            disabled={busy}
            onClick={() => void submit(preset)}
          >
            + {preset}
          </button>
        ))}
      </div>
    </div>
  );
}
