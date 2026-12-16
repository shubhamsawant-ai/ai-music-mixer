from __future__ import annotations

import argparse
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pyloudnorm as pyln
import requests
from pedalboard import (
    Compressor,
    Gain,
    HighpassFilter,
    HighShelfFilter,
    Limiter,
    LowpassFilter,
    LowShelfFilter,
    PeakFilter,
    Pedalboard,
    Reverb,
)
from pydantic import BaseModel, Field, ValidationError
from scipy.signal import butter, sosfiltfilt
from studio.pipeline.audio_io import export_mp3, load_audio, save_wav
from studio.pipeline.timing_sync import build_harmonic_clash_duck_curve, sync_band_to_live_groove
from studio.config.settings import DEFAULT_COMMENT, DEFAULT_DEHISS_CUTOFF_HZ
from studio.services.mastering_service import clean_ace_step_audio
from studio.services.tagger_service import tag_audio

logger = logging.getLogger("step3-producer-mix")


class ProducerMixPlan(BaseModel):
    source: str = "studio-fallback"
    reasoning: str = "Warm, stress-relieving studio balance with tight kick-bass glue, vocal breathing, and shared room space."

    vocal_target_lufs: float = Field(default=-16.0, ge=-22.0, le=-12.0)
    drums_target_lufs: float = Field(default=-19.5, ge=-28.0, le=-14.0)
    bass_target_lufs: float = Field(default=-20.0, ge=-28.0, le=-14.0)
    chords_target_lufs: float = Field(default=-22.5, ge=-30.0, le=-16.0)

    vocal_highpass_hz: float = Field(default=95.0, ge=70.0, le=150.0)
    vocal_mud_cut_db: float = Field(default=-2.2, ge=-5.0, le=0.0)
    vocal_presence_3k_db: float = Field(default=1.4, ge=-1.0, le=3.5)
    vocal_air_10k_db: float = Field(default=1.2, ge=-1.0, le=3.5)

    drum_punch_60hz_db: float = Field(default=2.2, ge=-1.0, le=5.5)
    drum_crisp_7k_db: float = Field(default=1.8, ge=-2.0, le=4.5)
    bass_warmth_75hz_db: float = Field(default=2.4, ge=-2.0, le=6.0)
    chords_lowpass_hz: float = Field(default=11500.0, ge=6000.0, le=17000.0)

    kick_to_bass_duck_db: float = Field(default=2.8, ge=0.0, le=6.0)
    vocal_pocket_duck_db: float = Field(default=3.2, ge=0.0, le=6.0)
    hold_drum_soften_db: float = Field(default=2.8, ge=0.0, le=6.0)
    gap_chords_lift_db: float = Field(default=1.8, ge=0.0, le=4.0)

    room_size: float = Field(default=0.38, ge=0.15, le=0.65)
    room_damping: float = Field(default=0.72, ge=0.40, le=0.95)
    room_vocal_send: float = Field(default=0.14, ge=0.0, le=0.30)
    room_chords_send: float = Field(default=0.11, ge=0.0, le=0.28)
    room_drums_send: float = Field(default=0.06, ge=0.0, le=0.20)

    master_target_lufs: float = Field(default=-14.0, ge=-18.0, le=-6.5)


def _db_to_lin(db_val: float) -> float:
    return float(10.0 ** (db_val / 20.0))


def _ensure_stereo_f32(audio: np.ndarray) -> np.ndarray:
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


def _apply_board(audio: np.ndarray, sr: int, board: Pedalboard) -> np.ndarray:
    clean = _ensure_stereo_f32(audio)
    if clean.shape[1] == 0:
        return clean
    return _ensure_stereo_f32(board(clean, sr))


def _fit_length(audio: np.ndarray, target_samples: int) -> np.ndarray:
    clean = _ensure_stereo_f32(audio)
    if clean.shape[1] == target_samples:
        return clean
    out = np.zeros((2, target_samples), dtype=np.float32)
    n = min(clean.shape[1], target_samples)
    out[:, :n] = clean[:, :n]
    return out


def _match_lufs(
    audio: np.ndarray, sr: int, target_lufs: float, max_gain_db: float = 12.0
) -> np.ndarray:
    clean = _ensure_stereo_f32(audio)
    if clean.shape[1] < sr // 4 or float(np.max(np.abs(clean))) < 1e-4:
        return clean
    try:
        current = float(pyln.Meter(sr).integrated_loudness(clean.T.astype(np.float64)))
        if np.isfinite(current) and current > -65.0:
            gain_db = float(np.clip(target_lufs - current, -24.0, max_gain_db))
            return _ensure_stereo_f32(clean * _db_to_lin(gain_db))
    except Exception as exc:
        logger.warning("LUFS metering skipped (%s).", exc)
    return clean


def _extract_json(raw: str) -> str:
    cleaned = raw.strip()
    m = re.search(
        r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE
    )
    if m:
        return m.group(1)
    s, e = cleaned.find("{"), cleaned.rfind("}")
    return cleaned[s : e + 1] if (s != -1 and e > s) else cleaned


def _plan_producer_mix(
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
    if any(
        w in p
        for w in ("calm", "relax", "stress", "sooth", "soft", "acoustic", "night")
    ):
        fallback.chords_lowpass_hz = 10500.0
        fallback.hold_drum_soften_db = 3.2
        fallback.room_vocal_send = 0.15
        fallback.master_target_lufs = -14.2
    if any(w in p for w in ("punch", "solid", "crisp", "deep house", "club")):
        fallback.drums_target_lufs = -18.8
        fallback.drum_punch_60hz_db = 3.0
        fallback.kick_to_bass_duck_db = 3.2
    if ref_dna and isinstance(ref_dna.get("integrated_lufs"), (int, float)):
        fallback.master_target_lufs = float(
            np.clip(ref_dna["integrated_lufs"] - 0.5, -16.0, -7.5)
        )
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
        parsed = json.loads(_extract_json(str(resp.json().get("response", ""))))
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


def _build_smooth_gain_curve(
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


def _kick_to_bass_sidechain(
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
        env = np.convolve(
            kick_band, np.ones(win_atk, dtype=np.float32) / win_atk, mode="same"
        )
        thresh = float(np.percentile(env, 82))
        if thresh < 1e-4:
            return bass

        trigger = np.clip((env - thresh * 0.55) / (thresh * 1.45 + 1e-9), 0.0, 1.0)
        win_rel = max(1, int(0.11 * sr))
        smooth = np.convolve(
            trigger, np.ones(win_rel, dtype=np.float32) / win_rel, mode="same"
        ).astype(np.float32)
        gain = (10.0 ** ((-duck_db * smooth) / 20.0))[None, :]
        return _ensure_stereo_f32(bass * gain)
    except Exception:
        return bass


def _vocal_mid_pocket(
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
        env = np.convolve(
            env_raw, np.ones(win_a, dtype=np.float32) / win_a, mode="same"
        )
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
        smooth = np.convolve(
            act, np.ones(win_r, dtype=np.float32) / win_r, mode="same"
        ).astype(np.float32)

        sos = butter(4, [300.0, 3200.0], btype="bandpass", fs=sr, output="sos")
        mid = np.stack(
            [sosfiltfilt(sos, chords[0]), sosfiltfilt(sos, chords[1])], axis=0
        ).astype(np.float32)
        mid_gain = (10.0 ** ((-duck_db * smooth) / 20.0))[None, :]
        wide_gain = (10.0 ** ((-duck_db * 0.35 * smooth) / 20.0))[None, :]
        return _ensure_stereo_f32(((chords - mid) + mid * mid_gain) * wide_gain)
    except Exception:
        return chords


def run_step3(
    step1_dir: Path,
    step2_dir: Optional[Path] = None,
    user_prompt: str = "natural crisp solid warm studio mix, stress-relieving vocal glue",
    drums_override: Optional[Path] = None,
    bass_override: Optional[Path] = None,
    chords_override: Optional[Path] = None,
    enable_sync: bool = True,
    output_dir: Path = Path("output"),
    output_name: Optional[str] = None,
    ollama_url: str = "http://localhost:11434",
    ollama_model: str = "llama3.1:8b",
    use_llm: bool = True,
    export_wav: bool = True,
    mp3_bitrate: str = "320k",
    cover: Optional[Path] = None,
    title: Optional[str] = None,
    artist: Optional[str] = None,
    album: Optional[str] = None,
    genre: Optional[str] = None,
    comment: Optional[str] = None,
    clean_ai_artifacts: bool = True,
    de_hiss_cutoff: float = DEFAULT_DEHISS_CUTOFF_HZ,
    target_lufs: Optional[float] = None,
    export_stems: bool = False,
) -> Dict[str, Any]:
    s1_dir = Path(step1_dir)
    s2_dir = Path(step2_dir) if step2_dir else (s1_dir / "step2_instruments")

    vocal_map_path = s1_dir / "vocal_map.json"
    step2_report_path = s2_dir / "step2_instruments_report.json"
    if not vocal_map_path.exists():
        raise FileNotFoundError(f"Missing Step 1 map: {vocal_map_path}")
    if not step2_report_path.exists():
        raise FileNotFoundError(f"Missing Step 2 report: {step2_report_path}")

    vocal_map = json.loads(vocal_map_path.read_text(encoding="utf-8"))
    step2_report = json.loads(step2_report_path.read_text(encoding="utf-8"))

    sr = 44100
    vocal_path = Path(vocal_map["artifacts"]["vocals_dry"])
    orig_inst_path = (
        Path(vocal_map["artifacts"]["instrumental"])
        if vocal_map["artifacts"].get("instrumental")
        else None
    )
    src_clip_path = (
        Path(vocal_map["artifacts"]["source_clip"])
        if vocal_map["artifacts"].get("source_clip")
        else None
    )
    drums_path = (
        Path(drums_override)
        if drums_override
        else Path(step2_report["artifacts"]["drums"])
    )
    bass_path = (
        Path(bass_override)
        if bass_override
        else Path(step2_report["artifacts"]["bass"])
    )
    chords_path = (
        Path(chords_override)
        if chords_override
        else Path(step2_report["artifacts"]["chords"])
    )

    logger.info("=== Step 3.1: Loading Verified Stems ===")
    vocals, sr = load_audio(vocal_path, target_sr=sr)
    vocals = _ensure_stereo_f32(vocals)
    n_samples = vocals.shape[1]
    drums = _fit_length(load_audio(drums_path, target_sr=sr)[0], n_samples)
    bass = _fit_length(load_audio(bass_path, target_sr=sr)[0], n_samples)
    chords = _fit_length(load_audio(chords_path, target_sr=sr)[0], n_samples)

    # Step 3.1b: Windowed Drift & Harmonic Clash Check + Rubberband R3 Micro-Lock
    sync_diag: Dict[str, Any] = {
        "warped_applied": False,
        "flagged_windows_before": [],
        "all_windows": [],
    }
    if (
        enable_sync
        and orig_inst_path
        and orig_inst_path.exists()
        and src_clip_path
        and src_clip_path.exists()
    ):
        logger.info(
            "=== Step 3.1b: Windowed Timing & Chord-Clash Sync (Rubberband R3) ==="
        )
        orig_inst = _fit_length(load_audio(orig_inst_path, target_sr=sr)[0], n_samples)
        src_clip = _fit_length(load_audio(src_clip_path, target_sr=sr)[0], n_samples)
        drums, bass, chords, sync_diag = sync_band_to_live_groove(
            orig_instrumental=orig_inst,
            source_clip=src_clip,
            drums=drums,
            bass=bass,
            chords=chords,
            sr=sr,
        )

    logger.info("=== Step 3.2: Producer AI Mixing Strategy ===")
    plan = _plan_producer_mix(
        user_prompt=user_prompt,
        vocal_map=vocal_map,
        step2_report=step2_report,
        ollama_url=ollama_url,
        model_name=ollama_model,
        use_llm=use_llm,
        target_lufs=target_lufs,
    )

    logger.info("=== Step 3.3: Per-Stem Studio EQ & Dynamics ===")
    vocal_board = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=plan.vocal_highpass_hz),
            PeakFilter(cutoff_frequency_hz=260.0, gain_db=plan.vocal_mud_cut_db, q=1.5),
            PeakFilter(
                cutoff_frequency_hz=3200.0, gain_db=plan.vocal_presence_3k_db, q=1.2
            ),
            PeakFilter(cutoff_frequency_hz=6800.0, gain_db=-1.2, q=2.0),
            HighShelfFilter(cutoff_frequency_hz=10000.0, gain_db=plan.vocal_air_10k_db),
            Compressor(threshold_db=-20.0, ratio=2.6, attack_ms=14.0, release_ms=130.0),
        ]
    )
    voc_proc = _match_lufs(
        _apply_board(vocals, sr, vocal_board), sr, plan.vocal_target_lufs
    )

    drums_board = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=32.0),
            PeakFilter(
                cutoff_frequency_hz=62.0, gain_db=plan.drum_punch_60hz_db, q=1.2
            ),
            PeakFilter(cutoff_frequency_hz=320.0, gain_db=-1.6, q=1.4),
            HighShelfFilter(cutoff_frequency_hz=7200.0, gain_db=plan.drum_crisp_7k_db),
            Compressor(threshold_db=-18.0, ratio=2.8, attack_ms=18.0, release_ms=85.0),
        ]
    )
    drums_proc = _match_lufs(
        _apply_board(drums, sr, drums_board), sr, plan.drums_target_lufs
    )

    bass_board = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=28.0),
            LowShelfFilter(cutoff_frequency_hz=75.0, gain_db=plan.bass_warmth_75hz_db),
            PeakFilter(cutoff_frequency_hz=240.0, gain_db=-1.8, q=1.3),
            LowpassFilter(cutoff_frequency_hz=2600.0),
            Compressor(threshold_db=-19.0, ratio=3.0, attack_ms=16.0, release_ms=120.0),
        ]
    )
    bass_proc = _match_lufs(
        _apply_board(bass, sr, bass_board), sr, plan.bass_target_lufs
    )

    chords_board = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=115.0),
            PeakFilter(cutoff_frequency_hz=2600.0, gain_db=-1.2, q=1.3),
            LowpassFilter(cutoff_frequency_hz=plan.chords_lowpass_hz),
            Compressor(threshold_db=-22.0, ratio=2.0, attack_ms=24.0, release_ms=150.0),
        ]
    )
    chords_proc = _match_lufs(
        _apply_board(chords, sr, chords_board), sr, plan.chords_target_lufs
    )

    logger.info(
        "=== Step 3.4: Phrasing Automation, Lookahead Ducking & Shared Room Glue ==="
    )
    bass_proc = _kick_to_bass_sidechain(
        bass_proc, drums_proc, sr, duck_db=plan.kick_to_bass_duck_db
    )

    holds = vocal_map.get("sustained_emotional_holds", [])
    hold_curve = _build_smooth_gain_curve(
        n_samples, sr, holds, delta_db=-plan.hold_drum_soften_db, fade_sec=0.50
    )
    drums_proc = _ensure_stereo_f32(drums_proc * hold_curve[None, :])

    gaps = vocal_map.get("instrumental_gaps", [])
    gap_curve = _build_smooth_gain_curve(
        n_samples, sr, gaps, delta_db=plan.gap_chords_lift_db, fade_sec=0.45
    )
    chords_proc = _ensure_stereo_f32(chords_proc * gap_curve[None, :])

    clash_curve = build_harmonic_clash_duck_curve(
        sync_diag.get("all_windows", []), n_samples, sr
    )
    chords_proc = _ensure_stereo_f32(chords_proc * clash_curve[None, :])

    chords_proc = _vocal_mid_pocket(
        chords_proc, voc_proc, sr, duck_db=plan.vocal_pocket_duck_db, lookahead_ms=180.0
    )

    room_input = _ensure_stereo_f32(
        voc_proc * plan.room_vocal_send
        + chords_proc * plan.room_chords_send
        + drums_proc * plan.room_drums_send
    )
    shared_room_board = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=280.0),
            LowpassFilter(cutoff_frequency_hz=4200.0),
            Reverb(
                room_size=plan.room_size,
                damping=plan.room_damping,
                wet_level=1.0,
                dry_level=0.0,
                width=0.85,
            ),
        ]
    )
    room_glue = _apply_board(room_input, sr, shared_room_board)

    logger.info("=== Step 3.5: Hybrid Adaptive AI Band Cleanup, Master Bus & -1.0 dBFS Ceiling ===")
    band_bus = _ensure_stereo_f32(drums_proc + bass_proc + chords_proc)
    cleanup_report_dict: Optional[Dict[str, Any]] = None
    if clean_ai_artifacts:
        # Clean ONLY the ACE-Step backing band bus — never touch the Step 1 human vocal (voc_proc).
        # Uses gentler -1.5 dB max notch cap since chords_board already cuts -1.2 dB at 2.6 kHz.
        band_bus_cleaned, cleanup_rep = clean_ace_step_audio(
            band_bus,
            sr,
            de_hiss_cutoff=de_hiss_cutoff,
            notch_gain_db=-1.5,
            stereo_width=1.08,
            adaptive=True,
            return_report=True,
        )
        band_bus = _ensure_stereo_f32(band_bus_cleaned)
        cleanup_report_dict = cleanup_rep.to_dict()
        logger.info("AI Cleanup [remix band_bus]: %s", cleanup_rep.summary())
    summed = _ensure_stereo_f32(voc_proc + band_bus + room_glue)
    pre_glue_lufs = min(plan.master_target_lufs - 0.8, -13.5)
    summed = _match_lufs(summed, sr, pre_glue_lufs, max_gain_db=6.0)

    master_glue = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=26.0),
            Compressor(threshold_db=-18.0, ratio=1.8, attack_ms=28.0, release_ms=150.0),
            HighShelfFilter(cutoff_frequency_hz=11000.0, gain_db=0.6),
        ]
    )
    mastered = _apply_board(summed, sr, master_glue)
    mastered = _match_lufs(mastered, sr, plan.master_target_lufs, max_gain_db=10.0)

    # Peak-gated -1.0 dBFS ceiling: untouched when already below ceiling; +0.9 -> Limiter(-0.1) -> -1.0 preserves LUFS on Pedalboard.
    peak_lin = float(np.max(np.abs(mastered))) if mastered.size else 0.0
    ceiling_lin = 0.8912509  # -1.0 dBFS
    if peak_lin > ceiling_lin:
        ceiling_board = Pedalboard(
            [
                Gain(gain_db=0.9),
                Limiter(threshold_db=-0.1, release_ms=100.0),
                Gain(gain_db=-1.0),
            ]
        )
        mastered = _apply_board(mastered, sr, ceiling_board)
        post_peak = float(np.max(np.abs(mastered))) if mastered.size else 0.0
        if post_peak > ceiling_lin:
            mastered = _ensure_stereo_f32(mastered * (ceiling_lin / post_peak))

    final_lufs = float(
        pyln.Meter(sr).integrated_loudness(mastered.T.astype(np.float64))
    )
    final_peak_db = float(20.0 * np.log10(float(np.max(np.abs(mastered))) + 1e-12))

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    stem_label = output_name or f"{s1_dir.name}_{s2_dir.name}_studio_master"

    artifacts: Dict[str, Any] = {}
    mp3_path = export_mp3(
        mastered, sr, out_root / f"{stem_label}.mp3", bitrate=mp3_bitrate
    )
    artifacts["mp3"] = mp3_path
    if export_wav:
        artifacts["wav"] = save_wav(
            mastered, sr, out_root / f"{stem_label}.wav", subtype="PCM_24"
        )
    if export_stems:
        stems_dir = out_root / f"{stem_label}_stems"
        stems_dir.mkdir(parents=True, exist_ok=True)
        bounced: Dict[str, str] = {}
        for s_name, s_arr in (
            ("vocals", voc_proc),
            ("drums", drums_proc),
            ("bass", bass_proc),
            ("chords", chords_proc),
            ("room_glue", room_glue),
        ):
            s_path = save_wav(s_arr, sr, stems_dir / f"{s_name}.wav", subtype="PCM_24")
            bounced[s_name] = str(s_path)
        artifacts["stems"] = bounced

    if any([cover, title, artist, album, genre]):
        tag_targets = [mp3_path] + ([artifacts["wav"]] if "wav" in artifacts else [])
        for target_audio in tag_targets:
            tag_audio(
                filepath=target_audio,
                cover_path=cover,
                title=title or stem_label.replace("_", " ").title(),
                artist=artist or "MFX",
                album=album or "MFX Remixes",
                genre=genre or "Remix",
                comment=comment or DEFAULT_COMMENT,
            )

    plan_log = out_root / f"{stem_label}_mix_plan.json"
    plan_log.write_text(
        json.dumps(
            {
                "plan": plan.model_dump(),
                "timing_sync": {
                    "warped_applied": sync_diag.get("warped_applied"),
                    "rubberband_used": sync_diag.get("rubberband_used"),
                    "peak_drift_ms_before": sync_diag.get("peak_drift_ms_before"),
                    "flagged_windows_before": sync_diag.get("flagged_windows_before"),
                },
                "final_master_lufs": round(final_lufs, 2),
                "final_peak_dbfs": round(final_peak_db, 2),
                "ai_band_cleanup": cleanup_report_dict,
                "stems_used": {
                    "vocal": str(vocal_path),
                    "drums": str(drums_path),
                    "bass": str(bass_path),
                    "chords": str(chords_path),
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\n" + "=" * 68)
    print("STEP 3 STUDIO MASTER COMPLETE")
    print("=" * 68)
    print(f"Producer Strategy : {plan.source}")
    print(f"Reasoning         : {plan.reasoning}")
    print(
        f"Timing Micro-Lock : {'APPLIED (Rubberband R3)' if sync_diag.get('warped_applied') else 'NOT NEEDED'} "
        f"| Peak Drift Before: {sync_diag.get('peak_drift_ms_before', 0.0)} ms"
    )
    flagged = sync_diag.get("flagged_windows_before") or []
    if flagged:
        print("Flagged Local Windows Handled:")
        for w in flagged:
            print(f"  [{w['start']:5.1f}s - {w['end']:5.1f}s] {', '.join(w['flags'])}")
    print(
        f"Automation        : {len(holds)} emotional holds softened | {len(gaps)} interlude gaps lifted | 180ms lookahead"
    )
    print(f"Master Loudness   : {final_lufs:.2f} LUFS | Peak: {final_peak_db:.2f} dBFS")
    for k, v in artifacts.items():
        if isinstance(v, Path):
            print(f"Exported [{k.upper():3s}]    : {v}")
    print(f"Mix Plan Saved    : {plan_log}\n")
    if cleanup_report_dict is not None:
        artifacts["cleanup_report"] = cleanup_report_dict
    return artifacts


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Step 3: Producer & Studio Mixing Engine (with Rubberband R3 Micro-Lock)"
    )
    p.add_argument(
        "--step1-dir",
        type=Path,
        required=True,
        help="Step 1 folder (e.g., vocal/my_song_clean_32s_45s)",
    )
    p.add_argument(
        "--step2-dir",
        type=Path,
        default=None,
        help="Step 2 style folder (e.g., vocal/my_song_clean_32s_45s/step2_Beat)",
    )
    p.add_argument(
        "--prompt",
        type=str,
        default="warm stress-relieving studio mix, crisp solid kick and bass, intimate glued vocal, smooth acoustic guitar",
        help="Describe how you want the final mix balanced.",
    )
    p.add_argument("--drums-from", type=Path, default=None)
    p.add_argument("--bass-from", type=Path, default=None)
    p.add_argument("--chords-from", type=Path, default=None)
    p.add_argument(
        "--no-sync",
        action="store_true",
        default=False,
        help="Skip Rubberband R3 beat micro-lock.",
    )
    p.add_argument("--output-dir", type=Path, default=Path("output"))
    p.add_argument("--name", type=str, default=None)
    p.add_argument("--model", type=str, default="llama3.1:8b")
    p.add_argument("--no-llm", action="store_true", default=False)
    p.add_argument("--no-wav", action="store_true", default=False)
    p.add_argument("--bitrate", type=str, default="320k")
    p.add_argument("--cover", type=Path, default=None)
    p.add_argument("--title", type=str, default=None)
    p.add_argument("--artist", type=str, default=None)
    p.add_argument("--album", type=str, default=None)
    p.add_argument("--comment", type=str, default=None)
    p.add_argument("--no-clean-ai", action="store_true", default=False, help="Skip Hybrid Adaptive ACE-Step band cleanup")
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%H:%M:%S",
    )
    args = parse_args()
    run_step3(
        step1_dir=args.step1_dir,
        step2_dir=args.step2_dir,
        user_prompt=args.prompt,
        drums_override=args.drums_from,
        bass_override=args.bass_from,
        chords_override=args.chords_from,
        enable_sync=not args.no_sync,
        output_dir=args.output_dir,
        output_name=args.name,
        ollama_model=args.model,
        use_llm=not args.no_llm,
        export_wav=not args.no_wav,
        mp3_bitrate=args.bitrate,
        cover=args.cover,
        title=args.title,
        artist=args.artist,
        album=args.album,
        comment=args.comment,
        clean_ai_artifacts=not args.no_clean_ai,
    )
