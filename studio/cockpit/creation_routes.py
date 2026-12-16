from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from studio.models.session import SessionCreateRequest
from studio.services.intake_service import build_three_minute_arrangement
from studio.services.studio_gate_service import StudioGateService
from studio.services.track_creation_service import TrackCreationService


class CreationScriptRequest(BaseModel):
    title: str = "Untitled Track"
    concept: str = Field(..., min_length=2)
    style: str = "bollywood_club_mashup"
    language: str = "en"
    bpm: float = 124.0
    voice_type: str = "female"
    target_duration_sec: int = Field(default=180, ge=15, le=600)


def register_creation_routes(
    *,
    app: FastAPI,
    gate_service: StudioGateService,
    llm_getter: Optional[Callable[[], Any]] = None,
) -> None:
    creation_svc = TrackCreationService()

    @app.post("/api/creation/ai-script")
    def generate_creation_ai_script(req: CreationScriptRequest):
        st = gate_service.registry.get_style(req.style)
        lg = gate_service.registry.get_language(req.language)
        sections = build_three_minute_arrangement(
            bpm=req.bpm,
            target_duration_sec=req.target_duration_sec,
            style_label=st.label if st else req.style.replace("_", " ").title(),
        )
        llm_fn = llm_getter() if callable(llm_getter) else gate_service.llm_fn
        lyrics_text, voice_desc = creation_svc.build_structured_script(
            title=req.title,
            concept=req.concept,
            style=req.style,
            style_label=st.label if st else req.style,
            language=req.language,
            language_label=lg.label if lg else req.language,
            bpm=req.bpm,
            voice_type=req.voice_type,
            sections=sections,
            llm_fn=llm_fn,
        )
        return {
            "title": req.title,
            "style": req.style,
            "language": req.language,
            "lyrics_text": lyrics_text,
            "voice_description": voice_desc,
        }

    @app.post("/api/creation/sessions")
    def create_original_track_session(req: SessionCreateRequest):
        try:
            manifest = gate_service.create_session(req.model_copy(update={"workflow_intent": "original"}))
            return manifest.model_dump(mode="json")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
