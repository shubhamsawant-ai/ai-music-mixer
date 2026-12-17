"""Helper functions used by studio.cockpit.routes.sessions."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI

logger = logging.getLogger("momentumfx.cockpit")


def sync_rendered_session_to_cockpit(
    *,
    app: FastAPI,
    out_dir: Path,
    manifest: Any,
    read_overrides: Optional[Callable[[], Dict[str, Any]]] = None,
    write_overrides: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> None:
    """Bridges a rendered Studio v2 session into Release Desk (synced_by_thread + catalog backfill)."""
    tid = f"disk_{manifest.base_slug}"
    ver = int((manifest.artifacts or {}).get("version") or 1)
    spec = manifest.spec
    wf = spec.workflow_intent
    mode = "mashup" if wf == "mashup" else ("remix" if wf == "remix" else "create")
    spec_dict = {
        "mode": mode,
        "slug": manifest.base_slug,
        "title": spec.title,
        "style": spec.style,
        "bpm": int(round(float(spec.master_bpm))),
        "duration": int(
            round(float((manifest.artifacts or {}).get("duration_sec") or spec.target_duration_sec))
        ),
        "key": spec.master_key,
        "target_lufs": float(spec.target_lufs),
        "lang": spec.language,
        "voice_type": "male" if spec.voice_type == "instrumental" else spec.voice_type,
        "voice_description": spec.voice_description,
        "video_mode": spec.video_mode,
        "cover_path": spec.cover_path,
        "prompt": spec.music_prompt,
        "lyrics_text": spec.lyrics_text,
    }

    if callable(read_overrides) and callable(write_overrides):
        store = read_overrides()
        if isinstance(store, dict):
            store.setdefault("synced_by_thread", {})
            synced = dict(store["synced_by_thread"].get(tid) or {})
            synced.update(
                {
                    "status": "audio_rendered",
                    "current_version": ver,
                    "spec": spec_dict,
                    "artifacts": dict(manifest.artifacts or {}),
                }
            )
            if manifest.seo_report:
                synced["seo_report"] = manifest.seo_report
                sbv = dict(synced.get("seo_by_version") or {})
                sbv[str(ver)] = manifest.seo_report
                synced["seo_by_version"] = sbv
            if manifest.metadata_record:
                mbv = dict(synced.get("metadata_by_version") or {})
                mbv[str(ver)] = manifest.metadata_record
                synced["metadata_by_version"] = mbv
            store["synced_by_thread"][tid] = synced
            write_overrides(store)

    try:
        cat = getattr(app.state, "catalog", None)
        if cat is not None and hasattr(cat, "backfill"):
            cat.backfill(out_dir)
    except Exception:
        logger.debug("Catalog backfill skipped after v2 session render", exc_info=True)
