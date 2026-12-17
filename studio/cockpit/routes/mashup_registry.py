from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, HTTPException

from studio.models.multi_track_mashup_models import MashupPlanRequest
from studio.services.language_style_registry import MusicRegistryService, get_default_registry
from studio.services.multi_track_mashup_service import MashupRenderRequest, MultiVocalMashupService

logger = logging.getLogger("momentumfx.cockpit")


def enrich_studio_options(
    base_options: Dict[str, Any],
    *,
    registry: Optional[MusicRegistryService] = None,
) -> Dict[str, Any]:
    reg = registry or get_default_registry()
    cat = reg.export_catalog()
    merged = dict(base_options or {})
    merged["languages"] = cat["languages"]
    merged["languages_catalog"] = cat["languages_catalog"]
    merged["styles_catalog"] = cat["styles_catalog"]
    merged["mashup_styles"] = cat["mashup_styles"]
    merged["workflows"] = cat["workflows"]
    return merged


def register_mashup_registry_routes(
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
    out_dir = Path(output_dir)
    reg = registry or get_default_registry()
    resolved_vocal = Path(vocal_root) if vocal_root is not None else (out_dir.resolve().parent / "vocal")
    defaults_path = out_dir.resolve().parent / "data" / "metadata_defaults.json"

    mashup_svc = MultiVocalMashupService(
        vocal_root=resolved_vocal,
        output_dir=out_dir,
        cover_dir=Path(cover_dir),
        registry=reg,
    )

    @app.get("/api/registry")
    def get_music_registry():
        return reg.export_catalog()

    @app.post("/api/registry/languages")
    def upsert_registry_language(payload: Dict[str, Any]):
        try:
            saved = reg.upsert_language(payload or {})
            return {"language": saved.model_dump(mode="json"), "catalog": reg.export_catalog()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/registry/styles")
    def upsert_registry_style(payload: Dict[str, Any]):
        try:
            saved = reg.upsert_style(payload or {})
            try:
                from studio.config.presets import sync_registry_presets

                sync_registry_presets()
            except Exception:
                pass
            return {"style": saved.model_dump(mode="json"), "catalog": reg.export_catalog()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/vocals")
    def list_vocals(analyze: bool = False):
        return {
            "vocal_root": str(resolved_vocal),
            "items": mashup_svc.list_vocal_library(quick_analyze=analyze),
        }

    @app.post("/api/vocals/upload")
    def upload_vocal(payload: Dict[str, Any]):
        filename = str((payload or {}).get("filename") or "")
        data_url = str((payload or {}).get("data_url") or "")
        if not filename or not data_url:
            raise HTTPException(status_code=400, detail="filename and data_url are required.")
        try:
            item = mashup_svc.save_uploaded_vocal(filename, data_url)
            return {"item": item, "items": mashup_svc.list_vocal_library(quick_analyze=False)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/vocals/analyze")
    def analyze_vocal(payload: Dict[str, Any]):
        src = str((payload or {}).get("source_path") or "").strip()
        run_demucs = bool((payload or {}).get("extract_stems", False))
        if not src:
            raise HTTPException(status_code=400, detail="source_path is required.")
        try:
            return mashup_svc.analyze_vocal_source(src, run_demucs=run_demucs)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Vocal analysis failed: {exc}") from exc

    @app.post("/api/mashup/plan")
    def plan_vocal_mashup(req: MashupPlanRequest):
        try:
            return mashup_svc.plan_mashup(req)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/mashup/render")
    def render_vocal_mashup(req: MashupRenderRequest):
        try:
            result = mashup_svc.render_mashup(
                req,
                trend_service=getattr(orchestrator.deps, "trend_service", None),
                llm_fn=orchestrator.deps.get_llm(),
                metadata_defaults_path=defaults_path,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Multi-vocal mashup render failed")
            raise HTTPException(status_code=500, detail=f"Mashup render failed: {exc}") from exc

        # Persist synced state so Runs & History + SEO + Metadata reload cleanly
        tid = result["thread_id"]
        ver = result["version"]
        store = read_overrides()
        store.setdefault("synced_by_thread", {})
        synced = dict(store["synced_by_thread"].get(tid) or {})
        synced.update(
            {
                "status": "audio_rendered",
                "current_version": ver,
                "spec": result["spec"],
                "artifacts": result["artifacts"],
            }
        )
        if result.get("seo_report"):
            synced["seo_report"] = result["seo_report"]
            sbv = dict(synced.get("seo_by_version") or {})
            sbv[str(ver)] = result["seo_report"]
            synced["seo_by_version"] = sbv
        if result.get("metadata_record"):
            mbv = dict(synced.get("metadata_by_version") or {})
            mbv[str(ver)] = result["metadata_record"]
            synced["metadata_by_version"] = mbv
        store["synced_by_thread"][tid] = synced
        write_overrides(store)

        try:
            cat = getattr(app.state, "catalog", None)
            if cat is not None and hasattr(cat, "backfill"):
                cat.backfill(out_dir)
        except Exception:
            pass

        return result
