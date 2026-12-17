"""Studio options, LLM selection and AI assist endpoints."""

from __future__ import annotations

import logging
from typing import List

from fastapi import HTTPException

from studio.cockpit.routes.mashup_registry import (
    enrich_studio_options,
)
from studio.config import settings as studio_settings
from studio.config.settings import VALID_VIDEO_MODES
from studio.constants.assistant_constants import DEFAULT_STYLE_PRESETS, MUSICAL_KEYS
from studio.models.ai_assistant_models import LLMNotConfiguredError
from studio.models.schemas_models import (
    AssistJudgeFixRequest,
    AssistLyricsRequest,
    AssistSpecRequest,
    SelectLLMRequest,
)
from studio.orchestrator.ai_assistant import (
    suggest_judge_fixes_and_build_plan,
    suggest_lyrics,
    suggest_spec_from_mood,
)
from studio.orchestrator.category_blueprints import (
    build_script_template_from_steps,
    get_category_blueprint,
    list_categories,
)
from studio.orchestrator.style_normalizer import get_valid_styles

logger = logging.getLogger("MFX.cockpit")


def discover_style_presets() -> List[str]:
    """Reads style preset names dynamically from studio.config.settings with safe fallbacks."""
    found: List[str] = []
    for attr in (
        "STYLE_PRESETS",
        "CREATE_PRESETS",
        "REMIX_PRESETS",
        "PRESETS",
        "VALID_STYLES",
    ):
        val = getattr(studio_settings, attr, None)
        if isinstance(val, dict):
            found.extend(str(k) for k in val.keys())
        elif isinstance(val, (list, tuple, set)):
            found.extend(str(k) for k in val)
    merged: List[str] = []
    for item in [*found, *DEFAULT_STYLE_PRESETS]:
        if item and item not in merged:
            merged.append(item)
    return merged


def register_assistant_routes(*, app, llm_router, orchestrator):
    """Studio options, LLM selection and AI assist endpoints."""

    def _build_studio_options():
        return {
            "styles": list(get_valid_styles(mode="create")),
            "create_styles": list(get_valid_styles(mode="create")),
            "remix_styles": list(get_valid_styles(mode="remix")),
            "keys": MUSICAL_KEYS,
            "video_modes": list(VALID_VIDEO_MODES),
            "languages": ["en", "hi"],
            "voice_types": ["male", "female", "duet"],
            "categories": list_categories(),
        }

    @app.get("/api/options")
    def studio_options():
        return enrich_studio_options(_build_studio_options())

    @app.get("/api/llm/models")
    def get_llm_models():
        return llm_router.list_options()

    @app.post("/api/llm/select")
    def select_llm_model(req: SelectLLMRequest):
        try:
            result = llm_router.select(
                provider=req.provider,
                model=req.model,
                ollama_url=req.ollama_url,
                persist=True,
            )
            return {**result, "options": llm_router.list_options()}
        except (ValueError, RuntimeError, ImportError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/assist/spec")
    def assist_spec(req: AssistSpecRequest):
        try:
            return suggest_spec_from_mood(
                mood=req.mood,
                mode=req.mode,
                reference_query=req.reference_query,
                current_overrides=req.current_overrides,
                category=req.category,
                trend_service=orchestrator.deps.trend_service,
                llm_fn=orchestrator.deps.get_llm(),
            )
        except LLMNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("POST /api/assist/spec failed")
            raise HTTPException(status_code=502, detail=f"LLM spec generation failed: {exc}") from exc

    @app.post("/api/assist/lyrics")
    def assist_lyrics(req: AssistLyricsRequest):
        try:
            return suggest_lyrics(
                mood=req.mood,
                bpm=req.bpm,
                style=req.style,
                lang=req.lang,
                voice_type=req.voice_type,
                instruction=req.instruction,
                current_lyrics=req.current_lyrics,
                llm_fn=orchestrator.deps.get_llm(),
            )
        except LLMNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("POST /api/assist/lyrics failed")
            raise HTTPException(status_code=502, detail=f"LLM lyrics generation failed: {exc}") from exc

    @app.get("/api/categories/{category_id}/plan")
    def get_category_plan(category_id: str):
        bp = get_category_blueprint(category=category_id)
        return {
            **bp,
            "script_template": build_script_template_from_steps(bp),
        }

    @app.post("/api/assist/judge-fix")
    def assist_judge_fix(req: AssistJudgeFixRequest):
        try:
            return suggest_judge_fixes_and_build_plan(
                spec_dict=req.spec,
                user_intent=req.user_intent,
                category=req.category,
                pre_verdict=req.pre_verdict,
                post_verdict=req.post_verdict,
                audio_metrics=req.audio_metrics,
                llm_fn=orchestrator.deps.get_llm(),
            )
        except Exception as exc:
            logger.exception("POST /api/assist/judge-fix failed")
            raise HTTPException(status_code=502, detail=f"Judge fix generation failed: {exc}") from exc
