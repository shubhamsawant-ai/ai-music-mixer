"""FastAPI application factory for the studio cockpit."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from studio.cockpit.cover_overrides import build_cover_override_store
from studio.cockpit.disk_runs import build_disk_run_loader
from studio.cockpit.routes.assistant import register_assistant_routes
from studio.cockpit.routes.deletion import register_deletion_routes
from studio.cockpit.routes.daw_mixer import register_daw_mixer_routes
from studio.cockpit.routes.library import register_library_routes
from studio.cockpit.routes.mashup_registry import (
    register_mashup_registry_routes,
)
from studio.cockpit.routes.media import register_media_routes
from studio.cockpit.routes.metadata import register_metadata_routes
from studio.cockpit.routes.release import (
    register_release_routes,
)
from studio.cockpit.routes.runs import register_run_routes
from studio.cockpit.routes.sessions import register_session_routes
from studio.cockpit.routes.system import register_system_routes
from studio.cockpit.run_manager import RunManager
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.pipeline_adapter import StudioAdapter
from studio.orchestrator.style_normalizer import get_valid_styles
from studio.orchestrator.workflow_graph import MusicOrchestrator
from studio.orchestrator.workflow_nodes import OrchestratorDeps
from studio.services.track_catalog_service import CatalogService
from studio.services.trend_research_service import TrendResearchService
from studio.utils.track_versions import (
    normalize_cover_filename,
)

logger = logging.getLogger("MFX.cockpit")

VideoRenderFn = Callable[[str, str, bool, int, Optional[str]], Dict[str, Any]]


def create_app(
    orchestrator: Optional[MusicOrchestrator] = None,
    video_render_fn: Optional[VideoRenderFn] = None,
    output_dir: Path = Path("output"),
    cover_dir: Path = Path("cover_image"),
    static_dir: Path = Path(__file__).resolve().parent / "static",
    acestep_url: str = "http://127.0.0.1:8001",
) -> FastAPI:
    """FastAPI application factory for the MFX Release & Judge Cockpit."""
    adapter = StudioAdapter(output_dir=output_dir)

    if orchestrator is None:
        llm_router = RuntimeLLMRouter(auto_detect=True)
        deps = OrchestratorDeps(
            trend_service=TrendResearchService(llm_fn=llm_router),
            llm_router=llm_router,
            render_audio_fn=adapter.render_audio,
            finalize_fn=adapter.finalize_release,
            valid_styles=get_valid_styles(),
            output_dir=output_dir,
        )
        orchestrator = MusicOrchestrator(deps=deps)
    else:
        if orchestrator.deps.llm_router is not None:
            llm_router = orchestrator.deps.llm_router
        else:
            llm_router = RuntimeLLMRouter(
                settings_path=orchestrator.db_path.parent / "llm_settings.json",
                static_llm_fn=orchestrator.deps.llm_fn,
                auto_detect=False,
            )
            orchestrator.deps.llm_router = llm_router
            if orchestrator.deps.trend_service.llm_fn is None:
                orchestrator.deps.trend_service.llm_fn = llm_router

    render_video_callable: VideoRenderFn = video_render_fn or adapter.render_video
    catalog = CatalogService(db_path=orchestrator.db_path.parent / "studio_catalog.sqlite")
    catalog.backfill_from_output_dir(Path(output_dir).resolve())

    def on_run_complete(state: Dict[str, Any]) -> None:
        catalog.upsert_track_from_state(state)

    manager = RunManager(orchestrator, on_run_complete=on_run_complete)
    resolved_output = Path(output_dir).resolve()
    resolved_covers = Path(cover_dir).resolve()
    _raw_static = Path(static_dir) if static_dir is not None else (Path(__file__).resolve().parent / "static")
    if _raw_static.is_absolute():
        resolved_static = _raw_static.resolve()
    elif (_raw_static / "index.html").is_file():
        resolved_static = _raw_static.resolve()
    elif (Path(__file__).resolve().parents[2] / _raw_static / "index.html").is_file():
        resolved_static = (Path(__file__).resolve().parents[2] / _raw_static).resolve()
    elif (Path(__file__).resolve().parent / "static" / "index.html").is_file():
        resolved_static = (Path(__file__).resolve().parent / "static").resolve()
    else:
        resolved_static = _raw_static.resolve()

    app = FastAPI(title="MFX Studio Cockpit", version="0.6.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.orchestrator = orchestrator
    app.state.run_manager = manager
    app.state.catalog = catalog
    app.state.llm_router = llm_router

    if resolved_static.exists():
        app.mount("/static", StaticFiles(directory=str(resolved_static)), name="static")

    load_disk_run = build_disk_run_loader(resolved_output=resolved_output)
    read_cover_overrides, write_cover_overrides, save_cover_override, apply_cover_overrides = (
        build_cover_override_store(output_dir=output_dir)
    )
    register_system_routes(
        acestep_url=acestep_url,
        app=app,
        llm_router=llm_router,
        orchestrator=orchestrator,
        resolved_static=resolved_static,
        static_dir=static_dir,
    )
    register_media_routes(
        app=app,
        cover_dir=cover_dir,
        orchestrator=orchestrator,
        output_dir=output_dir,
        resolved_covers=resolved_covers,
        save_cover_override=save_cover_override,
        llm_router=llm_router,
    )
    register_library_routes(
        app=app,
        catalog=catalog,
        output_dir=output_dir,
        read_cover_overrides=read_cover_overrides,
        render_video_callable=render_video_callable,
        resolved_output=resolved_output,
        save_cover_override=save_cover_override,
        write_cover_overrides=write_cover_overrides,
    )
    register_assistant_routes(app=app, llm_router=llm_router, orchestrator=orchestrator)
    get_run = register_run_routes(
        app=app,
        apply_cover_overrides=apply_cover_overrides,
        load_disk_run=load_disk_run,
        manager=manager,
        orchestrator=orchestrator,
        output_dir=output_dir,
        read_cover_overrides=read_cover_overrides,
        resolved_output=resolved_output,
        save_cover_override=save_cover_override,
        write_cover_overrides=write_cover_overrides,
    )

    register_release_routes(
        app=app,
        orchestrator=orchestrator,
        video_render_fn=render_video_callable,
        output_dir=Path(output_dir),
        load_disk_run=load_disk_run,
        read_overrides=read_cover_overrides,
        write_overrides=write_cover_overrides,
        normalize_cover_filename=normalize_cover_filename,
        get_run_fn=get_run,
    )

    register_metadata_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=Path(output_dir),
        cover_dir=Path(cover_dir),
        load_disk_run=load_disk_run,
        read_overrides=read_cover_overrides,
        write_overrides=write_cover_overrides,
    )

    register_mashup_registry_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=Path(output_dir),
        cover_dir=Path(cover_dir),
        read_overrides=read_cover_overrides,
        write_overrides=write_cover_overrides,
    )

    register_deletion_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=Path(output_dir),
        load_disk_run=load_disk_run,
        read_overrides=read_cover_overrides,
        write_overrides=write_cover_overrides,
        is_thread_running=None,
    )

    register_session_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=Path(output_dir),
        cover_dir=Path(cover_dir),
        read_overrides=read_cover_overrides,
        write_overrides=write_cover_overrides,
    )

    register_daw_mixer_routes(app=app)

    return app


def run_cockpit_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    import uvicorn

    app = create_app()
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run_cockpit_server()
