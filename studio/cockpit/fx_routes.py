from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from studio.services.fx_engine import FxEngineService, get_default_fx_engine


class FxVerifyRequest(BaseModel):
    plugin_id: Optional[str] = None
    recipe_id: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    steps: List[Dict[str, Any]] = Field(default_factory=list)
    scope: str = "full"
    bpm: float = 124.0


class FxAttachRequest(BaseModel):
    target_id: str = "master"
    plugin_id: Optional[str] = None
    recipe_id: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    scope: str = "full"
    label: Optional[str] = None


class FxUpdateRequest(BaseModel):
    params: Optional[Dict[str, Any]] = None
    scope: Optional[str] = None
    enabled: Optional[bool] = None
    label: Optional[str] = None


class FxReorderRequest(BaseModel):
    target_id: str = "master"
    ordered_ids: List[str] = Field(default_factory=list)


def register_fx_routes(
    *,
    app: FastAPI,
    fx_engine: Optional[FxEngineService] = None,
) -> None:
    def _engine() -> FxEngineService:
        gate = getattr(app.state, "studio_gate_service", None)
        if gate is not None and getattr(gate, "fx_engine", None) is not None:
            return gate.fx_engine
        return fx_engine or get_default_fx_engine()

    def _gate():
        gate = getattr(app.state, "studio_gate_service", None)
        if gate is None:
            raise HTTPException(status_code=503, detail="StudioGateService is not initialized.")
        return gate

    @app.get("/api/fx/catalog")
    def get_fx_catalog():
        return _engine().export_catalog()

    @app.post("/api/fx/verify")
    def verify_fx_candidate(req: FxVerifyRequest):
        eng = _engine()
        if req.steps:
            steps = [(str(s.get("plugin_id") or ""), dict(s.get("params") or {})) for s in req.steps]
            ver, _ = eng.verify_steps(steps, scope=req.scope, bpm=req.bpm)
            return ver.model_dump(mode="json")
        _, ver = eng.build_verified_nodes(
            plugin_id=req.plugin_id,
            recipe_id=req.recipe_id,
            params=req.params,
            scope=req.scope,
            bpm=req.bpm,
        )
        return ver.model_dump(mode="json")

    @app.post("/api/fx/recipes")
    def upsert_fx_recipe(payload: Dict[str, Any]):
        try:
            recipe, ver = _engine().upsert_verified_recipe(payload or {})
            return {
                "recipe": recipe.model_dump(mode="json"),
                "verification": ver.model_dump(mode="json"),
                "catalog": _engine().export_catalog(),
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/fx")
    def attach_session_fx(session_id: str, req: FxAttachRequest):
        try:
            manifest, attached, ver = _gate().attach_fx(
                session_id,
                target_id=req.target_id,
                plugin_id=req.plugin_id,
                recipe_id=req.recipe_id,
                params=req.params,
                scope=req.scope,
                label=req.label,
            )
            return {
                "session": manifest.model_dump(mode="json"),
                "attached_nodes": attached,
                "verification": ver,
            }
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.patch("/api/sessions/{session_id}/fx/{fx_id}")
    def update_session_fx(session_id: str, fx_id: str, req: FxUpdateRequest):
        try:
            manifest, node, ver = _gate().update_fx(
                session_id,
                fx_id,
                params=req.params,
                scope=req.scope,
                enabled=req.enabled,
                label=req.label,
            )
            return {
                "session": manifest.model_dump(mode="json"),
                "node": node,
                "verification": ver,
            }
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/sessions/{session_id}/fx/{fx_id}")
    def delete_session_fx(session_id: str, fx_id: str):
        try:
            manifest = _gate().remove_fx(session_id, fx_id)
            return {"session": manifest.model_dump(mode="json"), "deleted_fx_id": fx_id}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/fx/reorder")
    def reorder_session_fx(session_id: str, req: FxReorderRequest):
        try:
            manifest = _gate().reorder_fx(session_id, req.target_id, req.ordered_ids)
            return {"session": manifest.model_dump(mode="json")}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
