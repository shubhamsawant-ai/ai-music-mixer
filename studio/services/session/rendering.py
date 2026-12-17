"""Render sessions and previews and locate their audio."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Optional

from studio.models.multi_track_mashup_models import VocalSourceSlot
from studio.models.session import (
    SessionManifest,
    SessionPreviewRequest,
    SessionRenderRequest,
    SessionRevision,
)
from studio.services.multi_track_mashup_service import (
    MashupRenderRequest,
)

logger = logging.getLogger("momentumfx.gate")


class SessionRenderingMixin:
    """Render sessions and previews and locate their audio."""

    def render_session(self, session_id: str, req: SessionRenderRequest) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        if not manifest.approved_for_render:
            raise PermissionError(
                "Session is not approved yet. Complete Analyze -> Judge -> AI Update -> Human Approval before starting creation/mixing."
            )

        manifest.gate_stage = "rendering"
        self.store.save(manifest)

        try:
            if callable(self.render_fn):
                result = self.render_fn(manifest, req)
            else:
                result = self._default_render(manifest, req)
        except Exception:
            # Never leave session stuck in rendering; restore approved state cleanly
            manifest.gate_stage = "approved"
            self.store.save(manifest)
            raise

        manifest.artifacts = dict(result.get("artifacts") or manifest.artifacts)
        if result.get("seo_report"):
            manifest.seo_report = result["seo_report"]
        if result.get("metadata_record"):
            manifest.metadata_record = result["metadata_record"]
        manifest.gate_stage = "rendered"
        manifest.revisions.append(
            SessionRevision(
                rev=len(manifest.revisions) + 1,
                trigger="partial_section_render" if req.section_id else "studio_render",
                gate_stage="rendered",
                judge_score=manifest.judge.score if manifest.judge else None,
                approved=True,
                override_approved=manifest.override_used,
                artifacts=manifest.artifacts,
            )
        )
        return self.store.save(manifest)

    def get_dirty_status(self, session_id: str) -> Dict[str, Any]:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")
        return self.flow_engine.get_dirty_status(manifest)

    def render_preview(self, session_id: str, req: SessionPreviewRequest) -> Dict[str, Any]:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")
        return self.flow_engine.render_preview_clip(manifest, req)

    def resolve_audio_file(
        self,
        session_id: str,
        *,
        rev: Optional[int] = None,
        preview: Optional[str] = None,
        prefer_mp3: bool = False,
    ) -> Path:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        if preview:
            safe_name = Path(preview).name
            cdir = self.flow_engine.cache_dir(manifest.base_slug).resolve()
            cand = (cdir / safe_name).resolve()
            if cdir in cand.parents and cand.is_file():
                return cand
            raise FileNotFoundError(f"Preview clip '{safe_name}' not found.")

        artifacts = manifest.artifacts
        if rev is not None:
            match = next((r for r in manifest.revisions if r.rev == int(rev) and r.artifacts), None)
            if match is None:
                # Also match by artifact version number
                match = next(
                    (r for r in manifest.revisions if int(r.artifacts.get("version") or -1) == int(rev)),
                    None,
                )
            if match is None:
                raise FileNotFoundError(f"Revision/version {rev} has no audio artifact.")
            artifacts = match.artifacts

        keys = ("mp3", "master_wav", "raw_wav") if prefer_mp3 else ("master_wav", "mp3", "raw_wav")
        for k in keys:
            fp_str = str(artifacts.get(k) or "").strip()
            if fp_str and Path(fp_str).is_file():
                return Path(fp_str).resolve()
        raise FileNotFoundError(f"No rendered audio file found for session '{session_id}'.")

    def _generate_base_wav(self, manifest: SessionManifest, req: SessionRenderRequest) -> Path:
        if callable(self.base_generator_fn):
            return Path(self.base_generator_fn(manifest, req))

        vocal_layers = [l for l in manifest.layers if l.kind == "vocal_stem" and l.source_path]
        if manifest.spec.workflow_intent == "mashup" or len(vocal_layers) >= 2:
            slots = [
                VocalSourceSlot(
                    source_path=str(l.source_path),
                    label=l.label,
                    role="lead_vocal" if i == 0 else "hook_vocal",
                    use_stem="vocals",
                    start_sec=l.start_sec,
                    end_sec=l.end_sec,
                    target_offset_sec=l.target_offset_sec,
                    gain_db=l.gain_db,
                    detected_bpm=l.detected_bpm,
                    detected_key=l.detected_key,
                    lyrics_snippet=l.lyrics_snippet,
                )
                for i, l in enumerate(vocal_layers)
            ]
            mreq = MashupRenderRequest(
                title=manifest.spec.title,
                slug=manifest.base_slug,
                style=manifest.spec.style,
                language=manifest.spec.language,
                master_bpm=manifest.spec.master_bpm,
                master_key=manifest.spec.master_key,
                backing_mode="source_instrumental",
                custom_lyrics=manifest.spec.lyrics_text,
                sources=slots,
                extract_stems_if_missing=req.extract_stems_if_missing,
                auto_generate_seo=False,
                auto_embed_metadata=False,
                export_mp3=False,
                cover_path=manifest.spec.cover_path,
            )
            res = self.mashup_service.render_mashup(mreq, llm_fn=self.llm_fn)
            return Path(res["artifacts"]["raw_wav"])

        from studio.models.agent_state import TrackSpec
        from studio.orchestrator.pipeline_adapter import StudioAdapter

        adapter = StudioAdapter(output_dir=self.output_dir)
        spec_obj = TrackSpec(
            mode="remix" if manifest.spec.workflow_intent == "remix" else "create",
            slug=manifest.base_slug,
            title=manifest.spec.title,
            style=manifest.spec.style,
            bpm=int(round(manifest.spec.master_bpm)),
            duration=int(manifest.spec.target_duration_sec),
            key=manifest.spec.master_key,
            target_lufs=float(manifest.spec.target_lufs),
            lang=manifest.spec.language,
            voice_type="male" if manifest.spec.voice_type == "instrumental" else manifest.spec.voice_type,
            voice_description=manifest.spec.voice_description,
            prompt=manifest.spec.music_prompt,
            lyrics_text=manifest.spec.lyrics_text,
            video_mode=manifest.spec.video_mode,
            cover_path=manifest.spec.cover_path,
            input_audio_path=vocal_layers[0].source_path if vocal_layers else None,
        )
        lyrics_dir = getattr(self, "lyrics_dir", None) or (self.output_dir.parent / "lyrics")
        lyrics_dir_path = Path(lyrics_dir)
        lyrics_dir_path.mkdir(parents=True, exist_ok=True)
        lyrics_path = lyrics_dir_path / f"{manifest.base_slug}.txt"
        if (spec_obj.lyrics_text or "").strip():
            lyrics_path.write_text(spec_obj.lyrics_text, encoding="utf-8")

        for meth_name in ("render_audio", "run_audio", "execute_audio"):
            fn = getattr(adapter, meth_name, None)
            if callable(fn):
                art = fn(spec_obj, lyrics_path) if meth_name == "render_audio" else fn(spec_obj)
                if hasattr(art, "model_dump"):
                    art = art.model_dump(mode="json")
                if isinstance(art, dict):
                    for key in ("raw_wav", "master_wav"):
                        if art.get(key) and Path(str(art[key])).is_file():
                            return Path(str(art[key]))
        raise RuntimeError("StudioAdapter did not return a valid base WAV file.")

    def _default_render(self, manifest: SessionManifest, req: SessionRenderRequest) -> Dict[str, Any]:
        defaults_path = self.output_dir.resolve().parent / "data" / "metadata_defaults.json"
        return self.flow_engine.render_incremental_session(
            manifest,
            req,
            base_generator_fn=self._generate_base_wav,
            trend_service=self.trend_service,
            llm_fn=self.llm_fn,
            metadata_defaults_path=defaults_path,
        )
