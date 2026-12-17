from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from studio.helpers.sessions_helpers import sync_rendered_session_to_cockpit
from studio.models.session import (
    DirectorCommandRequest,
    SessionApprovalRequest,
    SessionCreateRequest,
    SessionPatchRequest,
    SessionPreviewRequest,
    SessionRenderRequest,
)
from studio.services.language_style_registry import MusicRegistryService, get_default_registry
from studio.services.session_gate_service import StudioGateService

logger = logging.getLogger("momentumfx.cockpit")


def register_session_routes(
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
        trend_service=getattr(getattr(orchestrator, "deps", None), "trend_service", None),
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
            sync_rendered_session_to_cockpit(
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
