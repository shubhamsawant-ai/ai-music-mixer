from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
from pedalboard import Compressor, Delay, HighpassFilter, Limiter, Pedalboard, Reverb
from scipy import signal

from studio.models.session import ArrangementSection, DawBus, FxNode, SessionLayer, default_daw_buses
from studio.pipeline.step3_producer_mix import _apply_board, _match_lufs, _vocal_mid_pocket
from studio.helpers.audio_helpers import unwrap_audio_result as _unwrap_audio
from studio.services.fx_engine import (
    FxEngineService,
    _biquad_shelf_or_peak,
    _to_channels_first,
    _to_samples_first,
    get_default_fx_engine,
)


def _db_to_lin(db: float) -> float:
    return float(10.0 ** (float(db) / 20.0))


def _apply_deesser(stereo_nf: np.ndarray, sr: int, amount: float = 0.35, center_hz: float = 6500.0) -> np.ndarray:
    amt = float(max(0.0, min(1.0, amount)))
    if amt <= 0.01 or len(stereo_nf) < 64:
        return stereo_nf
    nyq = sr * 0.5
    lo = max(3500.0, min(nyq * 0.75, center_hz * 0.75))
    hi = max(lo + 500.0, min(nyq * 0.92, center_hz * 1.38))
    sos = signal.butter(3, [lo, hi], btype="bandpass", fs=sr, output="sos")
    out = stereo_nf.copy()
    win = max(8, int(0.008 * sr))
    kernel = np.ones(win, dtype=np.float32) / float(win)
    max_cut_db = 9.0 * amt
    for ch in range(2):
        sib = signal.sosfilt(sos, out[:, ch].astype(np.float64)).astype(np.float32)
        env = np.convolve(np.abs(sib), kernel, mode="same")
        thresh = max(float(np.percentile(env, 88)), 1e-4)
        over = np.clip((env - thresh) / (thresh * 1.5 + 1e-9), 0.0, 1.0)
        gain = (10.0 ** ((-max_cut_db * over) / 20.0)).astype(np.float32)
        out[:, ch] = (out[:, ch] - sib) + sib * gain
    return out


def _apply_equal_power_pan(stereo_nf: np.ndarray, pan: float) -> np.ndarray:
    p = float(max(-1.0, min(1.0, pan)))
    if abs(p) < 0.005:
        return stereo_nf
    theta = (p + 1.0) * 0.25 * math.pi
    g_l = math.cos(theta) * math.sqrt(2.0)
    g_r = math.sin(theta) * math.sqrt(2.0)
    out = stereo_nf.copy()
    out[:, 0] *= float(g_l)
    out[:, 1] *= float(g_r)
    return out


def process_channel_strip(
    stereo_nf: np.ndarray,
    sr: int,
    layer: SessionLayer,
    *,
    bpm: float = 124.0,
    sections: Optional[Sequence[ArrangementSection]] = None,
    fx_engine: Optional[FxEngineService] = None,
) -> np.ndarray:
    eng = fx_engine or get_default_fx_engine()
    audio = _to_samples_first(stereo_nf).copy()
    if len(audio) < 8:
        return audio
    trim_lin = _db_to_lin(float(getattr(layer, "trim_db", 0.0) or 0.0))
    if getattr(layer, "phase_invert", False):
        trim_lin = -trim_lin
    audio = (audio * trim_lin).astype(np.float32)
    hpf_hz = float(getattr(layer, "hpf_hz", 80.0) or 0.0)
    if hpf_hz >= 25.0:
        audio = _unwrap_audio(
            _apply_board(_to_channels_first(audio), sr, Pedalboard([HighpassFilter(cutoff_frequency_hz=min(hpf_hz, sr * 0.45))]))
        )
    deess = float(getattr(layer, "deesser_amount", 0.0) or 0.0)
    if deess > 0.01:
        audio = _apply_deesser(audio, sr, amount=deess, center_hz=float(getattr(layer, "deesser_freq_hz", 6500.0) or 6500.0))
    for freq, attr, mode, q in (
        (110.0, "eq_low_db", "lowshelf", 0.75),
        (2800.0, "eq_mid_db", "peak", 1.1),
        (10000.0, "eq_high_db", "highshelf", 0.75),
    ):
        g = float(getattr(layer, attr, 0.0) or 0.0)
        if abs(g) >= 0.05:
            audio = _biquad_shelf_or_peak(audio, sr, freq, g, q=q, mode=mode)
    comp_ratio = float(getattr(layer, "comp_ratio", 1.0) or 1.0)
    if comp_ratio > 1.05:
        comp_thresh = float(getattr(layer, "comp_threshold_db", -18.0) or -18.0)
        audio = _unwrap_audio(
            _apply_board(_to_channels_first(audio), sr, Pedalboard([Compressor(threshold_db=comp_thresh, ratio=comp_ratio, attack_ms=10.0, release_ms=95.0)]))
        )
    if layer.fx_chain:
        audio = eng.apply_fx_chain(audio, sr, layer.fx_chain, bpm=bpm, sections=sections)
    audio = _apply_equal_power_pan(audio, float(getattr(layer, "pan", 0.0) or 0.0))
    return (audio * _db_to_lin(float(getattr(layer, "gain_db", 0.0) or 0.0))).astype(np.float32)


class DawMixerEngine:
    def __init__(self, fx_engine: Optional[FxEngineService] = None) -> None:
        self.fx_engine = fx_engine or get_default_fx_engine()

    def ensure_buses(self, buses: Optional[Sequence[DawBus]]) -> List[DawBus]:
        if not buses:
            return default_daw_buses()
        by_id = {b.id: b.model_copy(deep=True) for b in buses}
        for d in default_daw_buses():
            if d.id not in by_id:
                by_id[d.id] = d
        return list(by_id.values())

    def resolve_layer_bus_id(self, layer: SessionLayer) -> str:
        explicit = str(getattr(layer, "bus_id", "") or "").strip()
        if explicit:
            return explicit
        return "bus_lead_vocal" if layer.kind in {"vocal_stem", "ai_vocal_hook"} else "bus_instrumental"

    def mix_session(
        self,
        *,
        layer_buffers: Dict[str, np.ndarray],
        sr: int,
        layers: Sequence[SessionLayer],
        buses: Optional[Sequence[DawBus]] = None,
        master_fx: Optional[Sequence[FxNode]] = None,
        target_lufs: float = -10.0,
        bpm: float = 124.0,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Dict[str, Any]:
        active_buses = self.ensure_buses(buses)
        bus_map = {b.id: b for b in active_buses}
        total_samples = max([len(_to_samples_first(buf)) for buf in layer_buffers.values()] or [sr])
        any_layer_solo = any(bool(l.solo) for l in layers)
        any_bus_solo = any(bool(b.solo) for b in active_buses)
        bus_sums: Dict[str, np.ndarray] = {b.id: np.zeros((total_samples, 2), dtype=np.float32) for b in active_buses}
        bus_sums.setdefault("master", np.zeros((total_samples, 2), dtype=np.float32))

        for layer in layers:
            raw_buf = layer_buffers.get(layer.id)
            if raw_buf is None or layer.muted or (any_layer_solo and not layer.solo):
                continue
            buf = _to_samples_first(raw_buf)
            buf = np.pad(buf, ((0, total_samples - len(buf)), (0, 0))) if len(buf) < total_samples else buf[:total_samples]
            strip_out = process_channel_strip(buf, sr, layer, bpm=bpm, sections=sections, fx_engine=self.fx_engine)
            target_bus_id = self.resolve_layer_bus_id(layer)
            bus_sums.setdefault(target_bus_id, np.zeros((total_samples, 2), dtype=np.float32))
            bus_sums[target_bus_id] += strip_out
            for aux_id, send_db in (getattr(layer, "sends", None) or {}).items():
                if aux_id in bus_sums and float(send_db) > -48.0:
                    bus_sums[aux_id] += strip_out * _db_to_lin(float(send_db))

        if "aux_reverb" in bus_sums and float(np.max(np.abs(bus_sums["aux_reverb"]))) > 1e-6:
            bus_sums["aux_reverb"] = _unwrap_audio(
                _apply_board(_to_channels_first(bus_sums["aux_reverb"]), sr, Pedalboard([HighpassFilter(220.0), Reverb(0.52, 0.55, 1.0, 0.0, 0.95)]))
            )
        if "aux_delay" in bus_sums and float(np.max(np.abs(bus_sums["aux_delay"]))) > 1e-6:
            dly_s = max(0.06, min(1.5, (60.0 / max(60.0, float(bpm))) * 0.75))
            bus_sums["aux_delay"] = _unwrap_audio(
                _apply_board(_to_channels_first(bus_sums["aux_delay"]), sr, Pedalboard([HighpassFilter(280.0), Delay(dly_s, 0.38, 1.0)]))
            )

        for b in active_buses:
            if b.id not in bus_sums:
                continue
            if b.muted or (any_bus_solo and not b.solo):
                bus_sums[b.id] = np.zeros((total_samples, 2), dtype=np.float32)
                continue
            if b.sidechain_duck_from and b.sidechain_duck_db > 0.1 and b.sidechain_duck_from in bus_sums:
                key_bus = bus_sums[b.sidechain_duck_from]
                if float(np.max(np.abs(key_bus))) > 1e-5:
                    bus_sums[b.id] = _unwrap_audio(
                        _vocal_mid_pocket(_to_channels_first(bus_sums[b.id]), _to_channels_first(key_bus), sr, duck_db=float(b.sidechain_duck_db))
                    )
            if b.fx_chain:
                bus_sums[b.id] = self.fx_engine.apply_fx_chain(bus_sums[b.id], sr, b.fx_chain, bpm=bpm, sections=sections)
            bus_sums[b.id] = (_apply_equal_power_pan(bus_sums[b.id], float(b.pan)) * _db_to_lin(float(b.gain_db))).astype(np.float32)

        raw_mix = np.zeros((total_samples, 2), dtype=np.float32)
        for bus_id, sig in bus_sums.items():
            b_obj = bus_map.get(bus_id)
            if b_obj is None or not (b_obj.muted or (any_bus_solo and not b_obj.solo)):
                raw_mix += sig

        if master_fx:
            raw_mix = self.fx_engine.apply_fx_chain(raw_mix, sr, master_fx, bpm=bpm, sections=sections)
        peak = float(np.max(np.abs(raw_mix))) if len(raw_mix) else 0.0
        if peak > 0.95:
            raw_mix = (raw_mix / peak) * 0.92
        master = _unwrap_audio(_match_lufs(_to_channels_first(raw_mix), sr, target_lufs=float(target_lufs), max_gain_db=10.0))
        master = _unwrap_audio(_apply_board(_to_channels_first(master), sr, Pedalboard([Limiter(threshold_db=-1.0, release_ms=80.0)])))
        return {"master": master, "raw_mix": raw_mix, "bus_stems": bus_sums, "buses": [b.model_dump(mode="json") for b in active_buses]}
