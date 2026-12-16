from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from studio.models.session import (
    DirectorCommandRequest,
    SessionApprovalRequest,
    SessionCreateRequest,
    SessionPatchRequest,
    SessionPreviewRequest,
    SessionRenderRequest,
)
from studio.services.music_registry import MusicRegistryService, get_default_registry
from studio.services.studio_gate_service import StudioGateService

logger = logging.getLogger("momentumfx.cockpit")



def _sync_rendered_session_to_cockpit(
    *,
    app: FastAPI,
    out_dir: Path,
    manifest: Any,
    read_overrides: Optional[Callable[[], Dict[str, Any]]] = None,
    write_overrides: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> None:
    """Bridges a rendered Studio v2 session into Release Desk (synced_by_thread + catalog backfill)."""
    tid = f"disk_{manifest.base_slug}"
    ver = int((manifest.artifacts or {}).get("version") or 1)
    spec = manifest.spec
    wf = spec.workflow_intent
    mode = "mashup" if wf == "mashup" else ("remix" if wf == "remix" else "create")
    spec_dict = {
        "mode": mode,
        "slug": manifest.base_slug,
        "title": spec.title,
        "style": spec.style,
        "bpm": int(round(float(spec.master_bpm))),
        "duration": int(round(float((manifest.artifacts or {}).get("duration_sec") or spec.target_duration_sec))),
        "key": spec.master_key,
        "target_lufs": float(spec.target_lufs),
        "lang": spec.language,
        "voice_type": "male" if spec.voice_type == "instrumental" else spec.voice_type,
        "voice_description": spec.voice_description,
        "video_mode": spec.video_mode,
        "cover_path": spec.cover_path,
        "prompt": spec.music_prompt,
        "lyrics_text": spec.lyrics_text,
    }

    if callable(read_overrides) and callable(write_overrides):
        store = read_overrides()
        if isinstance(store, dict):
            store.setdefault("synced_by_thread", {})
            synced = dict(store["synced_by_thread"].get(tid) or {})
            synced.update(
                {
                    "status": "audio_rendered",
                    "current_version": ver,
                    "spec": spec_dict,
                    "artifacts": dict(manifest.artifacts or {}),
                }
            )
            if manifest.seo_report:
                synced["seo_report"] = manifest.seo_report
                sbv = dict(synced.get("seo_by_version") or {})
                sbv[str(ver)] = manifest.seo_report
                synced["seo_by_version"] = sbv
            if manifest.metadata_record:
                mbv = dict(synced.get("metadata_by_version") or {})
                mbv[str(ver)] = manifest.metadata_record
                synced["metadata_by_version"] = mbv
            store["synced_by_thread"][tid] = synced
            write_overrides(store)

    try:
        cat = getattr(app.state, "catalog", None)
        if cat is not None and hasattr(cat, "backfill"):
            cat.backfill(out_dir)
    except Exception:
        logger.debug("Catalog backfill skipped after v2 session render", exc_info=True)


def register_session_v2_routes(
    *,
    app: FastAPI,
    orchestrator: Any,
    output_dir: Path,
    cover_dir: Path,
    vocal_root: Optional[Path] = None,
    registry: Optional[MusicRegistryService] = None,
    render_fn: Optional[Callable[..., Any]] = None,
    read_overrides: Optional[Callable[[], Dict[str, Any]]] = None,
    write_overrides: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> StudioGateService:
    out_dir = Path(output_dir)
    resolved_vocal = Path(vocal_root) if vocal_root is not None else (out_dir.resolve().parent / "vocal")
    llm_fn = orchestrator.deps.get_llm() if hasattr(getattr(orchestrator, "deps", None), "get_llm") else None

    gate_svc = StudioGateService(
        output_dir=out_dir,
        vocal_root=resolved_vocal,
        cover_dir=Path(cover_dir),
        registry=registry or get_default_registry(),
        trend_service=getattr(getattr(orchestrator, 'deps', None), 'trend_service', None),
        llm_fn=llm_fn,
        render_fn=render_fn,
    )
    app.state.studio_gate_service = gate_svc

    @app.get("/api/sessions")
    def list_sessions():
        items = gate_svc.store.list_sessions()
        return {
            "count": len(items),
            "sessions": [m.model_dump(mode="json") for m in items],
        }

    @app.post("/api/sessions/intake/preview")
    def preview_session_intake(req: SessionCreateRequest):
        return gate_svc.preview_intake(req)

    @app.post("/api/sessions")
    def create_session(req: SessionCreateRequest):
        try:
            manifest = gate_svc.create_session(req)
            return manifest.model_dump(mode="json")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str):
        manifest = gate_svc.store.get(session_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
        return manifest.model_dump(mode="json")

    @app.patch("/api/sessions/{session_id}")
    def patch_session(session_id: str, req: SessionPatchRequest):
        try:
            manifest = gate_svc.patch_session(session_id, req)
            return manifest.model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/director")
    def director_command(session_id: str, req: DirectorCommandRequest):
        try:
            manifest = gate_svc.apply_director_command(session_id, req)
            return manifest.model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/recheck")
    def recheck_session(session_id: str):
        try:
            manifest = gate_svc.recheck_session(session_id)
            return manifest.model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/approve")
    def approve_session(session_id: str, req: SessionApprovalRequest):
        try:
            manifest = gate_svc.approve_session(session_id, req)
            return manifest.model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/render")
    def render_session(session_id: str, req: SessionRenderRequest):
        try:
            manifest = gate_svc.render_session(session_id, req)
            _sync_rendered_session_to_cockpit(
                app=app,
                out_dir=out_dir,
                manifest=manifest,
                read_overrides=read_overrides,
                write_overrides=write_overrides,
            )
            return manifest.model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Studio v2 render failed for %s", session_id)
            raise HTTPException(status_code=500, detail=f"Session render failed: {exc}") from exc

    @app.get("/api/sessions/{session_id}/dirty-status")
    def session_dirty_status(session_id: str):
        try:
            return gate_svc.get_dirty_status(session_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/preview")
    def preview_session_window(session_id: str, req: SessionPreviewRequest):
        try:
            return gate_svc.render_preview(session_id, req)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/sessions/{session_id}/audio")
    def stream_session_audio(
        session_id: str,
        rev: Optional[int] = None,
        preview: Optional[str] = None,
        format: str = "wav",
    ):
        try:
            fp = gate_svc.resolve_audio_file(
                session_id,
                rev=rev,
                preview=preview,
                prefer_mp3=(format.lower() == "mp3"),
            )
            media = "audio/mpeg" if fp.suffix.lower() == ".mp3" else "audio/wav"
            return FileResponse(str(fp), media_type=media, filename=fp.name)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return gate_svc
