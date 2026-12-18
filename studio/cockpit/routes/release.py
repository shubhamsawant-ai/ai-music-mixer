from __future__ import annotations

import inspect
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, HTTPException

from studio.helpers.release_helpers import to_output_media_url
from studio.services.youtube_seo_kit_service import (
    generate_youtube_seo_kit,
    load_seo_kit_from_disk,
    save_seo_kit_to_disk,
    score_youtube_seo,
)
from studio.utils.track_versions import (
    discover_versions,
    find_version_artifacts,
    merge_versions_list,
    strip_version_suffix,
)

logger = logging.getLogger("MFX.cockpit")


def attach_release_data_to_run(
    detail: Any,
    *,
    output_dir: Path,
    read_overrides: Callable[[], Dict[str, Any]],
    thread_id: Optional[str] = None,
) -> Any:
    try:
        if hasattr(detail, "model_dump"):
            detail = detail.model_dump()
        if not isinstance(detail, dict):
            return detail

        tid = str(detail.get("thread_id") or thread_id or "")
        st = detail.get("state")
        if hasattr(st, "model_dump"):
            st = st.model_dump()
            detail["state"] = st
        if not isinstance(st, dict):
            st = {}
            detail["state"] = st

        store = read_overrides()
        syn = (store.get("synced_by_thread") or {}).get(tid)
        if isinstance(syn, dict):
            if syn.get("seo_by_version"):
                st["seo_by_version"] = dict(syn["seo_by_version"])
            if syn.get("seo_report"):
                st["seo_report"] = dict(syn["seo_report"])
            if syn.get("current_version"):
                st["current_version"] = syn["current_version"]
            if isinstance(syn.get("artifacts"), dict):
                cur_arts = dict(st.get("artifacts") or {})
                for ak, av in syn["artifacts"].items():
                    if av:
                        cur_arts[ak] = av
                st["artifacts"] = cur_arts
            if isinstance(syn.get("versions"), list) and syn["versions"]:
                by_v = {
                    int(v.get("version") or 0): v
                    for v in syn["versions"]
                    if isinstance(v, dict) and v.get("version")
                }
                if isinstance(st.get("versions"), list):
                    for entry in st["versions"]:
                        vn = int(entry.get("version") or 0)
                        if vn in by_v:
                            for k in ("video_mp4", "video_url", "score", "passed"):
                                if by_v[vn].get(k) is not None and by_v[vn].get(k) != "":
                                    entry[k] = by_v[vn][k]
            if syn.get("status"):
                st["status"] = syn["status"]
                detail["status"] = syn["status"]
                if syn["status"] == "completed":
                    detail["interrupt"] = None

        b_slug = strip_version_suffix((st.get("spec") or {}).get("slug") or st.get("base_slug") or "")
        if b_slug:
            sbv = dict(st.get("seo_by_version") or {})
            for v in st.get("versions") or []:
                vn = str(v.get("version") or "")
                if vn and vn not in sbv and v.get("track_dir"):
                    dk = load_seo_kit_from_disk(output_dir, b_slug, version_dir=Path(v["track_dir"]))
                    if dk:
                        sbv[vn] = dk
            if sbv:
                st["seo_by_version"] = sbv
                cur_k = str(st.get("current_version") or "")
                if not st.get("seo_report"):
                    st["seo_report"] = sbv.get(cur_k) or list(sbv.values())[-1]
            elif not st.get("seo_report"):
                rk = load_seo_kit_from_disk(output_dir, b_slug)
                if rk:
                    st["seo_report"] = rk
    except Exception:
        logger.debug("SEO/finalize hydration skipped for detail", exc_info=True)
    return detail


def attach_release_data_to_runs(
    runs_payload: Any,
    *,
    read_overrides: Callable[[], Dict[str, Any]],
) -> Any:
    """Applies synced/finalized status, post_score, and seo_score to GET /api/runs rows."""
    try:
        store = read_overrides()
        synced_map = store.get("synced_by_thread") or {}
        if not synced_map:
            return runs_payload

        def _patch_row(row: Any) -> Any:
            if hasattr(row, "model_dump"):
                row = row.model_dump()
            if not isinstance(row, dict):
                return row
            tid = str(row.get("thread_id") or "")
            syn = synced_map.get(tid)
            if not isinstance(syn, dict):
                return row
            if syn.get("status"):
                row["status"] = syn["status"]
                if syn["status"] == "completed" and "interrupt" in row:
                    row["interrupt"] = None
            pv = syn.get("post_verdict")
            if isinstance(pv, dict) and pv.get("score") is not None:
                row["post_score"] = pv["score"]
            seo = syn.get("seo_report")
            if isinstance(seo, dict) and isinstance(seo.get("seo_score"), dict):
                row["seo_score"] = seo["seo_score"].get("total_score")
            return row

        if isinstance(runs_payload, list):
            return [_patch_row(r) for r in runs_payload]
        if isinstance(runs_payload, dict) and isinstance(runs_payload.get("runs"), list):
            patched = dict(runs_payload)
            patched["runs"] = [_patch_row(r) for r in runs_payload["runs"]]
            return patched
    except Exception:
        logger.debug("attach_release_data_to_runs skipped", exc_info=True)
    return runs_payload


def register_release_routes(
    *,
    app: FastAPI,
    orchestrator: Any,
    video_render_fn: Optional[Callable[..., Any]],
    output_dir: Path,
    load_disk_run: Callable[[str], Optional[Dict[str, Any]]],
    read_overrides: Callable[[], Dict[str, Any]],
    write_overrides: Callable[[Dict[str, Any]], None],
    normalize_cover_filename: Callable[[Optional[str]], Optional[str]],
    get_run_fn: Callable[[str], Any],
) -> None:
    out_dir = Path(output_dir)

    def _resolve_context(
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

        if requested_version is not None:
            try:
                target_ver = int(requested_version)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="Requested version must be a positive integer.") from exc
            if target_ver < 1:
                raise HTTPException(status_code=400, detail="Requested version must be a positive integer.")
        else:
            target_ver = int(
                synced.get("current_version")
                or state.get("current_version")
                or (versions[-1]["version"] if versions else 1)
            )
        selected_entry = next((v for v in versions if int(v.get("version") or 0) == target_ver), None)
        if requested_version is not None and not selected_entry:
            raise HTTPException(
                status_code=404,
                detail=f"Version v{target_ver} was not found for track '{base_slug}'.",
            )
        if not selected_entry and versions:
            selected_entry = versions[-1]
            target_ver = int(selected_entry["version"])

        artifacts = dict(state.get("artifacts") or {})
        if isinstance(synced.get("artifacts"), dict):
            artifacts.update(synced["artifacts"])
        if selected_entry:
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
                if selected_entry.get(k):
                    artifacts[k] = selected_entry[k]
            artifacts["version"] = target_ver
            artifacts["version_label"] = f"v{target_ver}"
            artifacts["base_slug"] = base_slug

        video_mp4 = str(artifacts.get("video_mp4") or "")
        has_video = bool(video_mp4 and Path(video_mp4).is_file() and Path(video_mp4).stat().st_size > 0)
        has_thumb_or_cover = bool(spec_dict.get("thumbnail_path") or spec_dict.get("cover_path"))
        post_verdict = synced.get("post_verdict") or state.get("post_verdict") or {}
        audio_score = (
            selected_entry.get("score")
            if isinstance(selected_entry, dict) and selected_entry.get("score") is not None
            else (post_verdict.get("score") if isinstance(post_verdict, dict) else None)
        )

        return {
            "state": state,
            "synced": synced,
            "spec_dict": spec_dict,
            "base_slug": base_slug,
            "versions": versions,
            "target_ver": target_ver,
            "selected_entry": selected_entry,
            "artifacts": artifacts,
            "has_video": has_video,
            "has_thumb_or_cover": has_thumb_or_cover,
            "audio_score": audio_score,
        }

    def _call_video_renderer(
        *,
        slug: str,
        mode: str,
        vertical: bool,
        fps: int,
        cover_path: Optional[str],
        duration: Optional[int],
        version: int,
        master_wav: str,
        track_dir: str,
    ) -> Dict[str, Any]:
        if not callable(video_render_fn):
            raise RuntimeError("Video renderer is not configured on this server.")

        sig = inspect.signature(video_render_fn)
        params = sig.parameters
        accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())

        kwargs: Dict[str, Any] = {
            "slug": slug,
            "mode": mode,
            "vertical": vertical,
            "fps": fps,
            "cover_path": cover_path,
            "duration": duration,
        }
        if accepts_kwargs or "version" in params:
            kwargs["version"] = version
        if accepts_kwargs or "master_wav" in params:
            kwargs["master_wav"] = master_wav
        if accepts_kwargs or "audio_path" in params:
            kwargs["audio_path"] = master_wav
        if accepts_kwargs or "output_dir" in params:
            kwargs["output_dir"] = track_dir

        return video_render_fn(**kwargs)

    @app.post("/api/runs/{thread_id}/finalize")
    def finalize_run(thread_id: str, payload: Optional[Dict[str, Any]] = None):
        body = payload or {}
        ctx = _resolve_context(
            thread_id,
            requested_version=body.get("version"),
            spec_override=body.get("spec") if isinstance(body.get("spec"), dict) else None,
        )
        spec_dict = ctx["spec_dict"]
        base_slug = ctx["base_slug"]
        target_ver = ctx["target_ver"]
        versions = ctx["versions"]
        selected_entry = ctx["selected_entry"]
        artifacts = ctx["artifacts"]

        master_wav = str(artifacts.get("master_wav") or "")
        if not master_wav or not Path(master_wav).is_file():
            flat = find_version_artifacts(out_dir / base_slug)
            if flat.get("master_wav") and Path(flat["master_wav"]).is_file():
                artifacts.update(flat)
                master_wav = flat["master_wav"]
            else:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot finalize: master WAV not found on disk for {base_slug} v{target_ver}. Render audio first.",
                )

        track_dir_str = str(
            artifacts.get("track_dir")
            or (selected_entry.get("track_dir") if selected_entry else "")
            or Path(master_wav).parent
        )
        track_dir_path = Path(track_dir_str)

        video_mode = str(body.get("video_mode") or spec_dict.get("video_mode") or "bass_quake")
        fps = int(body.get("fps") or spec_dict.get("fps") or 30)
        vertical = bool(
            body.get("vertical") if body.get("vertical") is not None else spec_dict.get("vertical", False)
        )
        duration_val = body.get("duration")
        duration = int(duration_val) if duration_val not in (None, "") else None
        cover_raw = (
            body.get("cover_path") if body.get("cover_path") is not None else spec_dict.get("cover_path")
        )
        cover_norm = normalize_cover_filename(cover_raw) if cover_raw else None
        if cover_norm:
            spec_dict["cover_path"] = cover_norm
        spec_dict["video_mode"] = video_mode
        spec_dict["fps"] = fps
        spec_dict["vertical"] = vertical

        force_video = bool(body.get("force_video", False))
        existing_video = str(artifacts.get("video_mp4") or "")
        has_existing_mp4 = bool(
            existing_video and Path(existing_video).is_file() and Path(existing_video).stat().st_size > 0
        )

        video_mp4 = existing_video
        if force_video or not has_existing_mp4:
            try:
                v_res = _call_video_renderer(
                    slug=base_slug,
                    mode=video_mode,
                    vertical=vertical,
                    fps=fps,
                    cover_path=cover_norm,
                    duration=duration,
                    version=target_ver,
                    master_wav=master_wav,
                    track_dir=track_dir_str,
                )
            except Exception as exc:
                logger.exception("Finalize video render failed for %s v%s", base_slug, target_ver)
                raise HTTPException(
                    status_code=500,
                    detail=f"Video render failed for {base_slug} v{target_ver}: {exc}",
                ) from exc

            rendered_path_raw = str((v_res or {}).get("video_mp4") or "").strip()
            if not rendered_path_raw:
                raise HTTPException(
                    status_code=500,
                    detail=f"Video render returned no video_mp4 path for {base_slug} v{target_ver}.",
                )
            rendered_p = Path(rendered_path_raw)
            if not rendered_p.is_absolute():
                cand = (out_dir.resolve().parent / rendered_p).resolve()
                rendered_p = cand if cand.is_file() else rendered_p.resolve()
            if not rendered_p.is_file() or rendered_p.stat().st_size == 0:
                raise HTTPException(
                    status_code=500,
                    detail=f"Video render did not create a valid non-empty MP4 at '{rendered_path_raw}'.",
                )
            video_mp4 = str(rendered_p)

        video_url = to_output_media_url(video_mp4, out_dir)
        artifacts["video_mp4"] = video_mp4
        artifacts["video_url"] = video_url
        if selected_entry is not None:
            selected_entry["video_mp4"] = video_mp4
            selected_entry["video_url"] = video_url

        generate_seo = bool(body.get("generate_seo", True))
        seo_by_version = dict(ctx["synced"].get("seo_by_version") or {})
        existing_seo = seo_by_version.get(str(target_ver)) or load_seo_kit_from_disk(
            out_dir, base_slug, version_dir=track_dir_path
        )

        has_thumb_or_cover = bool(spec_dict.get("thumbnail_path") or spec_dict.get("cover_path"))
        if existing_seo and existing_seo.get("title") and not body.get("force_seo"):
            seo_kit = dict(existing_seo)
            seo_kit["version"] = target_ver
            seo_kit["base_slug"] = base_slug
            seo_kit["seo_score"] = score_youtube_seo(
                seo_kit,
                trend_keywords=seo_kit.get("keywords_used"),
                has_video_mp4=True,
                has_thumbnail_or_cover=has_thumb_or_cover,
                audio_judge_score=ctx["audio_score"],
            ).model_dump(mode="json")
        elif generate_seo:
            seo_kit = generate_youtube_seo_kit(
                spec_dict,
                trend_service=getattr(orchestrator.deps, "trend_service", None),
                llm_fn=orchestrator.deps.get_llm(),
                search_query=body.get("search_query"),
                category=body.get("category"),
                version=target_ver,
                has_video_mp4=True,
                has_thumbnail_or_cover=has_thumb_or_cover,
                audio_judge_score=ctx["audio_score"],
            )
        else:
            seo_kit = existing_seo or {}

        if seo_kit:
            save_seo_kit_to_disk(out_dir, base_slug, track_dir_path, seo_kit)
            seo_by_version[str(target_ver)] = seo_kit

        store = read_overrides()
        store.setdefault("synced_by_thread", {})
        synced = dict(store["synced_by_thread"].get(thread_id) or {})
        synced.update(
            {
                "status": "completed",
                "current_version": target_ver,
                "spec": spec_dict,
                "artifacts": artifacts,
                "versions": versions,
                "seo_report": seo_kit,
                "seo_by_version": seo_by_version,
            }
        )
        store["synced_by_thread"][thread_id] = synced
        write_overrides(store)

        try:
            cat = getattr(app.state, "catalog", None)
            if cat is not None and hasattr(cat, "backfill"):
                cat.backfill(out_dir)
        except Exception:
            pass

        return get_run_fn(thread_id)

    @app.post("/api/runs/{thread_id}/seo/generate")
    def generate_run_seo(thread_id: str, payload: Optional[Dict[str, Any]] = None):
        body = payload or {}
        ctx = _resolve_context(
            thread_id,
            requested_version=body.get("version"),
            spec_override=body.get("spec") if isinstance(body.get("spec"), dict) else None,
        )
        spec_dict = ctx["spec_dict"]
        base_slug = ctx["base_slug"]
        target_ver = ctx["target_ver"]
        selected_entry = ctx["selected_entry"]
        track_dir_str = str(
            ctx["artifacts"].get("track_dir")
            or (selected_entry.get("track_dir") if selected_entry else "")
            or (out_dir / base_slug)
        )
        track_dir_path = Path(track_dir_str)

        seo_by_version = dict(ctx["synced"].get("seo_by_version") or {})
        existing_seo = seo_by_version.get(str(target_ver)) or load_seo_kit_from_disk(
            out_dir, base_slug, version_dir=track_dir_path
        )
        improve_issues = None
        if body.get("improve_existing") and existing_seo:
            score_obj = existing_seo.get("seo_score") or {}
            improve_issues = list(score_obj.get("issues") or []) + list(
                score_obj.get("recommendations") or []
            )

        seo_kit = generate_youtube_seo_kit(
            spec_dict,
            trend_service=getattr(orchestrator.deps, "trend_service", None),
            llm_fn=orchestrator.deps.get_llm(),
            search_query=body.get("search_query"),
            category=body.get("category"),
            existing_kit=existing_seo if body.get("improve_existing") else None,
            improve_issues=improve_issues,
            version=target_ver,
            has_video_mp4=ctx["has_video"],
            has_thumbnail_or_cover=ctx["has_thumb_or_cover"],
            audio_judge_score=ctx["audio_score"],
        )

        save_seo_kit_to_disk(out_dir, base_slug, track_dir_path, seo_kit)
        seo_by_version[str(target_ver)] = seo_kit

        store = read_overrides()
        store.setdefault("synced_by_thread", {})
        synced = dict(store["synced_by_thread"].get(thread_id) or {})
        synced["seo_report"] = seo_kit
        synced["seo_by_version"] = seo_by_version
        store["synced_by_thread"][thread_id] = synced
        write_overrides(store)

        return {"seo_report": seo_kit, "detail": get_run_fn(thread_id)}

    @app.get("/api/runs/{thread_id}/seo")
    def get_run_seo(thread_id: str, version: Optional[int] = None):
        ctx = _resolve_context(thread_id, requested_version=version)
        base_slug = ctx["base_slug"]
        target_ver = ctx["target_ver"]
        selected_entry = ctx["selected_entry"]
        track_dir_str = str(
            ctx["artifacts"].get("track_dir")
            or (selected_entry.get("track_dir") if selected_entry else "")
            or (out_dir / base_slug)
        )
        seo_by_version = dict(ctx["synced"].get("seo_by_version") or {})
        kit = seo_by_version.get(str(target_ver)) or load_seo_kit_from_disk(
            out_dir, base_slug, version_dir=Path(track_dir_str)
        )
        if not kit:
            raw_state_seo = ctx["state"].get("seo_report")
            kit = (
                dict(raw_state_seo)
                if isinstance(raw_state_seo, dict) and raw_state_seo.get("title")
                else None
            )

        if not kit:
            return {"version": target_ver, "base_slug": base_slug, "seo_report": None}

        kit = dict(kit)
        kit["version"] = target_ver
        kit["base_slug"] = base_slug
        kit["seo_score"] = score_youtube_seo(
            kit,
            trend_keywords=kit.get("keywords_used"),
            has_video_mp4=ctx["has_video"],
            has_thumbnail_or_cover=ctx["has_thumb_or_cover"],
            audio_judge_score=ctx["audio_score"],
        ).model_dump(mode="json")
        return {"version": target_ver, "base_slug": base_slug, "seo_report": kit}

    @app.post("/api/runs/{thread_id}/seo/save")
    def save_run_seo(thread_id: str, payload: Dict[str, Any]):
        body = payload or {}
        ctx = _resolve_context(thread_id, requested_version=body.get("version"))
        base_slug = ctx["base_slug"]
        target_ver = ctx["target_ver"]
        selected_entry = ctx["selected_entry"]
        track_dir_str = str(
            ctx["artifacts"].get("track_dir")
            or (selected_entry.get("track_dir") if selected_entry else "")
            or (out_dir / base_slug)
        )
        track_dir_path = Path(track_dir_str)

        seo_by_version = dict(ctx["synced"].get("seo_by_version") or {})
        existing = dict(
            seo_by_version.get(str(target_ver))
            or load_seo_kit_from_disk(out_dir, base_slug, version_dir=track_dir_path)
            or {}
        )

        raw_tags = body.get("tags", existing.get("tags", []))
        if isinstance(raw_tags, str):
            tags_list = [t.strip() for t in raw_tags.split(",") if t.strip()]
        else:
            tags_list = [str(t).strip() for t in (raw_tags or []) if str(t).strip()]

        raw_hashes = body.get("hashtags", existing.get("hashtags", []))
        if isinstance(raw_hashes, str):
            hashes_list = [h.strip() for h in re.split(r"[\s,]+", raw_hashes) if h.strip()]
        else:
            hashes_list = [str(h).strip() for h in (raw_hashes or []) if str(h).strip()]

        updated_kit: Dict[str, Any] = {
            "version": target_ver,
            "base_slug": base_slug,
            "search_query": str(body.get("search_query", existing.get("search_query", ""))).strip(),
            "keywords_used": list(body.get("keywords_used", existing.get("keywords_used", []))),
            "title": str(body.get("title", existing.get("title", ""))).strip(),
            "alternate_titles": list(body.get("alternate_titles", existing.get("alternate_titles", []))),
            "description": str(body.get("description", existing.get("description", ""))).strip(),
            "tags": tags_list,
            "hashtags": hashes_list,
            "chapters": list(body.get("chapters", existing.get("chapters", []))),
            "thumbnail_hook": str(body.get("thumbnail_hook", existing.get("thumbnail_hook", ""))).strip(),
            "thumbnail_badge": str(body.get("thumbnail_badge", existing.get("thumbnail_badge", ""))).strip(),
            "source": existing.get("source") or "template+search",
            "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }

        updated_kit["seo_score"] = score_youtube_seo(
            updated_kit,
            trend_keywords=updated_kit.get("keywords_used"),
            has_video_mp4=ctx["has_video"],
            has_thumbnail_or_cover=ctx["has_thumb_or_cover"],
            audio_judge_score=ctx["audio_score"],
        ).model_dump(mode="json")

        save_seo_kit_to_disk(out_dir, base_slug, track_dir_path, updated_kit)
        seo_by_version[str(target_ver)] = updated_kit

        store = read_overrides()
        store.setdefault("synced_by_thread", {})
        synced = dict(store["synced_by_thread"].get(thread_id) or {})
        synced["seo_report"] = updated_kit
        synced["seo_by_version"] = seo_by_version
        store["synced_by_thread"][thread_id] = synced
        write_overrides(store)

        return {"seo_report": updated_kit, "detail": get_run_fn(thread_id)}
