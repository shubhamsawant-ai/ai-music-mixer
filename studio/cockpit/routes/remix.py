from __future__ import annotations

from fastapi import FastAPI, HTTPException

from studio.models.remix_models import RemixInspectRequest, RemixSessionCreateRequest
from studio.models.session import SessionCreateRequest
from studio.services.session_gate_service import StudioGateService


def register_remix_routes(*, app: FastAPI, gate_service: StudioGateService) -> None:
    @app.post("/api/remix/inspect-track")
    def inspect_remix_source(req: RemixInspectRequest):
        try:
            return getattr(gate_service, "remix_service").inspect_remix_source(req.source_path, style_id=req.style)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/remix/sessions")
    def create_style_remix_session(req: RemixSessionCreateRequest):
        session_req = SessionCreateRequest(
            concept=req.concept or f"Style remix in {req.style.replace('_', ' ')}",
            local_audio_paths=[req.source_path],
            reference_mode="extract_stems",
            workflow_intent="remix",
            creation_mode="attached_audio",
            title=req.title,
            style=req.style,
            language=req.language,
            master_bpm=req.master_bpm,
            master_key=req.master_key,
            target_duration_sec=None,
            music_prompt=req.music_prompt,
            extract_stems=req.extract_stems,
            allow_network=req.allow_network,
        )
        try:
            return gate_service.create_session(session_req).model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
