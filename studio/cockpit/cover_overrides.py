"""Persisted cover and thumbnail overrides per run and track."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from studio.utils.track_versions import (
    discover_versions,
    merge_versions_list,
    normalize_cover_filename,
    strip_version_suffix,
    to_output_media_url,
)

logger = logging.getLogger("MFX.cockpit")


def build_cover_override_store(*, output_dir):
    """Persisted cover and thumbnail overrides per run and track."""

    def cover_overrides_file() -> Path:
        p = Path(output_dir).resolve() / ".cover_overrides.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def read_cover_overrides() -> Dict[str, Any]:
        fp = cover_overrides_file()
        default_store: Dict[str, Any] = {
            "by_thread": {},
            "by_slug": {},
            "thumb_by_thread": {},
            "thumb_by_slug": {},
            "synced_by_thread": {},
        }
        if not fp.is_file():
            return default_store
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k in default_store:
                    default_store[k] = dict(data.get(k) or {})
        except Exception:
            pass
        return default_store

    def write_cover_overrides(store: Dict[str, Any]) -> None:
        cover_overrides_file().write_text(
            json.dumps(store, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def save_cover_override(
        *,
        thread_id: Optional[str] = None,
        slug: Optional[str] = None,
        cover_path: Optional[str] = None,
        thumbnail_path: Optional[str] = None,
        update_cover: bool = True,
        update_thumbnail: bool = False,
    ) -> Dict[str, Optional[str]]:
        base_slug = strip_version_suffix(slug) if slug else None
        store = read_cover_overrides()

        norm_cover = normalize_cover_filename(cover_path) if cover_path else None
        norm_thumb = normalize_cover_filename(thumbnail_path) if thumbnail_path else None

        if update_cover:
            if thread_id:
                store["by_thread"][thread_id] = norm_cover or ""
            if base_slug:
                store["by_slug"][base_slug] = norm_cover or ""

        if update_thumbnail:
            if thread_id:
                store["thumb_by_thread"][thread_id] = norm_thumb or ""
            if base_slug:
                store["thumb_by_slug"][base_slug] = norm_thumb or ""

        write_cover_overrides(store)

        if base_slug:
            for meta_path in (
                Path(output_dir).resolve() / base_slug / "track_meta.json",
                Path(output_dir).resolve() / (slug or base_slug) / "track_meta.json",
            ):
                if meta_path.is_file():
                    try:
                        meta = json.loads(meta_path.read_text(encoding="utf-8"))
                        if isinstance(meta, dict):
                            if update_cover:
                                meta["cover_path"] = norm_cover
                            if update_thumbnail:
                                meta["thumbnail_path"] = norm_thumb
                            meta_path.write_text(
                                json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
                            )
                    except Exception:
                        pass

        resolved_cover = (
            (store["by_thread"].get(thread_id) if thread_id in store["by_thread"] else None)
            or (store["by_slug"].get(base_slug) if base_slug in store["by_slug"] else None)
            or None
        )
        resolved_thumb = (
            (store["thumb_by_thread"].get(thread_id) if thread_id in store["thumb_by_thread"] else None)
            or (store["thumb_by_slug"].get(base_slug) if base_slug in store["thumb_by_slug"] else None)
            or None
        )
        return {"cover_path": resolved_cover or None, "thumbnail_path": resolved_thumb or None}

    def apply_cover_overrides(thread_id: str, detail: Any) -> Any:
        store = read_cover_overrides()
        state = detail.get("state") if isinstance(detail, dict) else getattr(detail, "state", None)
        if not isinstance(state, dict):
            return detail

        # Apply persisted Sync & Judge overlay (cleared whenever a new render/regenerate starts)
        synced = store["synced_by_thread"].get(thread_id)
        if isinstance(synced, dict):
            for key in ("post_verdict", "post_suggestions", "audio_metrics", "artifacts", "current_version"):
                if synced.get(key) is not None:
                    state[key] = synced[key]
            if isinstance(synced.get("spec"), dict) and isinstance(state.get("spec"), dict):
                state["spec"] = {**state["spec"], **synced["spec"]}
            if isinstance(synced.get("versions"), list):
                state["versions"] = synced["versions"]

        spec = state.get("spec")
        if isinstance(spec, dict):
            raw_slug = spec.get("slug") or state.get("base_slug") or state.get("slug") or ""
            base_slug = strip_version_suffix(raw_slug) if raw_slug else ""
            if base_slug:
                state["base_slug"] = base_slug
                discovered = discover_versions(Path(output_dir), base_slug)
                merged_vers = merge_versions_list(state.get("versions"), discovered)
                if merged_vers:
                    state["versions"] = merged_vers
                    state["current_version"] = int(state.get("current_version") or merged_vers[-1]["version"])
                    cur_v = state["current_version"]
                    cur_entry = next(
                        (v for v in merged_vers if int(v.get("version") or 0) == cur_v), merged_vers[-1]
                    )
                    arts = dict(state.get("artifacts") or {})
                    for k in (
                        "track_dir",
                        "master_wav",
                        "raw_wav",
                        "mp3",
                        "video_mp4",
                        "master_url",
                        "raw_url",
                        "mp3_url",
                        "video_url",
                    ):
                        if cur_entry.get(k):
                            arts[k] = cur_entry[k]
                    if arts.get("master_wav") and not arts.get("master_url"):
                        arts["master_url"] = to_output_media_url(arts["master_wav"], Path(output_dir))
                    state["artifacts"] = arts

            if thread_id in store["by_thread"]:
                spec["cover_path"] = store["by_thread"][thread_id] or None
            elif base_slug and base_slug in store["by_slug"]:
                spec["cover_path"] = store["by_slug"][base_slug] or None

            if thread_id in store["thumb_by_thread"]:
                spec["thumbnail_path"] = store["thumb_by_thread"][thread_id] or None
            elif base_slug and base_slug in store["thumb_by_slug"]:
                spec["thumbnail_path"] = store["thumb_by_slug"][base_slug] or None
        return detail

    return read_cover_overrides, write_cover_overrides, save_cover_override, apply_cover_overrides
