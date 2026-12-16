from __future__ import annotations

from typing import Dict, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from studio.cockpit.fx_routes import register_fx_routes
from studio.services.fx_engine import FxEngineService


class DawChannelStripPatch(BaseModel):
    trim_db: Optional[float] = None
    phase_invert: Optional[bool] = None
    hpf_hz: Optional[float] = None
    deesser_amount: Optional[float] = None
    deesser_freq_hz: Optional[float] = None
    eq_low_db: Optional[float] = None
    eq_mid_db: Optional[float] = None
    eq_high_db: Optional[float] = None
    comp_threshold_db: Optional[float] = None
    comp_ratio: Optional[float] = None
    gain_db: Optional[float] = None
    pan: Optional[float] = None
    muted: Optional[bool] = None
    solo: Optional[bool] = None
    bus_id: Optional[str] = None
    sends: Optional[Dict[str, float]] = None


class DawBusPatch(BaseModel):
    gain_db: Optional[float] = None
    pan: Optional[float] = None
    muted: Optional[bool] = None
    solo: Optional[bool] = None
    sidechain_duck_from: Optional[str] = None
    sidechain_duck_db: Optional[float] = None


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

    @app.patch("/api/sessions/{session_id}/daw/bus/{bus_id}")
    def patch_daw_bus(session_id: str, bus_id: str, req: DawBusPatch):
        try:
            updates = {k: v for k, v in req.model_dump().items() if v is not None}
            return _gate().update_daw_bus(session_id, bus_id, updates).model_dump(mode="json")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
