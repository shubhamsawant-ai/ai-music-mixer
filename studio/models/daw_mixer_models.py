"""Data models used by studio.cockpit.routes.daw_mixer."""

from __future__ import annotations

from typing import Dict, Optional

from pydantic import BaseModel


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
