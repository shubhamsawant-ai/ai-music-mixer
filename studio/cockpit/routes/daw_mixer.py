from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, HTTPException

from studio.cockpit.routes.fx import register_fx_routes
from studio.models.daw_mixer_models import DawBusPatch, DawChannelStripPatch
from studio.services.fx_engine import FxEngineService


def register_daw_mixer_routes(*, app: FastAPI, fx_engine: Optional[FxEngineService] = None) -> None:
    register_fx_routes(app=app, fx_engine=fx_engine)

    def _gate():
        gate = getattr(app.state, "studio_gate_service", None)
        if gate is None:
            raise HTTPException(status_code=503, detail="StudioGateService is not initialized.")
        return gate

    @app.get("/api/sessions/{session_id}/daw/buses")
    def get_session_daw_buses(session_id: str):
        manifest = _gate().store.get(session_id)
        if manifest is None:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
        return {
            "session_id": session_id,
            "buses": [b.model_dump(mode="json") for b in _gate().daw_engine.ensure_buses(manifest.buses)],
        }

    @app.patch("/api/sessions/{session_id}/daw/channel/{layer_id}")
    def patch_daw_channel_strip(session_id: str, layer_id: str, req: DawChannelStripPatch):
        try:
            updates = {k: v for k, v in req.model_dump().items() if v is not None}
            return _gate().update_daw_channel_strip(session_id, layer_id, updates).model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.patch("/api/sessions/{session_id}/daw/bus/{bus_id}")
    def patch_daw_bus(session_id: str, bus_id: str, req: DawBusPatch):
        try:
            updates = {k: v for k, v in req.model_dump().items() if v is not None}
            return _gate().update_daw_bus(session_id, bus_id, updates).model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
