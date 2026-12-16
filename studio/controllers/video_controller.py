from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict
from pathlib import Path

from studio.config.settings import VIDEO_SIZE_LANDSCAPE, VIDEO_SIZE_VERTICAL
from studio.models.requests import VideoRenderRequest
from studio.models.track import (
    RetentionSignals,
    SeoInputContext,
    TrackArtifacts,
    _sanitize_track_name,
)
from studio.services.seo_service import SeoService
from studio.utils.system import keep_mac_awake

logger = logging.getLogger("studio.controllers.video")


def _is_already_cleaned(audio_path: Path, target_dir: Path) -> bool:
    """Checks filename and sibling track.json to prevent accidental double DSP cleanup."""
    if audio_path.stem.endswith("_cleaned"):
        return True
    for candidate_dir in (audio_path.parent, target_dir):
        manifest = candidate_dir / "track.json"
        if manifest.exists():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                if data.get("clean_ai_artifacts") is True:
                    return True
            except Exception:
                pass
    return False


def _load_existing_manifest(target_dir: Path, audio_path: Path) -> dict:
    for candidate_dir in (target_dir, audio_path.parent):
        manifest = candidate_dir / "track.json"
        if manifest.exists():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {}


class VideoController:
    """Standalone controller for rendering beat-reactive visualizers into output/<name>/ + YouTube SEO."""

    def __init__(self, seo_service: SeoService | None = None) -> None:
        self.seo_service = seo_service or SeoService()

    def execute(self, req: VideoRenderRequest) -> TrackArtifacts:
        from studio.services.mastering_service import clean_wav_file
        from studio.services.visualizer_service import render_visualizer

        t0 = time.time()
        w, h = VIDEO_SIZE_VERTICAL if req.vertical else VIDEO_SIZE_LANDSCAPE
        suffix = f"{req.mode}_vertical" if req.vertical else req.mode

        target_dir = TrackArtifacts.resolve_track_dir(
            req.output_dir, req.audio_path, create_dir=True
        )
        clean_stem = _sanitize_track_name(req.audio_path.stem)

        audio_for_video = req.audio_path
        cleaned_wav: Path | None = None
        seo_package = None

        with keep_mac_awake():
            if req.clean_audio:
                if not req.force_clean_audio and _is_already_cleaned(
                    req.audio_path, target_dir
                ):
                    logger.warning(
                        "Skipping --clean-audio for '%s' (already cleaned per track.json / filename). "
                        "Pass --force-clean-audio to override.",
                        req.audio_path.name,
                    )
                else:
                    cleaned_wav = target_dir / f"{clean_stem}_cleaned.wav"
                    logger.info(
                        "Running Hybrid Adaptive ACE-Step cleanup -> '%s'", cleaned_wav
                    )
                    audio_for_video, _ = clean_wav_file(req.audio_path, cleaned_wav)

            out = req.out_path or (target_dir / f"{clean_stem}_{suffix}.mp4")
            video_path = Path(
                render_visualizer(
                    audio_path=audio_for_video,
                    cover_path=req.cover_path,
                    out_path=out,
                    mode=req.mode,
                    vocal_map=req.vocal_map,
                    w=w,
                    h=h,
                    fps=req.fps,
                )
            )

            manifest_data = _load_existing_manifest(target_dir, req.audio_path)
            lyrics_text = ""
            leading_silence = 0.0
            if req.vocal_map and Path(req.vocal_map).exists():
                try:
                    vocal_data = json.loads(
                        Path(req.vocal_map).read_text(encoding="utf-8")
                    )
                    if isinstance(vocal_data, dict):
                        lyrics_text = str(
                            vocal_data.get("lyrics")
                            or vocal_data.get("transcript")
                            or ""
                        )
                        active = vocal_data.get("vocal_active_segments") or []
                        if active:
                            leading_silence = float(active[0].get("start", 0.0) or 0.0)
                except Exception:
                    pass

            track_title = str(
                manifest_data.get("title") or clean_stem.replace("_", " ").title()
            )
            genre = str(manifest_data.get("genre") or "Electronic")
            is_remix = manifest_data.get("workflow") == "remix"

            seo_ctx = SeoInputContext(
                track_name=track_title,
                output_dir=target_dir,
                master_wav_path=cleaned_wav
                or (
                    req.audio_path if req.audio_path.suffix.lower() == ".wav" else None
                ),
                master_mp3_path=(
                    req.audio_path if req.audio_path.suffix.lower() == ".mp3" else None
                ),
                video_path=video_path,
                genre=genre,
                mood="High Energy",
                use_case="Workout & Focus",
                language="English",
                bpm=manifest_data.get("bpm"),
                musical_key=str(manifest_data.get("key") or ""),
                duration_sec=float(manifest_data.get("duration_sec") or 0.0),
                is_remix=is_remix,
                is_ai_generated=True,
                lyrics_text=lyrics_text,
                extra_meta={
                    "video_mode": req.mode,
                    "vertical": req.vertical,
                    "source_audio": str(req.audio_path),
                },
            )
            retention_signals = RetentionSignals(
                leading_silence_sec=leading_silence,
                energy_matches_vibe=True,
            )
            seo_package = self.seo_service.evaluate_and_save(
                ctx=seo_ctx,
                retention=retention_signals,
                embed_audio_tags=False,
                write_sidecars=True,
            )
            logger.info(
                "YouTube SEO score: %d/100 (%d findings) -> %s",
                seo_package.score,
                len(seo_package.findings),
                target_dir,
            )

        manifest_path = target_dir / "track.json"
        if manifest_path.exists() and seo_package is not None:
            try:
                existing = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    existing["youtube_seo"] = asdict(seo_package)
                    existing["latest_video"] = str(video_path)
                    manifest_path.write_text(
                        json.dumps(existing, indent=2, ensure_ascii=False),
                        encoding="utf-8",
                    )
            except Exception:
                logger.warning(
                    "Could not update existing track.json with SEO metadata at '%s'",
                    manifest_path,
                )

        return TrackArtifacts(
            wav=cleaned_wav,
            video=video_path,
            track_dir=target_dir,
            elapsed_sec=time.time() - t0,
        )
