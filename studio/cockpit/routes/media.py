"""Cover art, thumbnails and output file endpoints."""

from __future__ import annotations

import base64
import logging
import re
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse

from studio.models.schemas_models import (
    CoverUploadRequest,
    GenerateThumbnailRequest,
    UpdateCoverRequest,
)
from studio.services.thumbnail_service import ThumbnailPromptError, generate_youtube_thumbnail
from studio.utils.track_versions import (
    resolve_cover_file,
    strip_version_suffix,
)

logger = logging.getLogger("MFX.cockpit")


def register_media_routes(
    *, app, cover_dir, orchestrator, output_dir, resolved_covers, save_cover_override, llm_router
):
    """Cover art, thumbnails and output file endpoints."""

    @app.post("/api/runs/{thread_id}/cover")
    def update_run_cover(thread_id: str, req: UpdateCoverRequest):
        slug = req.slug
        if not slug:
            try:
                snap = orchestrator.get_state(thread_id)
                vals = snap.get("values") if isinstance(snap, dict) else {}
                if isinstance(vals, dict):
                    slug = (vals.get("spec") or {}).get("slug") or vals.get("base_slug")
            except Exception:
                pass
        fields_set = getattr(req, "model_fields_set", set())
        saved = save_cover_override(
            thread_id=thread_id,
            slug=slug,
            cover_path=req.cover_path,
            thumbnail_path=req.thumbnail_path,
            update_cover=("cover_path" in fields_set or not fields_set),
            update_thumbnail=("thumbnail_path" in fields_set),
        )
        return {"thread_id": thread_id, "slug": slug, **saved}

    @app.post("/api/thumbnail/generate")
    def generate_thumbnail_endpoint(req: GenerateThumbnailRequest):
        project_root = Path.cwd()
        _, resolved_cover = resolve_cover_file(
            req.cover_path, project_root=project_root, cover_dir=Path(cover_dir)
        )
        llm_fn = llm_router.active_callable()
        llm_info = llm_router.get_info()
        selected_model = "/".join(
            part for part in (llm_info.get("provider"), llm_info.get("model")) if part
        )
        try:
            result = generate_youtube_thumbnail(
                cover_dir=Path(cover_dir),
                filename=req.filename,
                title=req.title,
                concept=req.concept,
                style=req.style,
                subtitle=req.subtitle,
                accent_tag=req.accent_tag,
                bpm=req.bpm,
                category=req.category,
                source_cover_path=resolved_cover,
                llm_fn=llm_fn,
                prompt_model=selected_model,
            )
        except ThumbnailPromptError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Thumbnail generation failed: {exc}") from exc

        if req.thread_id or req.slug:
            save_cover_override(
                thread_id=req.thread_id,
                slug=req.slug,
                thumbnail_path=result["path"],
                update_cover=False,
                update_thumbnail=True,
            )
        return result

    @app.get("/api/output-file/{rel_path:path}")
    def serve_output_file(rel_path: str):
        base_out = Path(output_dir).resolve()
        target = (base_out / rel_path).resolve()
        if not target.is_relative_to(base_out) or not target.is_file():
            raise HTTPException(status_code=404, detail="Output media file not found.")
        return FileResponse(target)

    @app.get("/api/covers")
    def list_covers():
        resolved_covers = Path(cover_dir).resolve()
        resolved_covers.mkdir(parents=True, exist_ok=True)
        valid_exts = {".png", ".jpg", ".jpeg", ".webp"}
        files = [p for p in resolved_covers.iterdir() if p.is_file() and p.suffix.lower() in valid_exts]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return [
            {
                "filename": p.name,
                "path": f"cover_image/{p.name}",
                "url": f"/api/covers/{p.name}",
                "size_bytes": p.stat().st_size,
            }
            for p in files
        ]

    @app.post("/api/covers/upload")
    def upload_cover(req: CoverUploadRequest):
        resolved_covers = Path(cover_dir).resolve()
        resolved_covers.mkdir(parents=True, exist_ok=True)

        raw_name = Path(req.filename).name
        stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(raw_name).stem).strip("_") or "cover"
        ext = Path(raw_name).suffix.lower()

        payload = req.data_url.strip()
        if payload.startswith("data:") and "," in payload:
            header, b64_body = payload.split(",", 1)
            if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
                if "png" in header:
                    ext = ".png"
                elif "webp" in header:
                    ext = ".webp"
                else:
                    ext = ".jpg"
        else:
            b64_body = payload
            if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
                ext = ".png"

        try:
            raw_bytes = base64.b64decode(b64_body, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid base64 image payload: {exc}") from exc

        if not raw_bytes or len(raw_bytes) > 15 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Image must be between 1 byte and 15 MB.")

        dest = (resolved_covers / f"{stem}{ext}").resolve()
        if not dest.is_relative_to(resolved_covers):
            raise HTTPException(status_code=400, detail="Invalid cover filename.")
        dest.write_bytes(raw_bytes)

        return {
            "filename": dest.name,
            "path": f"cover_image/{dest.name}",
            "url": f"/api/covers/{dest.name}",
            "size_bytes": len(raw_bytes),
        }

    @app.get("/api/media/{slug}/{filename:path}")
    def get_media(slug: str, filename: str):
        base_out = Path(output_dir).resolve()
        # 1. Direct match: output/<slug>/<filename> (supports nested v2/file or <slug>_v2/file)
        direct = (base_out / slug / filename).resolve()
        if direct.is_relative_to(base_out) and direct.is_file():
            return FileResponse(direct)

        # 2. Subdirectory fallback for legacy flat URLs (e.g. /api/media/<slug>/v2_master.wav)
        base_slug = strip_version_suffix(slug)
        target_name = Path(filename).name
        search_root = (base_out / base_slug).resolve()
        if search_root.is_relative_to(base_out) and search_root.is_dir():
            matches = sorted(
                (p for p in search_root.rglob(target_name) if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if matches and matches[0].resolve().is_relative_to(base_out):
                return FileResponse(matches[0].resolve())

        raise HTTPException(status_code=404, detail=f"Media file not found: {slug}/{filename}")

    @app.get("/api/covers/{filename}")
    def serve_cover_image(filename: str):
        target = (resolved_covers / filename).resolve()
        if not target.is_relative_to(resolved_covers) or not target.is_file():
            raise HTTPException(status_code=404, detail="Cover image not found.")
        return FileResponse(path=target)
