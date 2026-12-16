from __future__ import annotations

from typing import Any, Callable, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from studio.models.session import SessionCreateRequest
from studio.services.intake_service import build_three_minute_arrangement
from studio.services.studio_gate_service import StudioGateService
from studio.services.track_creation_service import TrackCreationService, verify_lyrics_with_models


class CreationScriptRequest(BaseModel):
    title: str = "Untitled Track"
    concept: str = Field(..., min_length=2)
    style: str = "bollywood_club_mashup"
    language: str = "en"
    bpm: float = 124.0
    voice_type: str = "female"
    target_duration_sec: int = Field(default=180, ge=15, le=600)
    verify_with_models: List[str] = Field(default_factory=list)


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
        style_label = st.label if st else req.style.replace("_", " ").title()
        lang_label = lg.label if lg else req.language
        sections = build_three_minute_arrangement(
            bpm=req.bpm,
            target_duration_sec=req.target_duration_sec,
            style_label=style_label,
        )
        llm_fn = llm_getter() if callable(llm_getter) else gate_service.llm_fn
        lyrics_text, voice_desc = creation_svc.build_structured_script(
            title=req.title,
            concept=req.concept,
            style=req.style,
            style_label=style_label,
            language=req.language,
            language_label=lang_label,
            bpm=req.bpm,
            voice_type=req.voice_type,
            sections=sections,
            llm_fn=llm_fn,
        )
        verifiers = []
        if callable(llm_fn):
            verifiers.append(("primary_llm", llm_fn))
        router = getattr(app.state, "llm_router", None)
        if router is not None and req.verify_with_models:
            for m_name in req.verify_with_models:
                try:
                    from studio.orchestrator.llm_client import build_gemini_callable, build_ollama_callable
                    info = router.get_info()
                    prov = info.get("provider", "ollama")
                    if prov == "gemini":
                        verifiers.append((m_name, build_gemini_callable(model=m_name, ollama_fallback_url=info.get("ollama_url"))))
                    else:
                        verifiers.append((m_name, build_ollama_callable(model=m_name, base_url=info.get("ollama_url") or "http://127.0.0.1:11434")))
                except Exception:
                    continue

        multi_check = (
            verify_lyrics_with_models(
                lyrics_text=lyrics_text,
                title=req.title,
                concept=req.concept,
                language=req.language,
                language_label=lang_label,
                style=req.style,
                style_label=style_label,
                bpm=req.bpm,
                models_or_callables=verifiers,
            )
            if verifiers
            else None
        )
        if multi_check and multi_check.get("lyrics_text"):
            lyrics_text = str(multi_check["lyrics_text"])

        return {
            "title": req.title,
            "style": req.style,
            "language": req.language,
            "lyrics_text": lyrics_text,
            "voice_description": voice_desc,
            "multi_model_verification": multi_check,
        }

    @app.post("/api/creation/sessions")
    def create_original_track_session(req: SessionCreateRequest):
        try:
            manifest = gate_service.create_session(req.model_copy(update={"workflow_intent": "original"}))
            return manifest.model_dump(mode="json")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
