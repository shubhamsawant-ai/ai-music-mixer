from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import FastAPI, HTTPException

from studio.orchestrator.metadata_service import (
    MusicMetadata,
    build_youtube_optimized_metadata,
    embed_metadata_into_file,
    load_metadata_defaults,
    load_metadata_from_disk,
    probe_media_metadata,
    review_music_metadata,
    sanitize_custom_tags,
    save_metadata_defaults,
    save_metadata_to_disk,
)
from studio.orchestrator.seo_service import load_seo_kit_from_disk
from studio.orchestrator.version_utils import (
    discover_versions,
    find_version_artifacts,
    merge_versions_list,
    strip_version_suffix,
)

logger = logging.getLogger("MFX.cockpit")


def _resolve_cover_file(cover_path: Optional[str], cover_dir: Path, output_dir: Path) -> Optional[Path]:
    if not cover_path:
        return None
    raw = str(cover_path).strip()
    candidates = [
        Path(raw),
        Path(cover_dir) / Path(raw).name,
        Path(output_dir).resolve().parent / raw,
    ]
    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def _coerce_metadata_dict(raw: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(raw or {})
    kw = data.get("keywords", [])
    if isinstance(kw, str):
        data["keywords"] = [k.strip() for k in kw.split(",") if k.strip()]
    elif isinstance(kw, list):
        data["keywords"] = [str(k).strip() for k in kw if str(k).strip()]
    else:
        data["keywords"] = []

    hashes = data.get("hashtags", [])
    if isinstance(hashes, str):
        data["hashtags"] = [h.strip() for h in re.split(r"[\s,]+", hashes) if h.strip()]
    elif isinstance(hashes, list):
        data["hashtags"] = [str(h).strip() for h in hashes if str(h).strip()]
    else:
        data["hashtags"] = []

    if data.get("bpm") is not None:
        data["bpm"] = str(data["bpm"]).strip()
    if data.get("date") is not None:
        data["date"] = str(data["date"]).strip()

    data["custom_tags"] = sanitize_custom_tags(data.get("custom_tags"))

    return MusicMetadata(**{k: v for k, v in data.items() if k in MusicMetadata.model_fields}).model_dump(
        mode="json"
    )


def register_metadata_routes(
    *,
    app: FastAPI,
    orchestrator: Any,
    output_dir: Path,
    cover_dir: Path,
    load_disk_run: Callable[[str], Optional[Dict[str, Any]]],
    read_overrides: Callable[[], Dict[str, Any]],
    write_overrides: Callable[[Dict[str, Any]], None],
    defaults_path: Optional[Path] = None,
) -> None:
    out_dir = Path(output_dir)
    cov_dir = Path(cover_dir)
    resolved_defaults_path = (
        Path(defaults_path)
        if defaults_path is not None
        else (out_dir.resolve().parent / "data" / "metadata_defaults.json")
    )

    @app.get("/api/metadata/defaults")
    def get_metadata_defaults():
        return load_metadata_defaults(resolved_defaults_path)

    @app.post("/api/metadata/defaults")
    def update_metadata_defaults(payload: Dict[str, Any]):
        return save_metadata_defaults(payload or {}, resolved_defaults_path)

    def _resolve_meta_context(
        thread_id: str,
        requested_version: Optional[int] = None,
        spec_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        snap = orchestrator.get_state(thread_id)
        state = dict((snap.get("values") if isinstance(snap, dict) else None) or {})
        if not state:
            state = load_disk_run(thread_id) or {}
        if not state:
            raise HTTPException(status_code=404, detail=f"Run '{thread_id}' not found.")

        store = read_overrides()
        synced = dict((store.get("synced_by_thread") or {}).get(thread_id) or {})

        spec_dict = dict(state.get("spec") or {})
        if isinstance(synced.get("spec"), dict):
            spec_dict.update({k: v for k, v in synced["spec"].items() if v is not None})
        if isinstance(spec_override, dict):
            for k, v in spec_override.items():
                if v is not None:
                    spec_dict[k] = v

        base_slug = strip_version_suffix(
            spec_dict.get("slug") or state.get("base_slug") or thread_id.replace("disk_", "")
        )
        spec_dict["slug"] = base_slug
        spec_dict.setdefault("title", state.get("user_intent") or base_slug.replace("_", " ").title())

        discovered = discover_versions(out_dir, base_slug)
        versions = merge_versions_list(synced.get("versions") or state.get("versions"), discovered)

        target_ver = int(
            requested_version
            or synced.get("current_version")
            or state.get("current_version")
            or (versions[-1]["version"] if versions else 1)
        )
        selected_entry = next((v for v in versions if int(v.get("version") or 0) == target_ver), None)
        if not selected_entry and versions:
            selected_entry = versions[-1]
            target_ver = int(selected_entry["version"])

        artifacts = dict(state.get("artifacts") or {})
        if isinstance(synced.get("artifacts"), dict):
            artifacts.update(synced["artifacts"])
        if selected_entry:
            for k in ("track_dir", "master_wav", "raw_wav", "mp3", "video_mp4"):
                if selected_entry.get(k):
                    artifacts[k] = selected_entry[k]
        if not artifacts.get("master_wav"):
            flat = find_version_artifacts(out_dir / base_slug)
            for k in ("track_dir", "master_wav", "raw_wav", "mp3", "video_mp4"):
                if flat.get(k) and not artifacts.get(k):
                    artifacts[k] = flat[k]

        track_dir_path = Path(
            str(
                artifacts.get("track_dir")
                or (Path(artifacts["master_wav"]).parent if artifacts.get("master_wav") else (out_dir / base_slug))
            )
        )

        seo_by_ver = dict(synced.get("seo_by_version") or {})
        seo_kit = (
            seo_by_ver.get(str(target_ver))
            or load_seo_kit_from_disk(out_dir, base_slug, version_dir=track_dir_path)
            or (synced.get("seo_report") if isinstance(synced.get("seo_report"), dict) else None)
            or (state.get("seo_report") if isinstance(state.get("seo_report"), dict) else None)
        )

        media_files: Dict[str, Dict[str, Any]] = {}
        for key in ("mp3", "master_wav", "video_mp4"):
            fp = str(artifacts.get(key) or "")
            if fp and Path(fp).is_file():
                media_files[key] = probe_media_metadata(Path(fp))

        primary_probe = media_files.get("mp3") or media_files.get("master_wav") or media_files.get("video_mp4") or {}
        cover_file = _resolve_cover_file(
            spec_dict.get("thumbnail_path") or spec_dict.get("cover_path"),
            cov_dir,
            out_dir,
        )

        return {
            "spec_dict": spec_dict,
            "base_slug": base_slug,
            "target_ver": target_ver,
            "track_dir": track_dir_path,
            "artifacts": artifacts,
            "seo_kit": seo_kit,
            "media_files": media_files,
            "primary_probe": primary_probe,
            "cover_file": cover_file,
            "defaults": load_metadata_defaults(resolved_defaults_path),
            "has_audio": bool(media_files.get("mp3") or media_files.get("master_wav")),
            "has_video": bool(media_files.get("video_mp4")),
            "has_cover_or_thumb": bool(
                cover_file is not None
                or spec_dict.get("thumbnail_path")
                or spec_dict.get("cover_path")
                or primary_probe.get("has_embedded_cover")
            ),
        }

    @app.get("/api/runs/{thread_id}/metadata")
    def get_run_metadata(thread_id: str, version: Optional[int] = None):
        ctx = _resolve_meta_context(thread_id, requested_version=version)
        saved_record = load_metadata_from_disk(out_dir, ctx["base_slug"], version_dir=ctx["track_dir"])
        yt_optimized = build_youtube_optimized_metadata(
            ctx["spec_dict"],
            seo_kit=ctx["seo_kit"],
            existing_meta=(saved_record or {}).get("metadata"),
            version=ctx["target_ver"],
            defaults=ctx["defaults"],
        )

        if saved_record and isinstance(saved_record.get("metadata"), dict):
            active_meta = _coerce_metadata_dict(saved_record["metadata"])
        else:
            embedded = dict(ctx["primary_probe"].get("tags") or {})
            embedded_custom = dict(ctx["primary_probe"].get("custom_tags") or {})
            if any(embedded.values()) or embedded_custom:
                merged = dict(yt_optimized)
                for k, v in embedded.items():
                    if v:
                        if k == "keywords":
                            merged["keywords"] = [x.strip() for x in v.split(",") if x.strip()]
                        else:
                            merged[k] = v
                merged["custom_tags"] = {**dict(merged.get("custom_tags") or {}), **embedded_custom}
                active_meta = _coerce_metadata_dict(merged)
            else:
                active_meta = yt_optimized

        review = (
            saved_record.get("review")
            if isinstance(saved_record, dict) and isinstance(saved_record.get("review"), dict)
            else review_music_metadata(
                active_meta,
                spec=ctx["spec_dict"],
                seo_kit=ctx["seo_kit"],
                defaults=ctx["defaults"],
                has_cover_or_thumb=ctx["has_cover_or_thumb"],
                has_audio_file=ctx["has_audio"],
                has_video_mp4=ctx["has_video"],
                llm_fn=None,
            )
        )

        return {
            "version": ctx["target_ver"],
            "base_slug": ctx["base_slug"],
            "defaults": ctx["defaults"],
            "metadata": active_meta,
            "youtube_optimized": yt_optimized,
            "embedded_files": ctx["media_files"],
            "review": review,
            "updated_at": (saved_record or {}).get("updated_at") or "",
        }

    @app.post("/api/runs/{thread_id}/metadata/review")
    def review_run_metadata(thread_id: str, payload: Optional[Dict[str, Any]] = None):
        body = payload or {}
        ctx = _resolve_meta_context(
            thread_id,
            requested_version=body.get("version"),
            spec_override=body.get("spec") if isinstance(body.get("spec"), dict) else None,
        )
        raw_meta = body.get("metadata")
        if not isinstance(raw_meta, dict):
            raw_meta = build_youtube_optimized_metadata(
                ctx["spec_dict"],
                seo_kit=ctx["seo_kit"],
                version=ctx["target_ver"],
                defaults=ctx["defaults"],
            )
        meta = _coerce_metadata_dict(raw_meta)

        use_llm = bool(body.get("use_llm", True))
        llm_fn = orchestrator.deps.get_llm() if use_llm else None
        review = review_music_metadata(
            meta,
            spec=ctx["spec_dict"],
            seo_kit=ctx["seo_kit"],
            defaults=ctx["defaults"],
            has_cover_or_thumb=ctx["has_cover_or_thumb"],
            has_audio_file=ctx["has_audio"],
            has_video_mp4=ctx["has_video"],
            llm_fn=llm_fn,
        )
        return {
            "version": ctx["target_ver"],
            "base_slug": ctx["base_slug"],
            "metadata": meta,
            "review": review,
        }

    @app.post("/api/runs/{thread_id}/metadata/save")
    def save_run_metadata(thread_id: str, payload: Dict[str, Any]):
        body = payload or {}
        ctx = _resolve_meta_context(
            thread_id,
            requested_version=body.get("version"),
            spec_override=body.get("spec") if isinstance(body.get("spec"), dict) else None,
        )
        raw_meta = body.get("metadata") if isinstance(body.get("metadata"), dict) else body
        meta = _coerce_metadata_dict(raw_meta)

        embed_files = bool(body.get("embed_files", True))
        embed_results: List[Dict[str, Any]] = []
        if embed_files:
            for key in ("mp3", "master_wav", "video_mp4"):
                fp = str(ctx["artifacts"].get(key) or "")
                if fp and Path(fp).is_file():
                    res = embed_metadata_into_file(
                        Path(fp),
                        meta,
                        cover_image_path=ctx["cover_file"],
                    )
                    res["kind"] = key
                    embed_results.append(res)

        refreshed_files: Dict[str, Dict[str, Any]] = {}
        for key in ("mp3", "master_wav", "video_mp4"):
            fp = str(ctx["artifacts"].get(key) or "")
            if fp and Path(fp).is_file():
                refreshed_files[key] = probe_media_metadata(Path(fp))

        review = review_music_metadata(
            meta,
            spec=ctx["spec_dict"],
            seo_kit=ctx["seo_kit"],
            defaults=ctx["defaults"],
            has_cover_or_thumb=ctx["has_cover_or_thumb"],
            has_audio_file=ctx["has_audio"],
            has_video_mp4=ctx["has_video"],
            llm_fn=None,
        )

        record = {
            "version": ctx["target_ver"],
            "base_slug": ctx["base_slug"],
            "metadata": meta,
            "review": review,
            "embed_results": embed_results,
            "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
        save_metadata_to_disk(out_dir, ctx["base_slug"], ctx["track_dir"], record)

        store = read_overrides()
        store.setdefault("synced_by_thread", {})
        synced = dict(store["synced_by_thread"].get(thread_id) or {})
        meta_by_ver = dict(synced.get("metadata_by_version") or {})
        meta_by_ver[str(ctx["target_ver"])] = record
        synced["metadata_by_version"] = meta_by_ver
        store["synced_by_thread"][thread_id] = synced
        write_overrides(store)

        return {
            **record,
            "embedded_files": refreshed_files,
        }
