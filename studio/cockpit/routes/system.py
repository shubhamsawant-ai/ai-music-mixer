"""Static UI, favicon and health endpoints."""

from __future__ import annotations

import logging
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from studio.config.settings import VALID_VIDEO_MODES

logger = logging.getLogger("MFX.cockpit")


def is_acestep_reachable(url: str, timeout: float = 0.8) -> bool:
    base = url.rstrip("/")
    for target in (f"{base}/health", base):
        try:
            req = urllib.request.Request(target, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status < 500:
                    return True
        except urllib.error.HTTPError as err:
            if err.code < 500 and target == base:
                return True
        except Exception:
            return False
    return False


def register_system_routes(*, acestep_url, app, llm_router, orchestrator, resolved_static, static_dir):
    """Static UI, favicon and health endpoints."""

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        icon = resolved_static / "favicon.svg"
        if not icon.is_file():
            raise HTTPException(status_code=404, detail="Favicon not found.")
        return FileResponse(path=icon, media_type="image/svg+xml")

    @app.get("/", response_class=HTMLResponse)
    def cockpit_index():
        index_html = resolved_static / "index.html"
        if index_html.exists():
            return HTMLResponse(index_html.read_text(encoding="utf-8"))
        return HTMLResponse(
            "<h1>MFX Studio Cockpit API</h1><p>Backend is live. Visit <a href='/docs'>/docs</a>.</p>"
        )

    @app.get("/api/health")
    def health():
        llm_info = llm_router.get_info()
        return {
            "status": "ok",
            "acestep_url": acestep_url,
            "acestep_reachable": is_acestep_reachable(acestep_url),
            "llm_provider": llm_info.get("provider", "none"),
            "llm_model": llm_info.get("model", ""),
            "valid_video_modes": list(VALID_VIDEO_MODES),
            "tracked_threads": len(orchestrator.list_threads()),
        }

    @app.get("/app")
    @app.get("/app/{full_path:path}")
    def serve_react_app(full_path: str = ""):
        dist_root = (Path(static_dir).resolve() / "dist").resolve()
        index_html = dist_root / "index.html"
        if not index_html.is_file():
            raise HTTPException(
                status_code=404,
                detail="React cockpit not built yet. Run: cd studio/cockpit/web && npm run build",
            )
        if full_path:
            asset = (dist_root / full_path).resolve()
            if asset.is_relative_to(dist_root) and asset.is_file():
                return FileResponse(asset)
        return FileResponse(index_html)
