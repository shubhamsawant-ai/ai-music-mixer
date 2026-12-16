from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, HTTPException

from studio.cockpit.mashup_and_registry_routes import register_registry_and_mashup_routes
from studio.services.multi_track_mashup_service import (
    MashupPlanRequest,
    MultiTrackMashupService,
    compose_ai_mashup_lyrics,
    extract_song_lyric_lines,
)
from studio.services.music_registry import MusicRegistryService, get_default_registry


def register_mashup_routes(
    *,
    app: FastAPI,
    orchestrator: Any,
    output_dir: Path,
    cover_dir: Path,
    read_overrides: Callable[[], Dict[str, Any]],
    write_overrides: Callable[[Dict[str, Any]], None],
    vocal_root: Optional[Path] = None,
    registry: Optional[MusicRegistryService] = None,
) -> None:
    register_registry_and_mashup_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=output_dir,
        cover_dir=cover_dir,
        read_overrides=read_overrides,
        write_overrides=write_overrides,
        vocal_root=vocal_root,
        registry=registry,
    )
    reg = registry or get_default_registry()
    resolved_vocal = (
        Path(vocal_root)
        if vocal_root is not None
        else (Path(output_dir).resolve().parent / "vocal")
    )
    svc = MultiTrackMashupService(
        vocal_root=resolved_vocal,
        output_dir=Path(output_dir),
        cover_dir=Path(cover_dir),
        registry=reg,
    )

    @app.post("/api/mashup/compose-lyrics")
    def compose_mashup_lyrics_endpoint(req: MashupPlanRequest):
        st = reg.get_style(req.style)
        lg = reg.get_language(req.language)
        llm_fn = (
            orchestrator.deps.get_llm()
            if hasattr(getattr(orchestrator, "deps", None), "get_llm")
            else None
        )
        return {
            "composed_lyrics": compose_ai_mashup_lyrics(
                title=req.title,
                sources=req.sources,
                style_label=st.label if st else req.style,
                language_label=lg.label if lg else req.language,
                custom_lyrics=req.custom_lyrics,
                llm_fn=llm_fn,
            )
        }

    @app.get("/api/mashup/track-lines")
    def get_mashup_track_lines(source_path: str):
        try:
            lines = extract_song_lyric_lines(
                svc._safe_resolve_vocal(source_path), vocal_root=resolved_vocal
            )
            return {"source_path": source_path, "lines": lines}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
