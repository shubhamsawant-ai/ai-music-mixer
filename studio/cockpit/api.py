from __future__ import annotations
from studio.cockpit.fx_routes import register_fx_routes
from studio.cockpit.session_routes import register_session_v2_routes
from studio.cockpit.permanent_delete_routes import register_permanent_delete_routes
from studio.cockpit.mashup_and_registry_routes import (
    enrich_studio_options,
    register_registry_and_mashup_routes,
)
from studio.cockpit.metadata_routes import register_metadata_routes
from studio.cockpit.seo_finalize_routes import (
    hydrate_run_seo_and_finalize,
    hydrate_runs_list,
    register_seo_and_finalize_routes,
)

import asyncio
import base64
import inspect
import json
import logging
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi.middleware.cors import CORSMiddleware
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import ValidationError

from studio.cockpit.schemas import (
    AssistJudgeFixRequest,
    AssistLyricsRequest,
    AssistSpecRequest,
    CoverUploadRequest,
    GenerateThumbnailRequest,
    SyncJudgeRequest,
    UpdateCoverRequest,
    CreateRunRequest,
    RegenerateRunRequest,
    RenderVideoRequest,
    ResumeRunRequest,
    RunDetail,
    RunSummary,
    SelectLLMRequest,
)
from studio.config import settings as studio_settings
from studio.config.settings import VALID_VIDEO_MODES
from studio.models.agent_state import MusicState, TrackSpec
from studio.orchestrator.evaluators import evaluate_post_render
from studio.orchestrator.assist import (
    _slugify,
    LLMNotConfiguredError,
    suggest_judge_fixes_and_build_plan,
    build_post_render_suggestions,
    suggest_lyrics,
    suggest_spec_from_mood,
)
from studio.orchestrator.graph import MusicOrchestrator
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.nodes import OrchestratorDeps
from studio.orchestrator.studio_adapter import StudioAdapter
from studio.orchestrator.category_blueprints import (
    build_script_template_from_steps,
    get_category_blueprint,
    list_categories,
)
from studio.orchestrator.style_utils import get_valid_styles, normalize_style
from studio.orchestrator.version_utils import (
    discover_all_library_tracks,
    discover_versions,
    to_output_media_url,
    version_folder_name,
    find_version_artifacts,
    merge_versions_list,
    next_version_number,
    normalize_cover_filename,
    resolve_cover_file,
    strip_version_suffix,
)
from studio.services.thumbnail_service import generate_youtube_thumbnail
from studio.services.catalog_service import CatalogService
from studio.services.trend_service import TrendResearchService

logger = logging.getLogger("MFX.cockpit")

VideoRenderFn = Callable[[str, str, bool, int, Optional[str]], Dict[str, Any]]

DEFAULT_STYLE_PRESETS: List[str] = [
    "shamanic_psy_mantra",
    "drift_phonk_aggressive",
    "brazilian_phonk_slowed",
    "desi_bass_trap",
    "desi_dj_club",
    "deep_house",
    "uplifting_trance",
    "garrix_trance",
    "psytrance_drive",
    "melodic_techno",
    "acoustic",
    "lofi",
    "cinematic",
    "garrix_trance",
    "motivational_anthem",
    "workout_hype",
    "desi_trance",
    "night_drive_synth",
    "hardstyle_gym",
    "desi_trap_bass",
    "afro_house",
    "liquid_dnb",
    "cyberpunk_midtempo",
    "hard_techno",
    "sufi_ambient_chill",
]

MUSICAL_KEYS: List[str] = [
    "C minor",
    "C# minor",
    "D minor",
    "Eb minor",
    "E minor",
    "F minor",
    "F# minor",
    "G minor",
    "Ab minor",
    "A minor",
    "Bb minor",
    "B minor",
    "C major",
    "D major",
    "E major",
    "F major",
    "G major",
    "A major",
]


def _discover_style_presets() -> List[str]:
    """Reads style preset names dynamically from studio.config.settings with safe fallbacks."""
    found: List[str] = []
    for attr in (
        "STYLE_PRESETS",
        "CREATE_PRESETS",
        "REMIX_PRESETS",
        "PRESETS",
        "VALID_STYLES",
    ):
        val = getattr(studio_settings, attr, None)
        if isinstance(val, dict):
            found.extend(str(k) for k in val.keys())
        elif isinstance(val, (list, tuple, set)):
            found.extend(str(k) for k in val)
    merged: List[str] = []
    for item in [*found, *DEFAULT_STYLE_PRESETS]:
        if item and item not in merged:
            merged.append(item)
    return merged


def _json_safe(obj: Any) -> Any:
    """Recursively converts LangGraph Interrupt/Path/Pydantic objects to plain JSON types."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "model_dump"):
        return _json_safe(obj.model_dump())
    if hasattr(obj, "value") and not isinstance(obj, dict):
        return _json_safe(getattr(obj, "value"))
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(v) for v in obj]
    return str(obj)


class RunManager:
    """
    Serializes heavy music orchestration runs (max_workers=1) and fans out
    real-time LangGraph node updates to SSE listeners.
    """

    def __init__(
        self,
        orchestrator: MusicOrchestrator,
        on_run_complete: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.on_run_complete = on_run_complete
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="mfx-orch"
        )
        self._lock = threading.Lock()
        self._running: Dict[str, bool] = {}
        self._errors: Dict[str, str] = {}
        self._events: Dict[str, List[Dict[str, Any]]] = {}
        self._conds: Dict[str, threading.Condition] = {}

    def _get_cond(self, thread_id: str) -> threading.Condition:
        with self._lock:
            cond = self._conds.get(thread_id)
            if cond is None:
                cond = threading.Condition(self._lock)
                self._conds[thread_id] = cond
            return cond

    def _emit(self, thread_id: str, event_type: str, payload: Dict[str, Any]) -> None:
        cond = self._get_cond(thread_id)
        evt = {
            "ts": round(time.time(), 3),
            "thread_id": thread_id,
            "type": event_type,
            "data": _json_safe(payload),
        }
        with cond:
            self._events.setdefault(thread_id, []).append(evt)
            cond.notify_all()

    def _execute_stream(self, thread_id: str, graph_input: Any) -> None:
        cfg = self.orchestrator._config(thread_id)
        try:
            self._emit(thread_id, "run_started", {"thread_id": thread_id})
            for chunk in self.orchestrator.graph.stream(
                graph_input, config=cfg, stream_mode="updates"
            ):
                if isinstance(chunk, dict) and "__interrupt__" in chunk:
                    self._emit(
                        thread_id,
                        "paused_hitl",
                        {"interrupts": _json_safe(chunk["__interrupt__"])},
                    )
                elif isinstance(chunk, dict):
                    for node_name, update in chunk.items():
                        self._emit(
                            thread_id,
                            "node_update",
                            {"node": node_name, "update": _json_safe(update)},
                        )

            snap = self.orchestrator.get_state(thread_id)
            if snap["interrupts"]:
                self._emit(
                    thread_id, "awaiting_hitl", {"interrupts": snap["interrupts"]}
                )
            else:
                final_status = snap["values"].get("status", "completed")
                if self.on_run_complete and final_status == "completed":
                    try:
                        self.on_run_complete(snap["values"])
                    except Exception:
                        logger.exception(
                            "Catalog sync failed for thread '%s'", thread_id
                        )
                self._emit(thread_id, "run_finished", {"status": final_status})
        except Exception as exc:
            logger.exception("Run '%s' failed", thread_id)
            with self._lock:
                self._errors[thread_id] = str(exc)
            self._emit(thread_id, "run_error", {"error": str(exc)})
        finally:
            cond = self._get_cond(thread_id)
            with cond:
                self._running[thread_id] = False
                cond.notify_all()

    def start(self, req: CreateRunRequest, wait: bool = False) -> str:
        tid = req.thread_id or f"run_{uuid.uuid4().hex[:10]}"
        initial_state: MusicState = {
            "thread_id": tid,
            "parent_thread_id": req.parent_thread_id,
            "regen_scope": req.regen_scope,
            "regen_instruction": req.regen_instruction,
            "user_intent": req.user_intent,
            "reference_query": req.reference_query or req.user_intent,
            "mode": req.mode,
            "input_audio_path": req.input_audio_path,
            "auto_approve": req.auto_approve,
            "pause_after_render": req.pause_after_render,
            "spec_retries": 0,
            "audio_retries": 0,
            "events": [],
            "status": "queued",
        }
        if req.trend_brief:
            initial_state["trend_brief"] = req.trend_brief
        if req.initial_spec:
            initial_state["spec"] = req.initial_spec

        with self._lock:
            self._running[tid] = True
            self._errors.pop(tid, None)
            self._events[tid] = []

        future = self._executor.submit(self._execute_stream, tid, initial_state)
        if wait:
            future.result()
        return tid

    def resume(
        self, thread_id: str, decision: Dict[str, Any], wait: bool = False
    ) -> None:
        snap = self.orchestrator.get_state(thread_id)
        if not snap["values"] and not snap["interrupts"]:
            raise KeyError(f"Unknown thread_id: {thread_id}")

        with self._lock:
            if self._running.get(thread_id):
                raise RuntimeError(f"Thread '{thread_id}' is already running.")
            self._running[thread_id] = True
            self._errors.pop(thread_id, None)

        future = self._executor.submit(
            self._execute_stream, thread_id, Command(resume=decision)
        )
        if wait:
            future.result()

    def is_running(self, thread_id: str) -> bool:
        with self._lock:
            return bool(self._running.get(thread_id, False))

    def get_error(self, thread_id: str) -> Optional[str]:
        with self._lock:
            return self._errors.get(thread_id)

    def get_events(self, thread_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._events.get(thread_id, []))

    def wait_for_next_event(
        self, thread_id: str, cursor: int, timeout: float = 1.0
    ) -> List[Dict[str, Any]]:
        cond = self._get_cond(thread_id)
        with cond:
            events = self._events.get(thread_id, [])
            if len(events) > cursor:
                return list(events[cursor:])
            if not self._running.get(thread_id, False):
                return []
            cond.wait(timeout=timeout)
            events = self._events.get(thread_id, [])
            return list(events[cursor:])

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False)


def _probe_acestep(url: str, timeout: float = 0.8) -> bool:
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


def create_app(
    orchestrator: Optional[MusicOrchestrator] = None,
    video_render_fn: Optional[VideoRenderFn] = None,
    output_dir: Path = Path("output"),
    cover_dir: Path = Path("cover_image"),
    static_dir: Path = Path(__file__).resolve().parent / "static",
    acestep_url: str = "http://127.0.0.1:8001",
) -> FastAPI:
    """FastAPI application factory for the MFX Release & Judge Cockpit."""
    adapter = StudioAdapter(output_dir=output_dir)

    if orchestrator is None:
        llm_router = RuntimeLLMRouter(auto_detect=True)
        deps = OrchestratorDeps(
            trend_service=TrendResearchService(llm_fn=llm_router),
            llm_router=llm_router,
            render_audio_fn=adapter.render_audio,
            finalize_fn=adapter.finalize_release,
            valid_styles=get_valid_styles(),
            output_dir=output_dir,
        )
        orchestrator = MusicOrchestrator(deps=deps)
    else:
        if orchestrator.deps.llm_router is not None:
            llm_router = orchestrator.deps.llm_router
        else:
            llm_router = RuntimeLLMRouter(
                settings_path=orchestrator.db_path.parent / "llm_settings.json",
                static_llm_fn=orchestrator.deps.llm_fn,
                auto_detect=False,
            )
            orchestrator.deps.llm_router = llm_router
            if orchestrator.deps.trend_service.llm_fn is None:
                orchestrator.deps.trend_service.llm_fn = llm_router

    render_video_callable: VideoRenderFn = video_render_fn or adapter.render_video
    catalog = CatalogService(
        db_path=orchestrator.db_path.parent / "studio_catalog.sqlite"
    )
    catalog.backfill_from_output_dir(Path(output_dir).resolve())
    manager = RunManager(orchestrator, on_run_complete=catalog.upsert_track_from_state)
    resolved_output = Path(output_dir).resolve()
    resolved_covers = Path(cover_dir).resolve()
    _raw_static = Path(static_dir) if static_dir is not None else (Path(__file__).resolve().parent / "static")
    if _raw_static.is_absolute():
        resolved_static = _raw_static.resolve()
    elif (_raw_static / "index.html").is_file():
        resolved_static = _raw_static.resolve()
    elif (Path(__file__).resolve().parents[2] / _raw_static / "index.html").is_file():
        resolved_static = (Path(__file__).resolve().parents[2] / _raw_static).resolve()
    elif (Path(__file__).resolve().parent / "static" / "index.html").is_file():
        resolved_static = (Path(__file__).resolve().parent / "static").resolve()
    else:
        resolved_static = _raw_static.resolve()

    app = FastAPI(title="MFX Studio Cockpit", version="0.6.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.orchestrator = orchestrator
    app.state.run_manager = manager
    app.state.catalog = catalog
    app.state.llm_router = llm_router

    if resolved_static.exists():
        app.mount("/static", StaticFiles(directory=str(resolved_static)), name="static")

    def _load_disk_run(thread_id: str) -> Optional[Dict[str, Any]]:
        slug = thread_id[5:] if thread_id.startswith("disk_") else thread_id
        if not slug or "/" in slug or "\\" in slug:
            return None
        track_dir = (resolved_output / slug).resolve()
        if not track_dir.is_relative_to(resolved_output) or not track_dir.is_dir():
            return None

        track_json = track_dir / "track.json"
        if not track_json.is_file():
            nested = sorted(
                track_dir.glob("*/track.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if nested:
                track_json = nested[0]

        data: Dict[str, Any] = {}
        if track_json.is_file():
            try:
                data = json.loads(track_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
        elif (track_dir / "session.json").is_file():
            try:
                sdata = json.loads((track_dir / "session.json").read_text(encoding="utf-8"))
                sspec = sdata.get("spec") if isinstance(sdata, dict) else {}
                if isinstance(sspec, dict):
                    data = {
                        "title": sspec.get("title") or slug.replace("_", " ").title(),
                        "spec": {
                            "slug": slug,
                            "title": sspec.get("title") or slug.replace("_", " ").title(),
                            "mode": "remix" if sspec.get("workflow_intent") == "remix" else "create",
                            "style": sspec.get("style") or "shamanic_psy_mantra",
                            "bpm": int(round(float(sspec.get("master_bpm") or 148))),
                            "duration": int(sspec.get("target_duration_sec") or 180),
                            "key": sspec.get("master_key") or "Eb minor",
                            "target_lufs": float(sspec.get("target_lufs") or -10.0),
                            "lang": sspec.get("language") or "en",
                            "voice_type": "male" if sspec.get("voice_type") == "instrumental" else (sspec.get("voice_type") or "female"),
                            "voice_description": sspec.get("voice_description") or "",
                            "prompt": sspec.get("music_prompt") or "",
                            "lyrics_text": sspec.get("lyrics_text") or "",
                            "video_mode": sspec.get("video_mode") or "psy_vortex",
                        },
                        "artifacts": dict(sdata.get("artifacts") or {}),
                        "status": sdata.get("gate_stage") or "approved",
                    }
            except (OSError, json.JSONDecodeError):
                data = {}
        else:
            has_media = any(track_dir.rglob("*.wav")) or any(track_dir.rglob("*.mp3")) or any(track_dir.rglob("*.mp4"))
            if not has_media:
                return None

        spec = dict(data.get("spec") or {})
        spec.setdefault("slug", slug)
        spec.setdefault("title", data.get("title") or slug.replace("_", " ").title())
        spec.setdefault("mode", data.get("mode") or "create")
        spec.setdefault("style", data.get("style") or "shamanic_psy_mantra")
        spec.setdefault("bpm", data.get("bpm") or 148)
        spec.setdefault("key", data.get("key") or "Eb minor")
        for key in (
            "lang",
            "voice_type",
            "voice",
            "prompt",
            "lyrics_text",
            "video_mode",
            "target_lufs",
        ):
            if key in data and key not in spec:
                spec[key] = data[key]

        artifacts = dict(data.get("artifacts") or {})
        master_wav = track_dir / f"{slug}_master.wav"
        raw_wav = track_dir / f"{slug}_raw.wav"
        mp3_file = track_dir / f"{slug}.mp3"
        mp4_files = sorted(
            track_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True
        )

        if not artifacts.get("master_wav") and master_wav.is_file():
            artifacts["master_wav"] = str(master_wav)
        if not artifacts.get("raw_wav") and raw_wav.is_file():
            artifacts["raw_wav"] = str(raw_wav)
        if not artifacts.get("mp3") and mp3_file.is_file():
            artifacts["mp3"] = str(mp3_file)
        if not artifacts.get("video_mp4") and mp4_files:
            artifacts["video_mp4"] = str(mp4_files[0])
        artifacts.setdefault("track_json", str(track_json))

        return {
            "thread_id": thread_id,
            "parent_thread_id": data.get("parent_thread_id"),
            "user_intent": data.get("user_intent") or spec["title"],
            "mode": spec["mode"],
            "trend_brief": data.get("trend_brief") or {},
            "spec": spec,
            "pre_verdict": data.get("pre_verdict") or {},
            "audio_metrics": data.get("audio_metrics") or {},
            "post_verdict": data.get("post_verdict") or {},
            "post_suggestions": data.get("post_suggestions") or [],
            "spec_retries": data.get("spec_retries", 0),
            "audio_retries": data.get("audio_retries", 0),
            "artifacts": artifacts,
            "seo_report": data.get("seo_report") or {},
            "events": data.get("events") or [],
            "status": data.get("status", "completed"),
        }

    def _next_version_slug(base_slug: str) -> str:
        clean_base = re.sub(r"_v\d+$", "", base_slug.strip()) or "mfx_track"
        used_slugs = set()
        for tid in orchestrator.list_threads():
            snap = orchestrator.get_state(tid)
            s = ((snap.get("values") or {}).get("spec") or {}).get("slug")
            if s:
                used_slugs.add(s)
        if resolved_output.exists():
            for p in resolved_output.iterdir():
                if p.is_dir():
                    used_slugs.add(p.name)

        version = 2
        while f"{clean_base}_v{version}" in used_slugs:
            version += 1
        return f"{clean_base}_v{version}"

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
            "<h1>MFX Studio Cockpit API</h1>"
            "<p>Backend is live. Visit <a href='/docs'>/docs</a>.</p>"
        )

    @app.get("/api/health")
    def health():
        llm_info = llm_router.get_info()
        return {
            "status": "ok",
            "acestep_url": acestep_url,
            "acestep_reachable": _probe_acestep(acestep_url),
            "llm_provider": llm_info.get("provider", "none"),
            "llm_model": llm_info.get("model", ""),
            "valid_video_modes": list(VALID_VIDEO_MODES),
            "tracked_threads": len(orchestrator.list_threads()),
        }

    def _cover_overrides_file() -> Path:
        p = Path(output_dir).resolve() / ".cover_overrides.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _read_cover_overrides() -> Dict[str, Any]:
        fp = _cover_overrides_file()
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

    def _write_cover_overrides(store: Dict[str, Any]) -> None:
        _cover_overrides_file().write_text(
            json.dumps(store, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _save_cover_override(
        *,
        thread_id: Optional[str] = None,
        slug: Optional[str] = None,
        cover_path: Optional[str] = None,
        thumbnail_path: Optional[str] = None,
        update_cover: bool = True,
        update_thumbnail: bool = False,
    ) -> Dict[str, Optional[str]]:
        base_slug = strip_version_suffix(slug) if slug else None
        store = _read_cover_overrides()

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

        _write_cover_overrides(store)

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
                            meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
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

    def _hydrate_cover_for_detail(thread_id: str, detail: Any) -> Any:
        store = _read_cover_overrides()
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
                    cur_entry = next((v for v in merged_vers if int(v.get("version") or 0) == cur_v), merged_vers[-1])
                    arts = dict(state.get("artifacts") or {})
                    for k in ("track_dir", "master_wav", "raw_wav", "mp3", "video_mp4", "master_url", "raw_url", "mp3_url", "video_url"):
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
        saved = _save_cover_override(
            thread_id=thread_id,
            slug=slug,
            cover_path=req.cover_path,
            thumbnail_path=req.thumbnail_path,
            update_cover=("cover_path" in fields_set or not fields_set),
            update_thumbnail=("thumbnail_path" in fields_set),
        )
        return {"thread_id": thread_id, "slug": slug, **saved}


    @app.post("/api/runs/{thread_id}/sync-judge")
    def sync_and_judge_run(thread_id: str, req: SyncJudgeRequest):
        import traceback

        try:
            snap = orchestrator.get_state(thread_id)
            state = dict((snap.get("values") if isinstance(snap, dict) else None) or {})
            if not state:
                state = _load_disk_run(thread_id) or {}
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
            spec_dict["prompt"] = str(spec_dict.get("prompt") or state.get("user_intent") or f"{clean_style} track").strip()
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

            target_ver = req.version or state.get("current_version") or (versions[-1]["version"] if versions else 1)
            selected_entry = next((v for v in versions if int(v.get("version") or 0) == int(target_ver)), None)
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

            _save_cover_override(
                thread_id=thread_id,
                slug=base_slug,
                cover_path=spec_obj.cover_path,
                thumbnail_path=spec_obj.thumbnail_path,
                update_cover=(req.cover_path is not None or bool(spec_obj.cover_path)),
                update_thumbnail=(req.thumbnail_path is not None or bool(spec_obj.thumbnail_path)),
            )
            store = _read_cover_overrides()
            store["synced_by_thread"][thread_id] = {
                "current_version": int(target_ver),
                "spec": spec_dump,
                "artifacts": artifacts,
                "versions": versions,
                "audio_metrics": metrics_dump,
                "post_verdict": verdict_dump,
                "post_suggestions": suggestions,
            }
            _write_cover_overrides(store)

            return get_run(thread_id)
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("sync_and_judge_run failed for thread_id=%s", thread_id)
            raise HTTPException(
                status_code=500,
                detail=f"sync-judge failed: {type(exc).__name__}: {exc}",
            ) from exc

    @app.post("/api/thumbnail/generate")
    def generate_thumbnail_endpoint(req: GenerateThumbnailRequest):
        project_root = Path.cwd()
        _, resolved_cover = resolve_cover_file(req.cover_path, project_root=project_root, cover_dir=Path(cover_dir))
        try:
            result = generate_youtube_thumbnail(
                cover_dir=Path(cover_dir),
                filename=req.filename,
                title=req.title,
                subtitle=req.subtitle,
                accent_tag=req.accent_tag,
                bpm=req.bpm,
                category=req.category,
                source_cover_path=resolved_cover,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Thumbnail generation failed: {exc}") from exc

        if req.thread_id or req.slug:
            _save_cover_override(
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

    @app.get("/api/library/tracks")
    def list_library_tracks():
        return discover_all_library_tracks(Path(output_dir))

    @app.delete("/api/tracks/{slug}/versions/{version}")
    def delete_track_version(slug: str, version: int, thread_id: Optional[str] = None):
        import shutil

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
            store = _read_cover_overrides()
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
            _write_cover_overrides(store)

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

    @app.get("/api/covers")
    def list_covers():
        resolved_covers = Path(cover_dir).resolve()
        resolved_covers.mkdir(parents=True, exist_ok=True)
        valid_exts = {".png", ".jpg", ".jpeg", ".webp"}
        files = [
            p for p in resolved_covers.iterdir()
            if p.is_file() and p.suffix.lower() in valid_exts
        ]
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

    def _studio_options_orig():
        return {
            "styles": list(get_valid_styles(mode="create")),
            "create_styles": list(get_valid_styles(mode="create")),
            "remix_styles": list(get_valid_styles(mode="remix")),
            "keys": MUSICAL_KEYS,
            "video_modes": list(VALID_VIDEO_MODES),
            "languages": ["en", "hi"],
            "voice_types": ["male", "female", "duet"],
            "categories": list_categories(),
        }

    @app.get("/api/options")
    def studio_options():
        return enrich_studio_options(_studio_options_orig())

    @app.get("/api/llm/models")
    def get_llm_models():
        return llm_router.list_options()

    @app.post("/api/llm/select")
    def select_llm_model(req: SelectLLMRequest):
        try:
            result = llm_router.select(
                provider=req.provider,
                model=req.model,
                ollama_url=req.ollama_url,
                persist=True,
            )
            return {**result, "options": llm_router.list_options()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/assist/spec")
    def assist_spec(req: AssistSpecRequest):
        try:
            return suggest_spec_from_mood(
                mood=req.mood,
                mode=req.mode,
                reference_query=req.reference_query,
                current_overrides=req.current_overrides,
                category=req.category,
                trend_service=orchestrator.deps.trend_service,
                llm_fn=orchestrator.deps.get_llm(),
            )
        except LLMNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("POST /api/assist/spec failed")
            raise HTTPException(
                status_code=502, detail=f"LLM spec generation failed: {exc}"
            ) from exc

    @app.post("/api/assist/lyrics")
    def assist_lyrics(req: AssistLyricsRequest):
        try:
            return suggest_lyrics(
                mood=req.mood,
                bpm=req.bpm,
                style=req.style,
                lang=req.lang,
                voice_type=req.voice_type,
                instruction=req.instruction,
                current_lyrics=req.current_lyrics,
                llm_fn=orchestrator.deps.get_llm(),
            )
        except LLMNotConfiguredError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("POST /api/assist/lyrics failed")
            raise HTTPException(
                status_code=502, detail=f"LLM lyrics generation failed: {exc}"
            ) from exc

    @app.get("/api/categories/{category_id}/plan")
    def get_category_plan(category_id: str):
        bp = get_category_blueprint(category=category_id)
        return {
            **bp,
            "script_template": build_script_template_from_steps(bp),
        }

    @app.post("/api/assist/judge-fix")
    def assist_judge_fix(req: AssistJudgeFixRequest):
        try:
            return suggest_judge_fixes_and_build_plan(
                spec_dict=req.spec,
                user_intent=req.user_intent,
                category=req.category,
                pre_verdict=req.pre_verdict,
                post_verdict=req.post_verdict,
                audio_metrics=req.audio_metrics,
                llm_fn=orchestrator.deps.get_llm(),
            )
        except Exception as exc:
            logger.exception("POST /api/assist/judge-fix failed")
            raise HTTPException(status_code=502, detail=f"Judge fix generation failed: {exc}") from exc

    def _list_runs_orig():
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
                    status=(
                        "awaiting_hitl"
                        if snap["interrupts"]
                        else vals.get("status", "unknown")
                    ),
                    is_running=manager.is_running(tid),
                    awaiting_hitl=bool(snap["interrupts"]),
                    pre_score=pre.get("score"),
                    post_score=post.get("score"),
                )
            )

        if resolved_output.exists():
            for track_json in sorted(
                resolved_output.glob("*/track.json"), reverse=True
            ):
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
        return hydrate_runs_list(
            _list_runs_orig(),
            read_overrides=_read_cover_overrides,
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

    def _get_run_orig(thread_id: str):
        def _inner():
            snap = orchestrator.get_state(thread_id)
            vals = snap.get("values") or {}
            running = manager.is_running(thread_id)
            err = manager.get_error(thread_id)
            events = manager.get_events(thread_id)

            if not vals and not running and not events and not err:
                disk_state = _load_disk_run(thread_id)
                if disk_state is None:
                    raise HTTPException(
                        status_code=404, detail=f"Run '{thread_id}' not found."
                    )
                return RunDetail(
                    thread_id=thread_id,
                    status=disk_state.get("status", "completed"),
                    is_running=False,
                    next_nodes=[],
                    interrupts=[],
                    state=_json_safe(disk_state),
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
                interrupts=_json_safe(snap.get("interrupts") or []),
                state=_json_safe(vals),
                stream_events=events,
                error=err,
            )
        return _hydrate_cover_for_detail(thread_id, _inner())

    @app.get("/api/runs/{thread_id}")
    def get_run(thread_id: str):
        return hydrate_run_seo_and_finalize(
            _get_run_orig(thread_id=thread_id),
            output_dir=Path(output_dir),
            read_overrides=_read_cover_overrides,
            thread_id=thread_id,
        )

    @app.post("/api/runs/{thread_id}/regenerate")
    def regenerate_run(
        thread_id: str,
        req: RegenerateRunRequest,
        wait: bool = Query(
            default=False, description="Wait for regenerated run pause/completion"
        ),
    ):
        snap = orchestrator.get_state(thread_id)
        source_state = dict((snap.get("values") if isinstance(snap, dict) else None) or {})
        if not source_state:
            source_state = _load_disk_run(thread_id) or {}
        if not source_state:
            raise HTTPException(
                status_code=404, detail=f"Source run '{thread_id}' not found."
            )

        existing_spec = dict(source_state.get("spec") or {})
        has_existing_spec = bool(existing_spec)
        intent = (
            req.user_intent
            or source_state.get("user_intent")
            or existing_spec.get("title")
            or ""
        ).strip()
        if len(intent) < 2:
            intent = (
                thread_id.replace("disk_", "").replace("_", " ").strip()
                or "momentum track"
            )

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
        ov_store = _read_cover_overrides()
        raw_slug = source_spec.get("slug") or source_state.get("base_slug") or re.sub(r"[^a-z0-9]+", "_", intent.lower()).strip("_")[:48] or "mfx_track"
        base_slug = strip_version_suffix(raw_slug)

        if not source_spec.get("cover_path"):
            source_spec["cover_path"] = (
                ov_store["by_thread"].get(thread_id)
                or ov_store["by_slug"].get(base_slug)
                or None
            )
        else:
            source_spec["cover_path"] = normalize_cover_filename(source_spec["cover_path"])

        if not source_spec.get("thumbnail_path"):
            source_spec["thumbnail_path"] = (
                ov_store["thumb_by_thread"].get(thread_id)
                or ov_store["thumb_by_slug"].get(base_slug)
                or None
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
            else max(1, int(source_state.get("current_version") or (existing_versions[-1]["version"] if existing_versions else 1)))
        )

        # Stay on the SAME thread_id by default so Run & History never creates duplicate threads
        target_tid = req.thread_id or (thread_id if req.same_thread else None)

        # Clear stale synced overlay for this thread since a new version is rendering
        if target_tid and target_tid in ov_store["synced_by_thread"]:
            ov_store["synced_by_thread"].pop(target_tid, None)
            _write_cover_overrides(ov_store)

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

        _save_cover_override(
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
            trend_brief=trend_brief if (req.scope in {"spec_only", "audio_only"} and trend_brief.get("query")) else None,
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
        wait: bool = Query(
            default=False, description="Wait for resumed run to finish before returning"
        ),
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
                batch = await asyncio.to_thread(
                    manager.wait_for_next_event, thread_id, cursor, 0.5
                )
                if batch:
                    for evt in batch:
                        cursor += 1
                        yield f"event: {evt['type']}\ndata: {json.dumps(evt, ensure_ascii=False)}\n\n"
                        if evt["type"] in terminal_types and not manager.is_running(
                            thread_id
                        ):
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
        delete_dir: bool = Query(
            default=False, description="Also remove output/<slug> directory from disk"
        ),
    ):
        if manager.is_running(thread_id):
            raise HTTPException(
                status_code=409, detail=f"Run '{thread_id}' is currently running."
            )

        snap = orchestrator.get_state(thread_id)
        vals = snap.get("values") or {}
        spec = vals.get("spec") or {}
        slug = spec.get("slug") or (
            thread_id[5:] if thread_id.startswith("disk_") else None
        )

        disk_state = _load_disk_run(thread_id) if not vals else None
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

        if (
            not checkpoint_removed
            and not disk_state
            and not dir_removed
            and not catalog_removed
        ):
            raise HTTPException(status_code=404, detail=f"Run '{thread_id}' not found.")

        return {
            "deleted": True,
            "thread_id": thread_id,
            "slug": slug,
            "checkpoint_removed": checkpoint_removed,
            "catalog_removed": catalog_removed,
            "dir_removed": dir_removed,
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
            raise HTTPException(
                status_code=404, detail=f"Track '{slug}' not found in catalog."
            )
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
            _save_cover_override(slug=slug, cover_path=req.cover_path)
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
            return render_video_callable(
                slug, req.mode, req.vertical, req.fps, req.cover_path
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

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

    register_seo_and_finalize_routes(
        app=app,
        orchestrator=orchestrator,
        video_render_fn=video_render_fn,
        output_dir=Path(output_dir),
        load_disk_run=_load_disk_run,
        read_overrides=_read_cover_overrides,
        write_overrides=_write_cover_overrides,
        normalize_cover_filename=normalize_cover_filename,
        get_run_fn=get_run,
    )

    register_metadata_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=Path(output_dir),
        cover_dir=Path(cover_dir),
        load_disk_run=_load_disk_run,
        read_overrides=_read_cover_overrides,
        write_overrides=_write_cover_overrides,
    )

    register_registry_and_mashup_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=Path(output_dir),
        cover_dir=Path(cover_dir),
        read_overrides=_read_cover_overrides,
        write_overrides=_write_cover_overrides,
    )

    register_permanent_delete_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=Path(output_dir),
        load_disk_run=_load_disk_run,
        read_overrides=_read_cover_overrides,
        write_overrides=_write_cover_overrides,
        is_thread_running=None,
    )

    register_session_v2_routes(
        app=app,
        orchestrator=orchestrator,
        output_dir=Path(output_dir),
        cover_dir=Path(cover_dir),
        read_overrides=_read_cover_overrides,
        write_overrides=_write_cover_overrides,
    )

    register_fx_routes(app=app)

    return app


def run_cockpit_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    import uvicorn

    app = create_app()
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run_cockpit_server()
