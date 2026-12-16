from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Any, Dict

import numpy as np

from studio.config.presets import CREATE_PRESETS
from studio.config.settings import DEFAULT_DEHISS_CUTOFF_HZ
from studio.models.requests import CreateTrackRequest
from studio.models.track import (
    RetentionSignals,
    SeoInputContext,
    TrackArtifacts,
    TrackMetadata,
)
from studio.services.acestep_client import AceStepClient
from studio.services.seo_service import SeoService
from studio.utils.prompt_builder import resolve_lyrics_and_prompt
from studio.utils.system import keep_mac_awake, validate_cover_for_video

logger = logging.getLogger("studio.controllers.create")


class CreateController:
    """Orchestrates zero-input track creation -> AI cleanup & mastering -> ID3 tagging -> video -> YouTube SEO."""

    def __init__(self, seo_service: SeoService | None = None) -> None:
        self.seo_service = seo_service or SeoService()

    def execute(self, req: CreateTrackRequest) -> TrackArtifacts:
        validate_cover_for_video(req.video.enabled, req.metadata.cover_path)
        t0 = time.time()

        client = AceStepClient(req.acestep_url)
        models = client.require_healthy()
        has_base = any("base" in m.lower() for m in models)
        from studio.orchestrator.style_utils import normalize_style

        resolved_style, _ = normalize_style(
            req.style,
            valid_styles=tuple(CREATE_PRESETS.keys()),
            mode="create",
            default="garrix_trance",
        )
        preset = CREATE_PRESETS[resolved_style]

        bpm = req.bpm or preset["bpm"]
        key_scale = req.key or preset["key"]
        steps = req.steps or (32 if has_base else 12)
        target_lufs = (
            req.target_lufs if req.target_lufs is not None else preset["target_lufs"]
        )
        de_hiss_cutoff = float(preset.get("de_hiss_cutoff", DEFAULT_DEHISS_CUTOFF_HZ))

        prompt, lyrics, has_custom_lyrics = resolve_lyrics_and_prompt(
            custom_prompt=req.prompt,
            inline_lyrics=req.lyrics,
            lyrics_file=req.lyrics_file,
            voice=req.voice,
            voice_type=req.voice_type,
            lang=req.lang,
            preset=preset,
        )

        payload: Dict[str, Any] = {
            "task_type": "text2music",
            "prompt": prompt,
            "lyrics": lyrics,
            "audio_duration": float(np.clip(req.duration, 15.0, 600.0)),
            "bpm": int(bpm),
            "key_scale": key_scale,
            "time_signature": "4",
            "thinking": req.thinking,
            "inference_steps": int(steps),
            "batch_size": 1,
            "audio_format": "wav",
        }
        if req.lang and req.lang.lower() != "auto":
            payload["vocal_language"] = req.lang.lower()
        elif has_custom_lyrics:
            payload["use_cot_language"] = True

        if req.seed is not None:
            payload["seed"] = int(req.seed)

        name = req.name or f"{req.style}_{bpm}bpm_{int(req.duration)}s"
        artifacts = TrackArtifacts.for_track(req.output_dir, name)
        assert artifacts.track_dir is not None and artifacts.raw_wav is not None

        from studio.services.mastering_service import master_and_tag_track
        from studio.services.visualizer_service import maybe_render_video

        meta = TrackMetadata(
            title=req.metadata.title or f"{req.style.replace('_', ' ').title()} Theme",
            artist=req.metadata.artist or "MFX",
            album=req.metadata.album or "MFX Singles",
            genre=req.metadata.genre or preset.get("genre", "EDM"),
            year=req.metadata.year,
            bpm=bpm,
            cover_path=req.metadata.cover_path,
            comment=req.metadata.comment,
        )

        seo_package = None

        with keep_mac_awake():
            logger.info(
                "Submitting '%s' (%d BPM, %s, %.0fs, steps=%d, thinking=%s) -> %s",
                req.style,
                bpm,
                key_scale,
                req.duration,
                steps,
                req.thinking,
                artifacts.track_dir,
            )
            task_id = client.submit_task(payload)
            client.wait_and_download(task_id, artifacts.raw_wav)

            files = master_and_tag_track(
                wav_path=artifacts.raw_wav,
                out_dir=artifacts.track_dir,
                name=f"{artifacts.track_dir.name}_master",
                target_lufs=target_lufs,
                bitrate=req.bitrate,
                metadata=meta,
                clean_ai_artifacts=req.clean_ai_artifacts,
                de_hiss_cutoff=de_hiss_cutoff,
                wav_out=artifacts.wav,
                mp3_out=artifacts.mp3,
            )
            artifacts.mp3 = files["mp3"]
            artifacts.wav = files["wav"]

            artifacts.video = maybe_render_video(
                options=req.video,
                audio_path=files["wav"],
                cover_path=req.metadata.cover_path,
                out_dir=artifacts.track_dir,
                out_path=artifacts.video_path(req.video.mode, req.video.vertical),
            )

            seo_ctx = SeoInputContext(
                track_name=meta.title or artifacts.track_dir.name,
                output_dir=artifacts.track_dir,
                master_wav_path=artifacts.wav,
                master_mp3_path=artifacts.mp3,
                video_path=artifacts.video,
                genre=meta.genre or "EDM",
                subgenre=req.style,
                mood=str(preset.get("mood", "High Energy")),
                use_case=str(preset.get("use_case", "Workout & Focus")),
                language=req.lang or "English",
                bpm=float(bpm),
                musical_key=key_scale or "",
                duration_sec=float(req.duration),
                is_remix=False,
                is_ai_generated=True,
                lyrics_text=lyrics if has_custom_lyrics else "",
                extra_meta={"style": req.style, "prompt": prompt},
            )
            retention_signals = RetentionSignals(
                leading_silence_sec=float(files.get("leading_silence_sec", 0.0)),
                energy_matches_vibe=True,
            )
            seo_package = self.seo_service.evaluate_and_save(
                ctx=seo_ctx,
                retention=retention_signals,
                embed_audio_tags=True,
                write_sidecars=True,
            )
            logger.info(
                "YouTube SEO score: %d/100 (%d findings) -> %s",
                seo_package.score,
                len(seo_package.findings),
                artifacts.track_dir,
            )

        artifacts.elapsed_sec = time.time() - t0
        artifacts.write_manifest(
            {
                "workflow": "create",
                "style": req.style,
                "bpm": bpm,
                "key": key_scale,
                "duration_sec": float(req.duration),
                "steps": int(steps),
                "target_lufs": float(target_lufs),
                "clean_ai_artifacts": req.clean_ai_artifacts,
                "de_hiss_cutoff_hz": de_hiss_cutoff,
                "cleanup_report": files.get("cleanup_report"),
                "prompt": prompt,
                "lyrics_file": str(req.lyrics_file) if req.lyrics_file else None,
                "cover": (
                    str(req.metadata.cover_path) if req.metadata.cover_path else None
                ),
                "title": meta.title,
                "artist": meta.artist,
                "album": meta.album,
                "genre": meta.genre,
                "youtube_seo": asdict(seo_package) if seo_package is not None else None,
            }
        )
        return artifacts
