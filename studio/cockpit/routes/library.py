"""Track library, versions, catalog and video rendering endpoints."""

from __future__ import annotations

import inspect
import logging
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import HTTPException, Query

from studio.config.settings import VALID_VIDEO_MODES
from studio.models.schemas_models import (
    RenderVideoRequest,
)
from studio.utils.track_versions import (
    discover_all_library_tracks,
    discover_versions,
    strip_version_suffix,
    version_folder_name,
)

VideoRenderFn = Callable[[str, str, bool, int, Optional[str]], Dict[str, Any]]

logger = logging.getLogger("MFX.cockpit")


def register_library_routes(
    *,
    app,
    catalog,
    output_dir,
    read_cover_overrides,
    render_video_callable,
    resolved_output,
    save_cover_override,
    write_cover_overrides,
):
    """Track library, versions, catalog and video rendering endpoints."""

    @app.get("/api/library/tracks")
    def list_library_tracks():
        return discover_all_library_tracks(Path(output_dir))

    @app.delete("/api/tracks/{slug}/versions/{version}")
    def delete_track_version(slug: str, version: int, thread_id: Optional[str] = None):

        base_out = Path(output_dir).resolve()
        base_slug = strip_version_suffix(slug)
        ver_num = int(version)
        base_root = (base_out / base_slug).resolve()

        # Collect every possible folder/file location for this version number
        deleted_any = False
        candidate_dirs = [
            (base_root / version_folder_name(base_slug, ver_num)).resolve(),
            (base_root / f"v{ver_num}").resolve(),
            (base_out / f"{base_slug}_v{ver_num}").resolve(),
        ]
        # Also include whatever discover_versions currently points to for ver_num
        for v in discover_versions(base_out, base_slug):
            if int(v.get("version") or 0) == ver_num and v.get("track_dir"):
                p = Path(v["track_dir"]).resolve()
                if p not in candidate_dirs:
                    candidate_dirs.append(p)

        for target_dir in candidate_dirs:
            if not target_dir.exists() or not target_dir.is_relative_to(base_out) or target_dir == base_out:
                continue
            if target_dir == base_root:
                # Legacy flat v1 inside output/<base_slug>/ -> remove only flat v1 files, keep v2+ subdirs
                for pat in ("*_master.wav", "*_raw.wav", "*.mp3", "*.mp4", "track.json"):
                    for fp in target_dir.glob(pat):
                        if fp.is_file():
                            fp.unlink(missing_ok=True)
                            deleted_any = True
            else:
                shutil.rmtree(target_dir, ignore_errors=False)
                deleted_any = True

        if not deleted_any:
            raise HTTPException(status_code=404, detail=f"Version v{ver_num} not found for '{base_slug}'.")

        # Remove empty parent folder if no versions remain
        if base_root.is_dir() and not any(base_root.iterdir()):
            base_root.rmdir()

        remaining = discover_versions(base_out, base_slug)

        # Clean up cached sync state for this thread
        if thread_id:
            store = read_cover_overrides()
            synced = dict(store.get("synced_by_thread", {}).get(thread_id) or {})
            synced["versions"] = remaining
            if remaining:
                latest = remaining[-1]
                synced["current_version"] = int(latest["version"])
                synced["artifacts"] = {
                    "track_dir": latest.get("track_dir", ""),
                    "master_wav": latest.get("master_wav", ""),
                    "raw_wav": latest.get("raw_wav", ""),
                    "mp3": latest.get("mp3", ""),
                    "video_mp4": latest.get("video_mp4", ""),
                    "master_url": latest.get("master_url", ""),
                    "raw_url": latest.get("raw_url", ""),
                    "mp3_url": latest.get("mp3_url", ""),
                    "video_url": latest.get("video_url", ""),
                    "version": int(latest["version"]),
                    "version_label": f"v{int(latest['version'])}",
                    "base_slug": base_slug,
                }
            else:
                synced["current_version"] = 0
                synced["artifacts"] = {}
            store["synced_by_thread"][thread_id] = synced
            write_cover_overrides(store)

        # Clean up SQLite catalog entry for this version if present
        try:
            cat = getattr(app.state, "catalog", None)
            if cat is not None and hasattr(cat, "delete_track"):
                cat.delete_track(base_slug if ver_num == 1 else f"{base_slug}_v{ver_num}")
        except Exception:
            pass

        return {
            "deleted_version": ver_num,
            "base_slug": base_slug,
            "version_count": len(remaining),
            "versions": remaining,
        }

    @app.get("/api/tracks/{slug}/versions")
    def get_track_versions(slug: str):
        base_slug = strip_version_suffix(slug)
        versions = discover_versions(Path(output_dir), base_slug)
        return {
            "base_slug": base_slug,
            "version_count": len(versions),
            "versions": versions,
        }

    @app.get("/api/catalog")
    def list_catalog(
        style: Optional[str] = None,
        min_bpm: Optional[int] = None,
        max_bpm: Optional[int] = None,
        min_score: Optional[float] = None,
        q: Optional[str] = None,
        limit: int = Query(default=100, ge=1, le=500),
    ):
        return catalog.list_tracks(
            style=style,
            min_bpm=min_bpm,
            max_bpm=max_bpm,
            min_score=min_score,
            q=q,
            limit=limit,
        )

    @app.post("/api/catalog/backfill")
    def backfill_catalog():
        indexed = catalog.backfill_from_output_dir(resolved_output)
        return {"indexed": indexed}

    @app.get("/api/catalog/{slug}")
    def get_catalog_track(slug: str):
        track = catalog.get_track(slug)
        if not track:
            raise HTTPException(status_code=404, detail=f"Track '{slug}' not found in catalog.")
        return track

    @app.get("/api/catalog/{slug}/compare")
    def compare_catalog_versions(slug: str, other: Optional[str] = None):
        try:
            return catalog.compare_versions(slug, other_slug=other)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/tracks/{slug}/video")
    def render_track_video(slug: str, req: RenderVideoRequest):
        if getattr(req, "cover_path", None) is not None:
            save_cover_override(slug=slug, cover_path=req.cover_path)
        if req.mode not in VALID_VIDEO_MODES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid mode '{req.mode}'. Valid modes: {list(VALID_VIDEO_MODES)}",
            )
        try:
            sig = inspect.signature(render_video_callable)
            if "duration" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                return render_video_callable(
                    slug,
                    req.mode,
                    req.vertical,
                    req.fps,
                    req.cover_path,
                    duration=req.duration,
                )
            return render_video_callable(slug, req.mode, req.vertical, req.fps, req.cover_path)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
