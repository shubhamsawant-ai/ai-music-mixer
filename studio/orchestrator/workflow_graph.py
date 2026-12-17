from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from studio.models.agent_state import MusicState
from studio.orchestrator.workflow_nodes import OrchestratorDeps, build_nodes


class MusicOrchestrator:
    """
    Service-layer LangGraph orchestrator for ai-music-mixer.
    Supports full runs, spec-only AI re-drafts, audio-only regenerations,
    and Pre/Post HITL checkpoints persisted in SQLite.
    """

    def __init__(
        self,
        deps: Optional[OrchestratorDeps] = None,
        db_path: Path = Path("data/checkpoints.sqlite"),
        recursion_limit: int = 30,
    ) -> None:
        self.deps = deps or OrchestratorDeps()
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.recursion_limit = recursion_limit

        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.checkpointer = SqliteSaver(self._conn)
        self.graph = self._compile_graph()

    def _compile_graph(self):
        nodes = build_nodes(self.deps)
        builder = StateGraph(MusicState)

        for name, fn in nodes.items():
            builder.add_node(name, fn)

        def route_from_start(state: MusicState) -> str:
            scope = state.get("regen_scope", "full")
            if scope == "audio_only" and state.get("spec"):
                return "render_audio"
            if scope == "spec_only" and (state.get("trend_brief") or {}).get("query"):
                return "spec_drafter"
            return "trend_scout"

        def route_after_pre_judge(state: MusicState) -> str:
            verdict = state.get("pre_verdict") or {}
            retries = int(state.get("spec_retries", 0))
            if verdict.get("passed", False) or retries >= self.deps.max_spec_retries:
                return "hitl_approval_gate"
            return "spec_drafter"

        def route_after_hitl(state: MusicState) -> str:
            if state.get("status") == "cancelled":
                return END
            return "render_audio"

        def route_after_post_judge(state: MusicState) -> str:
            if not state.get("auto_approve", False) and state.get("pause_after_render", False):
                return "post_hitl_approval_gate"
            verdict = state.get("post_verdict") or {}
            audio_retries = int(state.get("audio_retries", 0))
            if verdict.get("passed", False) or audio_retries > self.deps.max_audio_retries:
                return "finalize_release"
            return "render_audio"

        def route_after_post_hitl(state: MusicState) -> str:
            status = state.get("status")
            if status == "cancelled":
                return END
            if status == "post_rerender_requested":
                return "render_audio"
            return "finalize_release"

        builder.add_conditional_edges(
            START,
            route_from_start,
            {
                "trend_scout": "trend_scout",
                "spec_drafter": "spec_drafter",
                "render_audio": "render_audio",
            },
        )
        builder.add_edge("trend_scout", "spec_drafter")
        builder.add_edge("spec_drafter", "pre_render_judge")
        builder.add_conditional_edges(
            "pre_render_judge",
            route_after_pre_judge,
            {"spec_drafter": "spec_drafter", "hitl_approval_gate": "hitl_approval_gate"},
        )
        builder.add_conditional_edges(
            "hitl_approval_gate",
            route_after_hitl,
            {"render_audio": "render_audio", END: END},
        )
        builder.add_edge("render_audio", "post_render_judge")
        builder.add_conditional_edges(
            "post_render_judge",
            route_after_post_judge,
            {
                "post_hitl_approval_gate": "post_hitl_approval_gate",
                "render_audio": "render_audio",
                "finalize_release": "finalize_release",
            },
        )
        builder.add_conditional_edges(
            "post_hitl_approval_gate",
            route_after_post_hitl,
            {
                "render_audio": "render_audio",
                "finalize_release": "finalize_release",
                END: END,
            },
        )
        builder.add_edge("finalize_release", END)

        return builder.compile(checkpointer=self.checkpointer)

    def _config(self, thread_id: str) -> Dict[str, Any]:
        return {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": self.recursion_limit,
        }

    def start_run(
        self,
        user_intent: str,
        mode: str = "create",
        reference_query: Optional[str] = None,
        input_audio_path: Optional[str] = None,
        auto_approve: bool = False,
        pause_after_render: bool = False,
        thread_id: Optional[str] = None,
        parent_thread_id: Optional[str] = None,
        regen_scope: str = "full",
        regen_instruction: str = "",
        trend_brief: Optional[Dict[str, Any]] = None,
        initial_spec: Optional[Dict[str, Any]] = None,
        base_slug: Optional[str] = None,
        current_version: int = 1,
        versions: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        tid = thread_id or f"run_{uuid.uuid4().hex[:10]}"
        initial_state: MusicState = {
            "thread_id": tid,
            "parent_thread_id": parent_thread_id,
            "regen_scope": regen_scope if regen_scope in {"full", "spec_only", "audio_only"} else "full",
            "regen_instruction": regen_instruction,
            "user_intent": user_intent,
            "reference_query": reference_query or user_intent,
            "mode": "remix" if mode == "remix" else "create",
            "input_audio_path": input_audio_path,
            "auto_approve": auto_approve,
            "pause_after_render": pause_after_render,
            "spec_retries": 0,
            "audio_retries": 0,
            "events": [],
            "current_version": max(1, int(current_version or 1)),
            "versions": list(versions or []),
            "status": "started",
        }
        if trend_brief:
            initial_state["trend_brief"] = trend_brief
        if base_slug:
            initial_state["base_slug"] = base_slug
        if initial_spec:
            initial_state["spec"] = initial_spec
        return self.graph.invoke(initial_state, config=self._config(tid))

    def resume_run(self, thread_id: str, decision: Dict[str, Any]) -> Dict[str, Any]:
        """Resumes a paused Pre- or Post-Approval HITL thread using Command(resume=...)."""
        return self.graph.invoke(Command(resume=decision), config=self._config(thread_id))

    def get_state(self, thread_id: str) -> Dict[str, Any]:
        snapshot = self.graph.get_state(self._config(thread_id))
        interrupts = []
        for task in getattr(snapshot, "tasks", ()) or ():
            for intr in getattr(task, "interrupts", ()) or ():
                interrupts.append(getattr(intr, "value", intr))
        return {
            "thread_id": thread_id,
            "values": dict(snapshot.values) if snapshot and snapshot.values else {},
            "next": list(snapshot.next) if snapshot and snapshot.next else [],
            "interrupts": interrupts,
        }

    def list_threads(self) -> List[str]:
        cur = self._conn.cursor()
        try:
            cur.execute("SELECT DISTINCT thread_id FROM checkpoints ORDER BY rowid DESC")
            return [row[0] for row in cur.fetchall()]
        except sqlite3.OperationalError:
            return []

    def delete_thread(self, thread_id: str) -> bool:
        """Removes all checkpoint rows for a thread_id from SQLite."""
        cur = self._conn.cursor()
        deleted = 0
        for table in ("checkpoints", "writes", "checkpoint_blobs"):
            try:
                cur.execute(f"DELETE FROM {table} WHERE thread_id = ?", (thread_id,))
                deleted += max(cur.rowcount, 0)
            except sqlite3.OperationalError:
                continue
        self._conn.commit()
        return deleted > 0

    def close(self) -> None:
        self._conn.close()
