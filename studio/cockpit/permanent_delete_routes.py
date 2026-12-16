from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, HTTPException

from studio.services.permanent_delete_service import PermanentDeleteService

logger = logging.getLogger("momentumfx.cockpit")


def register_permanent_delete_routes(
    *,
    app: FastAPI,
    orchestrator: Any,
    output_dir: Path,
    load_disk_run: Callable[[str], Optional[Dict[str, Any]]],
    read_overrides: Callable[[], Dict[str, Any]],
    write_overrides: Callable[[Dict[str, Any]], None],
    is_thread_running: Optional[Callable[[str], bool]] = None,
    on_threads_deleted: Optional[Callable[[list[str]], None]] = None,
) -> None:
    def _build_service() -> PermanentDeleteService:
        return PermanentDeleteService(
            orchestrator=orchestrator,
            output_dir=Path(output_dir),
            catalog=getattr(app.state, "catalog", None),
            load_disk_run=load_disk_run,
            read_overrides=read_overrides,
            write_overrides=write_overrides,
        )

    @app.get("/api/runs/{thread_id}/permanent-preview")
    def preview_permanent_delete(thread_id: str):
        svc = _build_service()
        lineage = svc.collect_lineage(thread_id)
        if not lineage["exists"]:
            raise HTTPException(status_code=404, detail=f"Run '{thread_id}' not found.")
        return {
            "thread_id": thread_id,
            "root_slugs": lineage["root_slugs"],
            "related_thread_ids": lineage["related_thread_ids"],
            "output_paths": [str(p) for p in lineage["output_targets"]],
            "lyrics_files": [str(p) for p in lineage["lyrics_targets"]],
        }

    @app.delete("/api/runs/{thread_id}/permanent")
    def permanent_delete_run(thread_id: str, force: bool = False):
        svc = _build_service()
        lineage = svc.collect_lineage(thread_id)
        if not lineage["exists"]:
            raise HTTPException(status_code=404, detail=f"Run '{thread_id}' not found.")

        if not force and callable(is_thread_running):
            active = [tid for tid in lineage["related_thread_ids"] if is_thread_running(tid)]
            if active:
                raise HTTPException(
                    status_code=409,
                    detail=f"Cannot delete while run is actively rendering: {', '.join(active)}.",
                )

        try:
            result = svc.permanent_delete(thread_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Permanent delete failed for %s", thread_id)
            raise HTTPException(status_code=500, detail=f"Permanent delete failed: {exc}") from exc

        if callable(on_threads_deleted):
            try:
                on_threads_deleted(result["deleted_thread_ids"])
            except Exception:
                pass

        return result
