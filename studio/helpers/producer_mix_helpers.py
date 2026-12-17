"""Helper functions used by studio.pipeline.producer_mix."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

import numpy as np
import pyloudnorm as pyln
import requests
from pedalboard import Pedalboard
from pydantic import ValidationError
from scipy.signal import butter, sosfiltfilt

from studio.models.producer_mix_models import ProducerMixPlan

logger = logging.getLogger("step3-producer-mix")


def db_to_linear_gain(db_val: float) -> float:
    return float(10.0 ** (db_val / 20.0))


def ensure_stereo_f32(audio: np.ndarray) -> np.ndarray:
    """Guarantees finite stereo (2, N) float32 WITHOUT ever altering loudness or peaks."""
    arr = np.asarray(audio, dtype=np.float32)
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=0)
    if arr.ndim == 2:
        if arr.shape[0] > 8 and arr.shape[1] <= 8:
            arr = arr.T
        if arr.shape[0] == 1:
            return np.repeat(arr, 2, axis=0)
        return arr[:2, :]
    raise ValueError(f"Unsupported audio shape: {arr.shape}")


def apply_board(audio: np.ndarray, sr: int, board: Pedalboard) -> np.ndarray:
    clean = ensure_stereo_f32(audio)
    if clean.shape[1] == 0:
        return clean
    return ensure_stereo_f32(board(clean, sr))


def fit_length(audio: np.ndarray, target_samples: int) -> np.ndarray:
    clean = ensure_stereo_f32(audio)
    if clean.shape[1] == target_samples:
        return clean
    out = np.zeros((2, target_samples), dtype=np.float32)
    n = min(clean.shape[1], target_samples)
    out[:, :n] = clean[:, :n]
    return out


def match_lufs(audio: np.ndarray, sr: int, target_lufs: float, max_gain_db: float = 12.0) -> np.ndarray:
    clean = ensure_stereo_f32(audio)
    if clean.shape[1] < sr // 4 or float(np.max(np.abs(clean))) < 1e-4:
        return clean
    try:
        current = float(pyln.Meter(sr).integrated_loudness(clean.T.astype(np.float64)))
        if np.isfinite(current) and current > -65.0:
            gain_db = float(np.clip(target_lufs - current, -24.0, max_gain_db))
            return ensure_stereo_f32(clean * db_to_linear_gain(gain_db))
    except Exception as exc:
        logger.warning("LUFS metering skipped (%s).", exc)
    return clean


def extract_json(raw: str) -> str:
    cleaned = raw.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1)
    s, e = cleaned.find("{"), cleaned.rfind("}")
    return cleaned[s : e + 1] if (s != -1 and e > s) else cleaned


def plan_producer_mix(
    user_prompt: str,
    vocal_map: Dict[str, Any],
    step2_report: Dict[str, Any],
    ollama_url: str,
    model_name: str,
    use_llm: bool,
    target_lufs: Optional[float] = None,
) -> ProducerMixPlan:
    ref_dna = step2_report.get("reference_style_dna")
    fallback = ProducerMixPlan(source="studio-fallback")

    p = user_prompt.lower()
    if any(w in p for w in ("calm", "relax", "stress", "sooth", "soft", "acoustic", "night")):
        fallback.chords_lowpass_hz = 10500.0
        fallback.hold_drum_soften_db = 3.2
        fallback.room_vocal_send = 0.15
        fallback.master_target_lufs = -14.2
    if any(w in p for w in ("punch", "solid", "crisp", "deep house", "club")):
        fallback.drums_target_lufs = -18.8
        fallback.drum_punch_60hz_db = 3.0
        fallback.kick_to_bass_duck_db = 3.2
    if ref_dna and isinstance(ref_dna.get("integrated_lufs"), (int, float)):
        fallback.master_target_lufs = float(np.clip(ref_dna["integrated_lufs"] - 0.5, -16.0, -7.5))
    if target_lufs is not None:
        fallback.master_target_lufs = float(np.clip(target_lufs, -18.0, -6.5))

    if not use_llm:
        return fallback

    session_summary = {
        "user_mix_prompt": user_prompt,
        "vocal_qa": vocal_map.get("qa_gate_1"),
        "sustained_holds_count": len(vocal_map.get("sustained_emotional_holds", [])),
        "instrumental_gaps_count": len(vocal_map.get("instrumental_gaps", [])),
        "instruments_qa": step2_report.get("instruments"),
        "reference_style_dna": ref_dna,
        "requested_master_target_lufs": target_lufs,
    }

    prompt = (
        "You are a Grammy-level studio mixing & mastering engineer.\n"
        "You have a verified dry lead vocal and isolated drums, bass, and chords stems.\n"
        "Return ONLY valid JSON for a natural, crisp, solid, stress-relieving studio mix matching this exact schema:\n"
        "{\n"
        '  "reasoning": "1-2 concise sentences on how you glued the vocal, drums, bass, and chords",\n'
        '  "vocal_target_lufs": -16.0,\n'
        '  "drums_target_lufs": -19.5,\n'
        '  "bass_target_lufs": -20.0,\n'
        '  "chords_target_lufs": -22.5,\n'
        '  "vocal_highpass_hz": 95.0,\n'
        '  "vocal_mud_cut_db": -2.2,\n'
        '  "vocal_presence_3k_db": 1.4,\n'
        '  "vocal_air_10k_db": 1.2,\n'
        '  "drum_punch_60hz_db": 2.4,\n'
        '  "drum_crisp_7k_db": 1.8,\n'
        '  "bass_warmth_75hz_db": 2.4,\n'
        '  "chords_lowpass_hz": 11500.0,\n'
        '  "kick_to_bass_duck_db": 2.8,\n'
        '  "vocal_pocket_duck_db": 3.2,\n'
        '  "hold_drum_soften_db": 3.0,\n'
        '  "gap_chords_lift_db": 1.8,\n'
        '  "room_size": 0.38,\n'
        '  "room_damping": 0.72,\n'
        '  "room_vocal_send": 0.14,\n'
        '  "room_chords_send": 0.11,\n'
        '  "room_drums_send": 0.06,\n'
        '  "master_target_lufs": -14.0\n'
        "}\n\n"
        "Keep room sends subtle (0.05-0.20) so the mix feels intimate and cohesive without echo.\n"
        f"Session Data:\n{json.dumps(session_summary, indent=2)}"
    )

    try:
        resp = requests.post(
            f"{ollama_url.rstrip('/')}/api/generate",
            json={
                "model": model_name,
                "prompt": prompt,
                "format": "json",
                "stream": False,
                "keep_alive": 0,
                "options": {"temperature": 0.25},
            },
            timeout=45,
        )
        resp.raise_for_status()
        parsed = json.loads(extract_json(str(resp.json().get("response", ""))))
        parsed["source"] = f"ollama:{model_name}"
        plan = ProducerMixPlan.model_validate(parsed)
        if target_lufs is not None:
            plan.master_target_lufs = float(np.clip(target_lufs, -18.0, -6.5))
        logger.info("Producer AI (%s) plan: %s", model_name, plan.reasoning)
        return plan
    except (
        requests.RequestException,
        json.JSONDecodeError,
        ValidationError,
        ValueError,
    ) as exc:
        logger.warning("Producer AI fallback used (%s).", exc)
        return fallback


def build_smooth_gain_curve(
    total_samples: int,
    sr: int,
    regions: List[Dict[str, float]],
    delta_db: float,
    fade_sec: float = 0.45,
) -> np.ndarray:
    if not regions or abs(delta_db) < 0.05:
        return np.ones(total_samples, dtype=np.float32)

    mask = np.zeros(total_samples, dtype=np.float32)
    for reg in regions:
        s = int(np.clip(reg.get("start", 0.0) * sr, 0, total_samples))
        e = int(np.clip(reg.get("end", 0.0) * sr, 0, total_samples))
        if e > s:
            mask[s:e] = 1.0

    win = max(1, int(fade_sec * sr))
    kernel = np.ones(win, dtype=np.float32) / float(win)
    smooth_mask = np.convolve(mask, kernel, mode="same").astype(np.float32)
    return (10.0 ** ((delta_db * smooth_mask) / 20.0)).astype(np.float32)


def kick_to_bass_sidechain(
    bass: np.ndarray,
    drums: np.ndarray,
    sr: int,
    duck_db: float,
) -> np.ndarray:
    if duck_db <= 0.1 or float(np.max(np.abs(drums))) < 1e-4:
        return bass
    try:
        sos = butter(4, 120.0, btype="lowpass", fs=sr, output="sos")
        drum_mono = np.mean(drums, axis=0)
        kick_band = np.abs(sosfiltfilt(sos, drum_mono)).astype(np.float32)

        win_atk = max(1, int(0.015 * sr))
        env = np.convolve(kick_band, np.ones(win_atk, dtype=np.float32) / win_atk, mode="same")
        thresh = float(np.percentile(env, 82))
        if thresh < 1e-4:
            return bass

        trigger = np.clip((env - thresh * 0.55) / (thresh * 1.45 + 1e-9), 0.0, 1.0)
        win_rel = max(1, int(0.11 * sr))
        smooth = np.convolve(trigger, np.ones(win_rel, dtype=np.float32) / win_rel, mode="same").astype(
            np.float32
        )
        gain = (10.0 ** ((-duck_db * smooth) / 20.0))[None, :]
        return ensure_stereo_f32(bass * gain)
    except Exception:
        return bass


def vocal_mid_pocket(
    chords: np.ndarray,
    vocal: np.ndarray,
    sr: int,
    duck_db: float,
    lookahead_ms: float = 180.0,
) -> np.ndarray:
    """
    Carves 300 Hz - 3.2 kHz out of chords with 180 ms lookahead so interlude fills
    step back cleanly JUST BEFORE the singer re-enters.
    """
    if duck_db <= 0.1 or float(np.max(np.abs(vocal))) < 1e-4:
        return chords
    try:
        env_raw = np.mean(np.abs(vocal), axis=0)
        win_a = max(1, int(0.04 * sr))
        env = np.convolve(env_raw, np.ones(win_a, dtype=np.float32) / win_a, mode="same")
        ref = float(np.percentile(env, 85))
        if ref < 1e-4:
            return chords

        act = np.clip((env - ref * 0.10) / (ref * 0.90 + 1e-9), 0.0, 1.0)

        lead = int((lookahead_ms / 1000.0) * sr)
        if 0 < lead < act.shape[0]:
            act_lead = np.empty_like(act)
            act_lead[:-lead] = act[lead:]
            act_lead[-lead:] = 0.0
            act = np.maximum(act, act_lead)

        win_r = max(1, int(0.28 * sr))
        smooth = np.convolve(act, np.ones(win_r, dtype=np.float32) / win_r, mode="same").astype(np.float32)

        sos = butter(4, [300.0, 3200.0], btype="bandpass", fs=sr, output="sos")
        mid = np.stack([sosfiltfilt(sos, chords[0]), sosfiltfilt(sos, chords[1])], axis=0).astype(np.float32)
        mid_gain = (10.0 ** ((-duck_db * smooth) / 20.0))[None, :]
        wide_gain = (10.0 ** ((-duck_db * 0.35 * smooth) / 20.0))[None, :]
        return ensure_stereo_f32(((chords - mid) + mid * mid_gain) * wide_gain)
    except Exception:
        return chords
