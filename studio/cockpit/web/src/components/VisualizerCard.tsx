import { useEffect, useRef, useState } from "react";
import {
  coverFileUrl,
  displayCoverName,
  normalizeCoverName,
  studioApi,
} from "../api/client";
import type { RunDetail, StudioOptions, TrackSpec } from "../types/studio";

interface VisualizerCardProps {
  detail: RunDetail;
  spec: TrackSpec;
  options: StudioOptions | null;
  selectedVersion: number;
  onChangeSpec: (patch: Partial<TrackSpec>) => void;
  onVideoRendered: () => Promise<void>;
  thumbnailPrefill?: { hook: string; badge: string; nonce: number } | null;
  notify: (msg: string) => void;
}

export function VisualizerCard({
  detail,
  spec,
  options,
  selectedVersion,
  onChangeSpec,
  onVideoRendered,
  thumbnailPrefill,
  notify,
}: VisualizerCardProps) {
  const [vizMode, setVizMode] = useState(spec.video_mode || "bass_quake");
  const [fps, setFps] = useState(30);
  const [duration, setDuration] = useState("");
  const [vertical, setVertical] = useState(false);

  const [hookTitle, setHookTitle] = useState("");
  const [softSub, setSoftSub] = useState("");
  const [accentTag, setAccentTag] = useState("");
  const [busyThumb, setBusyThumb] = useState(false);

  useEffect(() => {
    if (spec.video_mode) setVizMode(spec.video_mode);
    if (spec.fps) setFps(spec.fps);
    if (typeof spec.vertical === 'boolean') setVertical(spec.vertical);
  }, [spec.video_mode, spec.fps, spec.vertical]);

  useEffect(() => {
    if (!thumbnailPrefill) return;
    if (thumbnailPrefill.hook) setHookTitle(thumbnailPrefill.hook);
    if (thumbnailPrefill.badge) setSoftSub(thumbnailPrefill.badge);
  }, [thumbnailPrefill]);
  const [busyVideo, setBusyVideo] = useState(false);
  const [imgNonce, setImgNonce] = useState(Date.now());
  const fileRef = useRef<HTMLInputElement | null>(null);

  const baseSlug = detail.state?.base_slug || spec.slug || "mfx_track";
  const coverDisplay = displayCoverName(spec.cover_path);
  const thumbDisplay = displayCoverName(spec.thumbnail_path);
  const coverUrl = coverFileUrl(spec.cover_path, imgNonce);
  const thumbUrl = coverFileUrl(spec.thumbnail_path, imgNonce);

  async function persistMedia(payload: {
    cover_path?: string | null;
    thumbnail_path?: string | null;
  }) {
    try {
      await studioApi.updateRunMedia(detail.thread_id, {
        ...payload,
        slug: baseSlug,
      });
    } catch (err) {
      notify(`Save failed: ${(err as Error).message}`);
    }
  }

  function handleUploadFile(file: File | undefined) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        notify(`Uploading ${file.name} to cover_image/...`);
        const saved = await studioApi.uploadCover(
          file.name,
          String(reader.result || ""),
        );
        onChangeSpec({ cover_path: saved.path });
        await persistMedia({ cover_path: saved.path });
        setImgNonce(Date.now());
        notify(`Saved ${saved.filename} to cover_image/`);
      } catch (err) {
        notify(`Upload failed: ${(err as Error).message}`);
      }
    };
    reader.readAsDataURL(file);
  }

  async function handleGenerateThumb() {
    setBusyThumb(true);
    try {
      const outName = thumbDisplay || `${baseSlug}_thumb.png`;
      const res = await studioApi.generateThumbnail({
        filename: outName,
        title: hookTitle.trim() || spec.title || "MFX MIX",
        concept: spec.prompt || "",
        style: spec.style || "",
        subtitle: softSub.trim(),
        accent_tag: accentTag.trim(),
        bpm: spec.bpm || null,
        category: "gym",
        cover_path: normalizeCoverName(spec.cover_path) || null,
        thread_id: detail.thread_id,
        slug: baseSlug,
      });
      onChangeSpec({ thumbnail_path: res.path });
      setImgNonce(Date.now());
      notify(
        `Generated 16:9 thumbnail: ${res.path}${
          res.prompt_model ? ` (art direction by ${res.prompt_model})` : ""
        }`,
      );
    } catch (err) {
      notify(`Thumbnail generation failed: ${(err as Error).message}`);
    } finally {
      setBusyThumb(false);
    }
  }

  async function handleRenderVideo() {
    setBusyVideo(true);
    try {
      notify(`Rendering ${vizMode} MP4 for v${selectedVersion}...`);
      await studioApi.renderVideo(baseSlug, {
        mode: vizMode,
        vertical,
        fps,
        duration: duration.trim() ? Number(duration) : null,
        cover_path: normalizeCoverName(spec.cover_path) || null,
        version: selectedVersion,
      });
      await onVideoRendered();
      notify(`Rendered visualizer MP4 for v${selectedVersion}`);
    } catch (err) {
      notify(`Video render failed: ${(err as Error).message}`);
    } finally {
      setBusyVideo(false);
    }
  }

  return (
    <div className="card">
      <h3>
        <span>Visualizer &amp; Shorts Re-Renderer</span>
        <span className="ver-count-pill">Target: v{selectedVersion}</span>
      </h3>

      <div className="thumb-gen-box">
        <div
          className="btn-row"
          style={{ justifyContent: "space-between", marginBottom: 10 }}
        >
          <span
            style={{
              fontSize: 11,
              fontWeight: 700,
              textTransform: "uppercase",
              color: "var(--accent-2)",
            }}
          >
            YouTube Thumbnail Generator (16:9 · saved to cover_image/)
          </span>
          <button
            type="button"
            className="primary"
            disabled={busyThumb}
            onClick={handleGenerateThumb}
          >
            {busyThumb ? "Generating..." : "Generate 16:9 Thumbnail"}
          </button>
        </div>
        <div className="grid-4">
          <div className="field" style={{ margin: 0 }}>
            <label>Hook Title</label>
            <input
              value={hookTitle}
              onChange={(e) => setHookTitle(e.target.value)}
              placeholder={spec.title || "THE HARDEST GYM MUSIC"}
            />
          </div>
          <div className="field" style={{ margin: 0 }}>
            <label>Soft Info Badge</label>
            <input
              value={softSub}
              onChange={(e) => setSoftSub(e.target.value)}
              placeholder="HEAVY WORKOUT MOTIVATION"
            />
          </div>
          <div className="field" style={{ margin: 0 }}>
            <label>Accent Tag</label>
            <input
              value={accentTag}
              onChange={(e) => setAccentTag(e.target.value)}
              placeholder="BASS BOOSTED"
            />
          </div>
          <div className="field" style={{ margin: 0 }}>
            <label>Output Filename</label>
            <input
              value={thumbDisplay}
              placeholder={`${baseSlug}_thumb.png`}
              onChange={(e) =>
                onChangeSpec({
                  thumbnail_path: normalizeCoverName(e.target.value) || null,
                })
              }
              onBlur={() => {
                persistMedia({
                  thumbnail_path:
                    normalizeCoverName(spec.thumbnail_path) || null,
                });
                setImgNonce(Date.now());
              }}
            />
          </div>
        </div>
      </div>

      <div className="grid-3" style={{ marginTop: 10 }}>
        <div className="field">
          <label>Visualizer Mode</label>
          <select value={vizMode} onChange={(e) => { setVizMode(e.target.value); onChangeSpec({ video_mode: e.target.value }); }}>
            {(
              options?.video_modes || [
                "psy_vortex",
                "bass_quake",
                "cyber_bars",
                "neon_rings",
              ]
            ).map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>FPS</label>
          <input
            type="number"
            min={15}
            max={60}
            value={fps}
            onChange={(e) => { const n = Number(e.target.value); setFps(n); onChangeSpec({ fps: n }); }}
          />
        </div>
        <div className="field">
          <label>Duration (sec)</label>
          <input
            type="number"
            min={5}
            max={300}
            value={duration}
            onChange={(e) => setDuration(e.target.value)}
            placeholder="Full"
          />
        </div>
      </div>
      <div className="field">
        <label>Cover Image Filename (from cover_image/)</label>
        <div className="cover-field-row">
          <input
            value={coverDisplay}
            placeholder="Filename in cover_image/ (e.g. gym_cover.png)"
            onChange={(e) =>
              onChangeSpec({
                cover_path: normalizeCoverName(e.target.value) || null,
              })
            }
            onBlur={() => {
              persistMedia({
                cover_path: normalizeCoverName(spec.cover_path) || null,
              });
              setImgNonce(Date.now());
            }}
          />
          <button type="button" onClick={() => fileRef.current?.click()}>
            Upload
          </button>
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            style={{ display: "none" }}
            onChange={(e) => {
              handleUploadFile(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </div>
      </div>

      <label className="check-inline" style={{ marginTop: 10 }}>
        <input
          type="checkbox"
          checked={vertical}
          onChange={(e) => { setVertical(e.target.checked); onChangeSpec({ vertical: e.target.checked }); }}
        />
        <span>9:16 Vertical YouTube Shorts (--vertical)</span>
      </label>
      <div className="btn-row" style={{ marginTop: 10 }}>
        <button
          type="button"
          className="primary"
          disabled={busyVideo}
          onClick={handleRenderVideo}
        >
          {busyVideo
            ? "Rendering MP4..."
            : `Render Visualizer MP4 (v${selectedVersion})`}
        </button>
      </div>

      {(coverUrl || thumbUrl) && (
        <div className="viz-previews-row">
          {coverUrl && (
            <div className="cover-preview-box">
              <div className="cpb-head">
                <span>
                  Cover: <code>{normalizeCoverName(spec.cover_path)}</code>
                </span>
                <button
                  type="button"
                  style={{ padding: "2px 8px", fontSize: 11 }}
                  onClick={() => {
                    onChangeSpec({ cover_path: null });
                    persistMedia({ cover_path: null });
                  }}
                >
                  Clear
                </button>
              </div>
              <img src={coverUrl} alt="Cover Preview" />
            </div>
          )}
          {thumbUrl && (
            <div className="cover-preview-box">
              <div className="cpb-head">
                <span>
                  YouTube Thumbnail (16:9):{" "}
                  <code>{normalizeCoverName(spec.thumbnail_path)}</code>
                </span>
                <button
                  type="button"
                  style={{ padding: "2px 8px", fontSize: 11 }}
                  onClick={() => {
                    onChangeSpec({ thumbnail_path: null });
                    persistMedia({ thumbnail_path: null });
                  }}
                >
                  Clear
                </button>
              </div>
              <img src={thumbUrl} alt="YouTube Thumbnail Preview" />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
