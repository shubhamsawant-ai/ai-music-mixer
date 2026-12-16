from __future__ import annotations

import inspect
import json
import logging
import time
from dataclasses import asdict
from pathlib import Path

from studio.config.presets import REMIX_PRESETS
from studio.config.settings import DEFAULT_DEHISS_CUTOFF_HZ, DEFAULT_VOCAL_ROOT
from studio.models.requests import RemixTrackRequest
from studio.models.track import RetentionSignals, SeoInputContext, TrackArtifacts
from studio.services.acestep_client import AceStepClient
from studio.services.seo_service import SeoService
from studio.utils.system import keep_mac_awake, validate_cover_for_video

logger = logging.getLogger("studio.controllers.remix")


class RemixController:
    """Orchestrates Step 1 (Vocal) -> Step 2 (New Band) -> Step 3 (Producer Mix) -> Optional Video -> YouTube SEO."""

    def __init__(self, seo_service: SeoService | None = None) -> None:
        self.seo_service = seo_service or SeoService()

    def execute(self, req: RemixTrackRequest) -> TrackArtifacts:
        validate_cover_for_video(req.video.enabled, req.metadata.cover_path)

        from studio.pipeline.step1_vocal_studio import run_step1
        from studio.pipeline.step2_instruments import run_step2
        from studio.pipeline.step3_producer_mix import run_step3
        from studio.services.visualizer_service import maybe_render_video

        t0 = time.time()
        client = AceStepClient(req.acestep_url)
        models = client.require_healthy()
        has_base = any("base" in m.lower() for m in models)
        preset = REMIX_PRESETS[req.style]

        step2_prompt = req.prompt or preset["step2_prompt"]
        step3_prompt = req.mix_prompt or preset["step3_prompt"]
        instruments = req.instruments or preset["instruments"]
        cover_strength = (
            req.cover_strength
            if req.cover_strength is not None
            else preset["cover_strength"]
        )
        tag = req.tag or f"{req.style}_{'base' if has_base else 'turbo'}"
        steps = req.steps or (24 if has_base else 8)
        resolved_genre = req.metadata.genre or preset.get("genre", "Remix")
        seo_package = None

        with keep_mac_awake():
            vocal_map_path = run_step1(
                input_path=req.input_path,
                vocal_root=DEFAULT_VOCAL_ROOT,
                start_sec=req.start,
                duration_sec=req.duration,
                language=req.lang,
                whisper_size=req.whisper_size,
                skip_lyrics=req.skip_lyrics,
                force=req.force_step1,
            )
            step1_dir = vocal_map_path.parent
            vocal_map = json.loads(vocal_map_path.read_text(encoding="utf-8"))
            if vocal_map.get("qa_gate_1", {}).get("gate_status") == "FAIL":
                raise RuntimeError(
                    "Step 1 Vocal Gate FAILED. Check vocals_dry.wav before mixing."
                )

            active = vocal_map.get("vocal_active_segments") or []
            first_vocal = float(active[0]["start"]) if active else 0.0
            engine = req.engine
            if engine == "auto" and first_vocal > 6.0:
                logger.info(
                    "Detected %.1fs intro before vocal -> using single-pass 'cover' mode.",
                    first_vocal,
                )
                engine = "cover"

            step2_dir = step1_dir / (
                "step2_instruments" if tag == "default" else f"step2_{tag}"
            )
            if (
                req.force_step2
                or not (step2_dir / "step2_instruments_report.json").exists()
            ):
                sig = inspect.signature(run_step2).parameters
                s2_kwargs = {
                    "step1_dir": step1_dir,
                    "tag": tag,
                    "user_prompt": step2_prompt,
                    "reference_path": req.reference,
                    "engine": engine,
                    "instruments": instruments,
                    "clean_ai_artifacts": req.clean_ai_artifacts,
                    "de_hiss_cutoff_hz": float(
                        preset.get("de_hiss_cutoff", DEFAULT_DEHISS_CUTOFF_HZ)
                    ),
                    "cover_strength": cover_strength,
                    "acestep_url": req.acestep_url,
                    "steps": steps,
                    "ollama_model": req.ollama_model,
                    "use_llm": req.use_llm,
                }
                run_step2(**{k: v for k, v in s2_kwargs.items() if k in sig})
            else:
                logger.info("Reusing cached Step 2 stems -> '%s'", step2_dir)

            base_name = req.name or f"{step1_dir.name}_{tag}"
            track_artifacts = TrackArtifacts.for_track(req.output_dir, base_name)
            assert track_artifacts.track_dir is not None
            out_name = f"{track_artifacts.track_dir.name}_master"

            exported = run_step3(
                step1_dir=step1_dir,
                step2_dir=step2_dir,
                user_prompt=step3_prompt,
                drums_override=req.drums_from,
                bass_override=req.bass_from,
                chords_override=req.chords_from,
                enable_sync=req.enable_sync,
                output_dir=track_artifacts.track_dir,
                output_name=out_name,
                ollama_model=req.ollama_model,
                use_llm=req.use_llm,
                export_wav=req.export_wav,
                mp3_bitrate=req.bitrate,
                cover=req.metadata.cover_path,
                title=req.metadata.title,
                artist=req.metadata.artist,
                album=req.metadata.album,
                genre=resolved_genre,
                comment=req.metadata.comment,
                clean_ai_artifacts=req.clean_ai_artifacts,
                de_hiss_cutoff=float(
                    preset.get("de_hiss_cutoff", DEFAULT_DEHISS_CUTOFF_HZ)
                ),
            )

            track_artifacts.mp3 = Path(exported["mp3"]) if exported.get("mp3") else None
            track_artifacts.wav = Path(exported["wav"]) if exported.get("wav") else None
            audio_src = track_artifacts.wav or track_artifacts.mp3
            assert audio_src is not None

            track_artifacts.video = maybe_render_video(
                options=req.video,
                audio_path=audio_src,
                cover_path=req.metadata.cover_path,
                out_dir=track_artifacts.track_dir,
                vocal_map_override=None if req.no_lyrics_overlay else vocal_map_path,
                out_path=track_artifacts.video_path(req.video.mode, req.video.vertical),
            )

            lyrics_text = str(
                vocal_map.get("lyrics") or vocal_map.get("transcript") or ""
            )
            duration_val = float(
                vocal_map.get("duration_sec")
                or vocal_map.get("duration")
                or req.duration
                or 0.0
            )
            seo_ctx = SeoInputContext(
                track_name=req.metadata.title or base_name,
                output_dir=track_artifacts.track_dir,
                master_wav_path=track_artifacts.wav,
                master_mp3_path=track_artifacts.mp3,
                video_path=track_artifacts.video,
                genre=resolved_genre,
                subgenre=req.style,
                mood=str(preset.get("mood", "High Energy")),
                use_case=str(preset.get("use_case", "Workout & Drive")),
                language=req.lang or str(vocal_map.get("language") or "English"),
                duration_sec=duration_val,
                is_remix=True,
                is_ai_generated=True,
                lyrics_text=lyrics_text,
                extra_meta={
                    "style": req.style,
                    "input_path": str(req.input_path),
                    "step1_dir": str(step1_dir),
                    "step2_dir": str(step2_dir),
                    "engine": engine,
                },
            )
            retention_signals = RetentionSignals(
                leading_silence_sec=first_vocal,
                intro_to_drop_sec=first_vocal if first_vocal > 0 else None,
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
                track_artifacts.track_dir,
            )

        track_artifacts.elapsed_sec = time.time() - t0
        track_artifacts.write_manifest(
            {
                "workflow": "remix",
                "style": req.style,
                "input_path": str(req.input_path),
                "step1_dir": str(step1_dir),
                "step2_dir": str(step2_dir),
                "cover_strength": float(cover_strength),
                "instruments": instruments,
                "cover": (
                    str(req.metadata.cover_path) if req.metadata.cover_path else None
                ),
                "title": req.metadata.title,
                "artist": req.metadata.artist,
                "album": req.metadata.album,
                "genre": resolved_genre,
                "clean_ai_artifacts": req.clean_ai_artifacts,
                "de_hiss_cutoff_hz": float(
                    preset.get("de_hiss_cutoff", DEFAULT_DEHISS_CUTOFF_HZ)
                ),
                "cleanup_report": exported.get("cleanup_report"),
                "youtube_seo": asdict(seo_package) if seo_package is not None else None,
            }
        )
        return track_artifacts
