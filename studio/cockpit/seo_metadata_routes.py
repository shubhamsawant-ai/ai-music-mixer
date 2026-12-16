from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI

from studio.cockpit.metadata_routes import register_metadata_routes
from studio.cockpit.seo_finalize_routes import register_seo_and_finalize_routes


def register_seo_metadata_routes(
    *,
    app: FastAPI,
    orchestrator: Any,
    video_render_fn: Optional[Callable[..., Any]],
    output_dir: Path,
    cover_dir: Path,
    load_disk_run: Callable[[str], Optional[Dict[str, Any]]],
    read_overrides: Callable[[], Dict[str, Any]],
    write_overrides: Callable[[Dict[str, Any]], None],
    normalize_cover_filename: Callable[[Optional[str]], Optional[str]],
    get_run_fn: Callable[[str], Any],
) -> None:
    register_seo_and_finalize_routes(
        app=app,
        orchestrator=orchestrator,
        video_render_fn=video_render_fn,
        output_dir=output_dir,
        load_disk_run=load_disk_run,
        read_overrides=read_overrides,
        write_overrides=write_overrides,
        normalize_cover_filename=normalize_cover_filename,
        get_run_fn=get_run_fn,
    )
    register_metadata_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=output_dir,
        cover_dir=cover_dir,
        load_disk_run=load_disk_run,
        read_overrides=read_overrides,
        write_overrides=write_overrides,
    )
