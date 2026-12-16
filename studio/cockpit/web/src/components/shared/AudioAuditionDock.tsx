import { useEffect, useRef } from "react";
import { sessionV2Api } from "../../api/sessionV2Client";
import type { PreviewClipResult, SessionManifest } from "../../types/sessionV2";

interface AudioAuditionDockProps {
  session: SessionManifest | null;
  activeRev: number | null;
  activePreview: PreviewClipResult | null;
  libraryAudioUrl?: string | null;
  onSelectRev: (rev: number | null) => void;
  onClearPreview: () => void;
}

export function AudioAuditionDock({
  session,
  activeRev,
  activePreview,
  libraryAudioUrl = null,
  onSelectRev,
  onClearPreview,
}: AudioAuditionDockProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const renderedRevs = (session?.revisions || []).filter(
    (r) => r.artifacts && Boolean(r.artifacts.master_wav || r.artifacts.mp3),
  );
  const hasLatestMaster = Boolean(session?.artifacts?.master_wav || session?.artifacts?.mp3);

  const audioUrl = activePreview
    ? activePreview.audio_url
    : session && hasLatestMaster
      ? sessionV2Api.getAudioUrl(session.session_id, { rev: activeRev })
      : libraryAudioUrl || null;

  useEffect(() => {
    if (audioRef.current && audioUrl) {
      audioRef.current.load();
    }
  }, [audioUrl]);

  if (!session) return null;

  return (
    <div className="v2-dock">
      <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 200 }}>
        <strong style={{ fontSize: 13 }}>
          {session.spec.title}{" "}
          <span style={{ fontSize: 11, color: "#7dd3fc", fontWeight: 500 }}>
            {activePreview
              ? `· Preview: ${activePreview.window_label}`
              : activeRev != null
                ? `· A/B Rev ${activeRev}`
                : "· Latest Master"}
          </span>
        </strong>
        <span style={{ fontSize: 11, color: "var(--muted)" }}>
          {Math.round(session.spec.master_bpm)} BPM · {session.spec.master_key} · {session.spec.target_lufs} LUFS ·{" "}
          {session.spec.language} · {session.gate_stage.toUpperCase()}
        </span>
      </div>

      <div style={{ flex: "1 1 320px", maxWidth: 540 }}>
        {audioUrl ? (
          <audio ref={audioRef} controls style={{ width: "100%", height: 36 }} src={audioUrl} />
        ) : (
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            Approve the session gate and render v1 to audition audio &amp; A/B revisions here.
          </div>
        )}
      </div>

      <div className="btn-row">
        {activePreview && (
          <button type="button" style={{ fontSize: 11 }} onClick={onClearPreview}>
            ✕ Back to Master
          </button>
        )}
        {renderedRevs.length > 0 && (
          <select
            style={{ width: "auto", fontSize: 12 }}
            value={activeRev == null ? "" : String(activeRev)}
            onChange={(e) => {
              onClearPreview();
              onSelectRev(e.target.value ? Number(e.target.value) : null);
            }}
          >
            <option value="">Latest Master</option>
            {renderedRevs.map((r) => (
              <option key={r.rev} value={String(r.rev)}>
                A/B v{String(r.artifacts.version ?? r.rev)} ({r.trigger})
              </option>
            ))}
          </select>
        )}
      </div>
    </div>
  );
}
