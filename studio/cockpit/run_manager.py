"""Background execution of orchestration runs and SSE event fan-out."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from langgraph.types import Command

from studio.cockpit.serialization import to_json_safe
from studio.models.agent_state import MusicState
from studio.models.schemas_models import (
    CreateRunRequest,
)
from studio.orchestrator.workflow_graph import MusicOrchestrator

logger = logging.getLogger("MFX.cockpit")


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
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mfx-orch")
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
            "data": to_json_safe(payload),
        }
        with cond:
            self._events.setdefault(thread_id, []).append(evt)
            cond.notify_all()

    def _execute_stream(self, thread_id: str, graph_input: Any) -> None:
        cfg = self.orchestrator._config(thread_id)
        try:
            self._emit(thread_id, "run_started", {"thread_id": thread_id})
            for chunk in self.orchestrator.graph.stream(graph_input, config=cfg, stream_mode="updates"):
                if isinstance(chunk, dict) and "__interrupt__" in chunk:
                    self._emit(
                        thread_id,
                        "paused_hitl",
                        {"interrupts": to_json_safe(chunk["__interrupt__"])},
                    )
                elif isinstance(chunk, dict):
                    for node_name, update in chunk.items():
                        self._emit(
                            thread_id,
                            "node_update",
                            {"node": node_name, "update": to_json_safe(update)},
                        )

            snap = self.orchestrator.get_state(thread_id)
            if snap["interrupts"]:
                self._emit(thread_id, "awaiting_hitl", {"interrupts": snap["interrupts"]})
            else:
                final_status = snap["values"].get("status", "completed")
                if self.on_run_complete and final_status == "completed":
                    try:
                        self.on_run_complete(snap["values"])
                    except Exception:
                        logger.exception("Catalog sync failed for thread '%s'", thread_id)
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

    def resume(self, thread_id: str, decision: Dict[str, Any], wait: bool = False) -> None:
        snap = self.orchestrator.get_state(thread_id)
        if not snap["values"] and not snap["interrupts"]:
            raise KeyError(f"Unknown thread_id: {thread_id}")

        with self._lock:
            if self._running.get(thread_id):
                raise RuntimeError(f"Thread '{thread_id}' is already running.")
            self._running[thread_id] = True
            self._errors.pop(thread_id, None)

        future = self._executor.submit(self._execute_stream, thread_id, Command(resume=decision))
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

    def wait_for_next_event(self, thread_id: str, cursor: int, timeout: float = 1.0) -> List[Dict[str, Any]]:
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
