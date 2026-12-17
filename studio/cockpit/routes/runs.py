"""Run lifecycle endpoints: create, inspect, judge, resume, stream, delete."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List

from fastapi import HTTPException, Query
from fastapi.responses import StreamingResponse

from studio.cockpit.routes.release import (
    attach_release_data_to_run,
    attach_release_data_to_runs,
)
from studio.cockpit.serialization import to_json_safe
from studio.models.agent_state import TrackSpec
from studio.models.schemas_models import (
    CreateRunRequest,
    RegenerateRunRequest,
    ResumeRunRequest,
    RunDetail,
    RunSummary,
    SyncJudgeRequest,
)
from studio.orchestrator.ai_assistant import (
    build_post_render_suggestions,
)
from studio.orchestrator.quality_evaluators import evaluate_post_render
from studio.orchestrator.style_normalizer import normalize_style
from studio.utils.track_versions import (
    discover_versions,
    find_version_artifacts,
    merge_versions_list,
    next_version_number,
    normalize_cover_filename,
    strip_version_suffix,
)

logger = logging.getLogger("MFX.cockpit")


def register_run_routes(
    *,
    app,
    apply_cover_overrides,
    load_disk_run,
    manager,
    orchestrator,
    output_dir,
    read_cover_overrides,
    resolved_output,
    save_cover_override,
    write_cover_overrides,
):
    """Run lifecycle endpoints: create, inspect, judge, resume, stream, delete."""

    @app.post("/api/runs/{thread_id}/sync-judge")
    def sync_and_judge_run(thread_id: str, req: SyncJudgeRequest):

        try:
            snap = orchestrator.get_state(thread_id)
            state = dict((snap.get("values") if isinstance(snap, dict) else None) or {})
            if not state:
                state = load_disk_run(thread_id) or {}
            if not state:
                raise HTTPException(status_code=404, detail=f"Run '{thread_id}' not found.")

            spec_dict = dict(state.get("spec") or {})
            if isinstance(req.spec, dict):
                for k, v in req.spec.items():
                    if v is not None:
                        spec_dict[k] = v

            if req.cover_path is not None:
                spec_dict["cover_path"] = normalize_cover_filename(req.cover_path)
            if req.thumbnail_path is not None:
                spec_dict["thumbnail_path"] = normalize_cover_filename(req.thumbnail_path)

            mode = str(spec_dict.get("mode") or state.get("mode") or "create")
            mode = "remix" if mode == "remix" else "create"
            clean_style, extra_notes = normalize_style(spec_dict.get("style"), mode=mode)
            spec_dict["style"] = clean_style
            if extra_notes:
                p = str(spec_dict.get("prompt") or "").strip()
                if extra_notes.lower() not in p.lower():
                    spec_dict["prompt"] = f"{p}, {extra_notes}".strip(" ,")

            base_slug = strip_version_suffix(
                spec_dict.get("slug") or state.get("base_slug") or thread_id.replace("disk_", "")
            )
            spec_dict["slug"] = base_slug
            spec_dict["mode"] = mode
            spec_dict["title"] = str(spec_dict.get("title") or state.get("user_intent") or base_slug).strip()
            spec_dict["prompt"] = str(
                spec_dict.get("prompt") or state.get("user_intent") or f"{clean_style} track"
            ).strip()
            spec_dict["key"] = str(spec_dict.get("key") or "G minor").strip()
            if spec_dict.get("lang") not in ("en", "hi"):
                spec_dict["lang"] = "en"
            if spec_dict.get("voice_type") not in ("male", "female", "duet"):
                spec_dict["voice_type"] = "male"
            try:
                spec_dict["bpm"] = max(60, min(220, int(spec_dict.get("bpm") or 148)))
            except Exception:
                spec_dict["bpm"] = 148
            try:
                spec_dict["duration"] = max(30, min(300, int(spec_dict.get("duration") or 135)))
            except Exception:
                spec_dict["duration"] = 135

            discovered = discover_versions(Path(output_dir), base_slug)
            versions = merge_versions_list(state.get("versions"), discovered)

            target_ver = (
                req.version or state.get("current_version") or (versions[-1]["version"] if versions else 1)
            )
            selected_entry = next(
                (v for v in versions if int(v.get("version") or 0) == int(target_ver)), None
            )
            if not selected_entry and versions:
                selected_entry = versions[-1]
                target_ver = int(selected_entry["version"])

            artifacts = dict(state.get("artifacts") or {})
            if selected_entry:
                artifacts.update(
                    {
                        "track_dir": selected_entry.get("track_dir", artifacts.get("track_dir", "")),
                        "master_wav": selected_entry.get("master_wav") or artifacts.get("master_wav", ""),
                        "raw_wav": selected_entry.get("raw_wav") or artifacts.get("raw_wav", ""),
                        "mp3": selected_entry.get("mp3") or artifacts.get("mp3", ""),
                        "video_mp4": selected_entry.get("video_mp4") or artifacts.get("video_mp4", ""),
                        "master_url": selected_entry.get("master_url") or artifacts.get("master_url", ""),
                        "raw_url": selected_entry.get("raw_url") or artifacts.get("raw_url", ""),
                        "mp3_url": selected_entry.get("mp3_url") or artifacts.get("mp3_url", ""),
                        "video_url": selected_entry.get("video_url") or artifacts.get("video_url", ""),
                        "version": int(target_ver),
                        "version_label": f"v{int(target_ver)}",
                        "base_slug": base_slug,
                    }
                )

            master_wav = artifacts.get("master_wav")
            if not master_wav or not Path(master_wav).is_file():
                flat = find_version_artifacts(Path(output_dir) / base_slug, output_dir=Path(output_dir))
                if flat["master_wav"] and Path(flat["master_wav"]).is_file():
                    artifacts.update(flat)
                    master_wav = flat["master_wav"]
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=f"No rendered master WAV found on disk for {base_slug}/v{target_ver}. Render audio first.",
                    )

            spec_dict["version"] = int(target_ver)
            # Filter to known TrackSpec fields so extra UI keys never trigger ValidationError
            allowed_fields = set(TrackSpec.model_fields.keys())
            clean_spec_dict = {k: v for k, v in spec_dict.items() if k in allowed_fields}
            spec_obj = TrackSpec(**clean_spec_dict)

            active_llm = orchestrator.deps.get_llm()
            try:
                metrics, verdict = evaluate_post_render(
                    audio_path=Path(master_wav),
                    spec=spec_obj,
                    llm_judge=active_llm,
                    pass_threshold=orchestrator.deps.post_judge_threshold,
                )
            except Exception:
                # Fallback to deterministic DSP-only judge if active LLM fails/times out
                metrics, verdict = evaluate_post_render(
                    audio_path=Path(master_wav),
                    spec=spec_obj,
                    llm_judge=None,
                    pass_threshold=orchestrator.deps.post_judge_threshold,
                )

            try:
                raw_suggestions = build_post_render_suggestions(spec_obj, metrics, verdict, llm_fn=active_llm)
            except Exception:
                raw_suggestions = build_post_render_suggestions(spec_obj, metrics, verdict, llm_fn=None)

            # Ensure suggestions, metrics, verdict, and spec are pure JSON-serializable Python types
            suggestions = [
                s.model_dump(mode="json") if hasattr(s, "model_dump") else dict(s)
                for s in (raw_suggestions or [])
            ]
            metrics_dump = json.loads(json.dumps(metrics.model_dump(mode="json"), default=float))
            verdict_dump = json.loads(json.dumps(verdict.model_dump(mode="json"), default=str))
            spec_dump = spec_obj.model_dump(mode="json")

            if selected_entry:
                selected_entry["score"] = verdict_dump.get("score")
                selected_entry["passed"] = verdict_dump.get("passed")
                selected_entry["detected_bpm"] = metrics_dump.get("detected_bpm")
                selected_entry["rms_db"] = metrics_dump.get("rms_db")
                selected_entry["issues"] = list(verdict_dump.get("issues") or [])
                selected_entry["spec_snapshot"] = spec_dump
            else:
                versions.append(
                    {
                        "version": int(target_ver),
                        "label": f"v{int(target_ver)}",
                        "base_slug": base_slug,
                        "track_dir": artifacts.get("track_dir", ""),
                        "master_wav": master_wav,
                        "raw_wav": artifacts.get("raw_wav", ""),
                        "mp3": artifacts.get("mp3", ""),
                        "video_mp4": artifacts.get("video_mp4", ""),
                        "master_url": artifacts.get("master_url", ""),
                        "raw_url": artifacts.get("raw_url", ""),
                        "mp3_url": artifacts.get("mp3_url", ""),
                        "video_url": artifacts.get("video_url", ""),
                        "score": verdict_dump.get("score"),
                        "passed": verdict_dump.get("passed"),
                        "detected_bpm": metrics_dump.get("detected_bpm"),
                        "rms_db": metrics_dump.get("rms_db"),
                        "issues": list(verdict_dump.get("issues") or []),
                        "spec_snapshot": spec_dump,
                    }
                )

            save_cover_override(
                thread_id=thread_id,
                slug=base_slug,
                cover_path=spec_obj.cover_path,
                thumbnail_path=spec_obj.thumbnail_path,
                update_cover=(req.cover_path is not None or bool(spec_obj.cover_path)),
                update_thumbnail=(req.thumbnail_path is not None or bool(spec_obj.thumbnail_path)),
            )
            store = read_cover_overrides()
            store["synced_by_thread"][thread_id] = {
                "current_version": int(target_ver),
                "spec": spec_dump,
                "artifacts": artifacts,
                "versions": versions,
                "audio_metrics": metrics_dump,
                "post_verdict": verdict_dump,
                "post_suggestions": suggestions,
            }
            write_cover_overrides(store)

            return get_run(thread_id)
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("sync_and_judge_run failed for thread_id=%s", thread_id)
            raise HTTPException(
                status_code=500,
                detail=f"sync-judge failed: {type(exc).__name__}: {exc}",
            ) from exc

    def _collect_runs():
        summaries: List[RunSummary] = []
        seen_slugs = set()

        for tid in orchestrator.list_threads():
            snap = orchestrator.get_state(tid)
            vals = snap.get("values") or {}
            spec = vals.get("spec") or {}
            pre = vals.get("pre_verdict") or {}
            post = vals.get("post_verdict") or {}
            slug = spec.get("slug")
            if slug:
                seen_slugs.add(slug)

            summaries.append(
                RunSummary(
                    thread_id=tid,
                    parent_thread_id=vals.get("parent_thread_id"),
                    slug=slug,
                    title=spec.get("title") or vals.get("user_intent"),
                    mode=spec.get("mode") or vals.get("mode"),
                    status=("awaiting_hitl" if snap["interrupts"] else vals.get("status", "unknown")),
                    is_running=manager.is_running(tid),
                    awaiting_hitl=bool(snap["interrupts"]),
                    pre_score=pre.get("score"),
                    post_score=post.get("score"),
                )
            )

        if resolved_output.exists():
            for track_json in sorted(resolved_output.glob("*/track.json"), reverse=True):
                try:
                    data = json.loads(track_json.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                slug = (data.get("spec") or {}).get("slug") or track_json.parent.name
                if slug in seen_slugs:
                    continue
                summaries.append(
                    RunSummary(
                        thread_id=data.get("thread_id") or f"disk_{slug}",
                        parent_thread_id=data.get("parent_thread_id"),
                        slug=slug,
                        title=(data.get("spec") or {}).get("title") or slug,
                        mode=(data.get("spec") or {}).get("mode") or "create",
                        status=data.get("status", "completed"),
                        is_running=False,
                        awaiting_hitl=False,
                        pre_score=(data.get("pre_verdict") or {}).get("score"),
                        post_score=(data.get("post_verdict") or {}).get("score"),
                    )
                )

        return summaries

    @app.get("/api/runs")
    def list_runs():
        return attach_release_data_to_runs(
            _collect_runs(),
            read_overrides=read_cover_overrides,
        )

    @app.post("/api/runs", response_model=RunDetail)
    def create_run(
        req: CreateRunRequest,
        wait: bool = Query(
            default=False,
            description="Wait for graph pause/completion before returning",
        ),
    ):
        tid = manager.start(req, wait=wait)
        return get_run(tid)

    def _load_run_detail(thread_id: str):
        def _inner():
            snap = orchestrator.get_state(thread_id)
            vals = snap.get("values") or {}
            running = manager.is_running(thread_id)
            err = manager.get_error(thread_id)
            events = manager.get_events(thread_id)

            if not vals and not running and not events and not err:
                disk_state = load_disk_run(thread_id)
                if disk_state is None:
                    raise HTTPException(status_code=404, detail=f"Run '{thread_id}' not found.")
                return RunDetail(
                    thread_id=thread_id,
                    status=disk_state.get("status", "completed"),
                    is_running=False,
                    next_nodes=[],
                    interrupts=[],
                    state=to_json_safe(disk_state),
                    stream_events=[],
                    error=None,
                )

            status = (
                "error"
                if err
                else (
                    "awaiting_hitl"
                    if snap["interrupts"]
                    else vals.get("status", "running" if running else "unknown")
                )
            )
            return RunDetail(
                thread_id=thread_id,
                status=status,
                is_running=running,
                next_nodes=snap.get("next") or [],
                interrupts=to_json_safe(snap.get("interrupts") or []),
                state=to_json_safe(vals),
                stream_events=events,
                error=err,
            )

        return apply_cover_overrides(thread_id, _inner())

    @app.get("/api/runs/{thread_id}")
    def get_run(thread_id: str):
        return attach_release_data_to_run(
            _load_run_detail(thread_id=thread_id),
            output_dir=Path(output_dir),
            read_overrides=read_cover_overrides,
            thread_id=thread_id,
        )

    @app.post("/api/runs/{thread_id}/regenerate")
    def regenerate_run(
        thread_id: str,
        req: RegenerateRunRequest,
        wait: bool = Query(default=False, description="Wait for regenerated run pause/completion"),
    ):
        snap = orchestrator.get_state(thread_id)
        source_state = dict((snap.get("values") if isinstance(snap, dict) else None) or {})
        if not source_state:
            source_state = load_disk_run(thread_id) or {}
        if not source_state:
            raise HTTPException(status_code=404, detail=f"Source run '{thread_id}' not found.")

        existing_spec = dict(source_state.get("spec") or {})
        has_existing_spec = bool(existing_spec)
        intent = (
            req.user_intent or source_state.get("user_intent") or existing_spec.get("title") or ""
        ).strip()
        if len(intent) < 2:
            intent = thread_id.replace("disk_", "").replace("_", " ").strip() or "momentum track"

        trend_brief = source_state.get("trend_brief") or {}
        mode = existing_spec.get("mode") or source_state.get("mode") or "create"
        input_audio_path = existing_spec.get("input_audio_path") or source_state.get("input_audio_path")

        source_spec = dict(existing_spec)
        explicit_edits: Dict[str, Any] = {}
        if req.spec:
            for k, v in req.spec.items():
                if v is None:
                    continue
                if isinstance(v, str):
                    if has_existing_spec and k in {"voice", "lyrics_text", "cover_path", "thumbnail_path"}:
                        source_spec[k] = v
                    elif v.strip():
                        source_spec[k] = v
                        explicit_edits[k] = v
                else:
                    source_spec[k] = v
                    explicit_edits[k] = v

        # Keep cover_path & thumbnail_path from overrides if not supplied in req.spec
        ov_store = read_cover_overrides()
        raw_slug = (
            source_spec.get("slug")
            or source_state.get("base_slug")
            or re.sub(r"[^a-z0-9]+", "_", intent.lower()).strip("_")[:48]
            or "mfx_track"
        )
        base_slug = strip_version_suffix(raw_slug)

        if not source_spec.get("cover_path"):
            source_spec["cover_path"] = (
                ov_store["by_thread"].get(thread_id) or ov_store["by_slug"].get(base_slug) or None
            )
        else:
            source_spec["cover_path"] = normalize_cover_filename(source_spec["cover_path"])

        if not source_spec.get("thumbnail_path"):
            source_spec["thumbnail_path"] = (
                ov_store["thumb_by_thread"].get(thread_id) or ov_store["thumb_by_slug"].get(base_slug) or None
            )
        else:
            source_spec["thumbnail_path"] = normalize_cover_filename(source_spec["thumbnail_path"])

        existing_versions = merge_versions_list(
            source_state.get("versions"),
            discover_versions(Path(output_dir), base_slug),
        )
        next_ver = (
            next_version_number(Path(output_dir), base_slug, existing_versions)
            if req.new_version
            else max(
                1,
                int(
                    source_state.get("current_version")
                    or (existing_versions[-1]["version"] if existing_versions else 1)
                ),
            )
        )

        # Stay on the SAME thread_id by default so Run & History never creates duplicate threads
        target_tid = req.thread_id or (thread_id if req.same_thread else None)

        # Clear stale synced overlay for this thread since a new version is rendering
        if target_tid and target_tid in ov_store["synced_by_thread"]:
            ov_store["synced_by_thread"].pop(target_tid, None)
            write_cover_overrides(ov_store)

        if not has_existing_spec and req.scope in {"full", "spec_only"}:
            has_meaningful_override = any(
                explicit_edits.get(k)
                for k in ("title", "style", "prompt", "voice", "lyrics_text", "cover_path", "thumbnail_path")
            )
            create_req = CreateRunRequest(
                user_intent=intent,
                mode="remix" if mode == "remix" else "create",
                reference_query=req.reference_query or source_state.get("reference_query"),
                input_audio_path=input_audio_path,
                auto_approve=req.auto_approve,
                pause_after_render=req.pause_after_render,
                thread_id=target_tid,
                parent_thread_id=None if target_tid == thread_id else thread_id,
                regen_scope=req.scope,
                regen_instruction=req.instruction,
                trend_brief=trend_brief if (req.scope == "spec_only" and trend_brief.get("query")) else None,
                initial_spec=explicit_edits if has_meaningful_override else None,
                base_slug=base_slug,
                current_version=next_ver,
                versions=existing_versions,
            )
            new_tid = manager.start(create_req, wait=wait)
            return get_run(new_tid)

        if not has_existing_spec and req.scope == "audio_only":
            if not (
                str(source_spec.get("title") or "").strip()
                and str(source_spec.get("style") or "").strip()
                and str(source_spec.get("prompt") or "").strip()
            ):
                raise HTTPException(
                    status_code=400,
                    detail="Cannot run audio_only regeneration on a failed run with no drafted spec unless title, style, and prompt are provided. Use Full Re-Generate or Spec Re-Generate first.",
                )

        source_spec["mode"] = "remix" if mode == "remix" else "create"
        source_spec["slug"] = base_slug
        source_spec["version"] = next_ver
        source_spec.setdefault("title", intent[:80])
        source_spec.setdefault("bpm", 148)
        source_spec.setdefault("key", "Eb minor")
        source_spec.setdefault("prompt", intent)

        clean_style, extra_style_notes = normalize_style(source_spec.get("style"), mode=source_spec["mode"])
        source_spec["style"] = clean_style
        if extra_style_notes:
            p = str(source_spec.get("prompt") or "").strip()
            if extra_style_notes.lower() not in p.lower():
                source_spec["prompt"] = f"{p}, {extra_style_notes}".strip(" ,")

        try:
            validated_spec = TrackSpec(**source_spec).model_dump()
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid regenerated TrackSpec: {exc}") from exc

        save_cover_override(
            thread_id=target_tid or thread_id,
            slug=base_slug,
            cover_path=validated_spec.get("cover_path"),
            thumbnail_path=validated_spec.get("thumbnail_path"),
            update_cover=True,
            update_thumbnail=True,
        )

        create_req = CreateRunRequest(
            user_intent=intent,
            mode=validated_spec["mode"],
            reference_query=req.reference_query or source_state.get("reference_query") or intent,
            input_audio_path=validated_spec.get("input_audio_path") or input_audio_path,
            auto_approve=req.auto_approve,
            pause_after_render=req.pause_after_render,
            thread_id=target_tid,
            parent_thread_id=None if target_tid == thread_id else thread_id,
            regen_scope=req.scope,
            regen_instruction=req.instruction,
            trend_brief=trend_brief
            if (req.scope in {"spec_only", "audio_only"} and trend_brief.get("query"))
            else None,
            initial_spec=validated_spec,
            base_slug=base_slug,
            current_version=next_ver,
            versions=existing_versions,
        )
        new_tid = manager.start(create_req, wait=wait)
        return get_run(new_tid)

    @app.post("/api/runs/{thread_id}/resume", response_model=RunDetail)
    def resume_run(
        thread_id: str,
        req: ResumeRunRequest,
        wait: bool = Query(default=False, description="Wait for resumed run to finish before returning"),
    ):
        decision: Dict[str, Any] = {"action": req.action}
        if req.spec is not None:
            decision["spec"] = req.spec
        try:
            manager.resume(thread_id, decision, wait=wait)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return get_run(thread_id)

    @app.get("/api/runs/{thread_id}/stream")
    async def stream_run(thread_id: str):
        async def event_generator():
            cursor = 0
            terminal_types = {"awaiting_hitl", "run_finished", "run_error"}
            while True:
                batch = await asyncio.to_thread(manager.wait_for_next_event, thread_id, cursor, 0.5)
                if batch:
                    for evt in batch:
                        cursor += 1
                        yield f"event: {evt['type']}\ndata: {json.dumps(evt, ensure_ascii=False)}\n\n"
                        if evt["type"] in terminal_types and not manager.is_running(thread_id):
                            return
                else:
                    if not manager.is_running(thread_id):
                        snap = orchestrator.get_state(thread_id)
                        final_evt = {
                            "type": "snapshot",
                            "thread_id": thread_id,
                            "status": (
                                "awaiting_hitl"
                                if snap["interrupts"]
                                else snap["values"].get("status", "idle")
                            ),
                        }
                        yield f"event: snapshot\ndata: {json.dumps(final_evt, ensure_ascii=False)}\n\n"
                        return
                    yield ": keep-alive\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    @app.delete("/api/runs/{thread_id}")
    def delete_run(
        thread_id: str,
        delete_dir: bool = Query(default=False, description="Also remove output/<slug> directory from disk"),
    ):
        if manager.is_running(thread_id):
            raise HTTPException(status_code=409, detail=f"Run '{thread_id}' is currently running.")

        snap = orchestrator.get_state(thread_id)
        vals = snap.get("values") or {}
        spec = vals.get("spec") or {}
        slug = spec.get("slug") or (thread_id[5:] if thread_id.startswith("disk_") else None)

        disk_state = load_disk_run(thread_id) if not vals else None
        if not slug and disk_state:
            slug = (disk_state.get("spec") or {}).get("slug")

        checkpoint_removed = orchestrator.delete_thread(thread_id)

        dir_removed = False
        if delete_dir and slug:
            safe_slug = Path(slug).name
            if safe_slug == slug and safe_slug not in {"", ".", ".."}:
                track_dir = (resolved_output / safe_slug).resolve()
                if (
                    track_dir.is_relative_to(resolved_output)
                    and track_dir != resolved_output
                    and track_dir.exists()
                ):
                    shutil.rmtree(track_dir)
                    dir_removed = True

        catalog_removed = False
        if slug and hasattr(app.state, "catalog") and app.state.catalog is not None:
            catalog_removed = app.state.catalog.delete_track(slug)

        with manager._lock:
            manager._events.pop(thread_id, None)
            manager._errors.pop(thread_id, None)
            manager._running.pop(thread_id, None)

        if not checkpoint_removed and not disk_state and not dir_removed and not catalog_removed:
            raise HTTPException(status_code=404, detail=f"Run '{thread_id}' not found.")

        return {
            "deleted": True,
            "thread_id": thread_id,
            "slug": slug,
            "checkpoint_removed": checkpoint_removed,
            "catalog_removed": catalog_removed,
            "dir_removed": dir_removed,
        }

    return get_run
