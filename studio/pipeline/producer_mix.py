from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import pyloudnorm as pyln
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

from studio.config.settings import DEFAULT_COMMENT, DEFAULT_DEHISS_CUTOFF_HZ
from studio.helpers.producer_mix_helpers import (
    apply_board,
    build_smooth_gain_curve,
    ensure_stereo_f32,
    fit_length,
    kick_to_bass_sidechain,
    match_lufs,
    plan_producer_mix,
    vocal_mid_pocket,
)
from studio.pipeline.audio_io import export_mp3, load_audio, save_wav
from studio.pipeline.timing_sync import build_harmonic_clash_duck_curve, sync_band_to_live_groove
from studio.services.audio_tagging_service import embed_audio_tags
from studio.services.mastering_service import clean_ace_step_audio

logger = logging.getLogger("step3-producer-mix")


def mix_and_master_track(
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
        Path(vocal_map["artifacts"]["instrumental"]) if vocal_map["artifacts"].get("instrumental") else None
    )
    src_clip_path = (
        Path(vocal_map["artifacts"]["source_clip"]) if vocal_map["artifacts"].get("source_clip") else None
    )
    drums_path = Path(drums_override) if drums_override else Path(step2_report["artifacts"]["drums"])
    bass_path = Path(bass_override) if bass_override else Path(step2_report["artifacts"]["bass"])
    chords_path = Path(chords_override) if chords_override else Path(step2_report["artifacts"]["chords"])

    logger.info("=== Step 3.1: Loading Verified Stems ===")
    vocals, sr = load_audio(vocal_path, target_sr=sr)
    vocals = ensure_stereo_f32(vocals)
    n_samples = vocals.shape[1]
    drums = fit_length(load_audio(drums_path, target_sr=sr)[0], n_samples)
    bass = fit_length(load_audio(bass_path, target_sr=sr)[0], n_samples)
    chords = fit_length(load_audio(chords_path, target_sr=sr)[0], n_samples)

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
        logger.info("=== Step 3.1b: Windowed Timing & Chord-Clash Sync (Rubberband R3) ===")
        orig_inst = fit_length(load_audio(orig_inst_path, target_sr=sr)[0], n_samples)
        src_clip = fit_length(load_audio(src_clip_path, target_sr=sr)[0], n_samples)
        drums, bass, chords, sync_diag = sync_band_to_live_groove(
            orig_instrumental=orig_inst,
            source_clip=src_clip,
            drums=drums,
            bass=bass,
            chords=chords,
            sr=sr,
        )

    logger.info("=== Step 3.2: Producer AI Mixing Strategy ===")
    plan = plan_producer_mix(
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
            PeakFilter(cutoff_frequency_hz=3200.0, gain_db=plan.vocal_presence_3k_db, q=1.2),
            PeakFilter(cutoff_frequency_hz=6800.0, gain_db=-1.2, q=2.0),
            HighShelfFilter(cutoff_frequency_hz=10000.0, gain_db=plan.vocal_air_10k_db),
            Compressor(threshold_db=-20.0, ratio=2.6, attack_ms=14.0, release_ms=130.0),
        ]
    )
    voc_proc = match_lufs(apply_board(vocals, sr, vocal_board), sr, plan.vocal_target_lufs)

    drums_board = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=32.0),
            PeakFilter(cutoff_frequency_hz=62.0, gain_db=plan.drum_punch_60hz_db, q=1.2),
            PeakFilter(cutoff_frequency_hz=320.0, gain_db=-1.6, q=1.4),
            HighShelfFilter(cutoff_frequency_hz=7200.0, gain_db=plan.drum_crisp_7k_db),
            Compressor(threshold_db=-18.0, ratio=2.8, attack_ms=18.0, release_ms=85.0),
        ]
    )
    drums_proc = match_lufs(apply_board(drums, sr, drums_board), sr, plan.drums_target_lufs)

    bass_board = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=28.0),
            LowShelfFilter(cutoff_frequency_hz=75.0, gain_db=plan.bass_warmth_75hz_db),
            PeakFilter(cutoff_frequency_hz=240.0, gain_db=-1.8, q=1.3),
            LowpassFilter(cutoff_frequency_hz=2600.0),
            Compressor(threshold_db=-19.0, ratio=3.0, attack_ms=16.0, release_ms=120.0),
        ]
    )
    bass_proc = match_lufs(apply_board(bass, sr, bass_board), sr, plan.bass_target_lufs)

    chords_board = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=115.0),
            PeakFilter(cutoff_frequency_hz=2600.0, gain_db=-1.2, q=1.3),
            LowpassFilter(cutoff_frequency_hz=plan.chords_lowpass_hz),
            Compressor(threshold_db=-22.0, ratio=2.0, attack_ms=24.0, release_ms=150.0),
        ]
    )
    chords_proc = match_lufs(apply_board(chords, sr, chords_board), sr, plan.chords_target_lufs)

    logger.info("=== Step 3.4: Phrasing Automation, Lookahead Ducking & Shared Room Glue ===")
    bass_proc = kick_to_bass_sidechain(bass_proc, drums_proc, sr, duck_db=plan.kick_to_bass_duck_db)

    holds = vocal_map.get("sustained_emotional_holds", [])
    hold_curve = build_smooth_gain_curve(
        n_samples, sr, holds, delta_db=-plan.hold_drum_soften_db, fade_sec=0.50
    )
    drums_proc = ensure_stereo_f32(drums_proc * hold_curve[None, :])

    gaps = vocal_map.get("instrumental_gaps", [])
    gap_curve = build_smooth_gain_curve(n_samples, sr, gaps, delta_db=plan.gap_chords_lift_db, fade_sec=0.45)
    chords_proc = ensure_stereo_f32(chords_proc * gap_curve[None, :])

    clash_curve = build_harmonic_clash_duck_curve(sync_diag.get("all_windows", []), n_samples, sr)
    chords_proc = ensure_stereo_f32(chords_proc * clash_curve[None, :])

    chords_proc = vocal_mid_pocket(
        chords_proc, voc_proc, sr, duck_db=plan.vocal_pocket_duck_db, lookahead_ms=180.0
    )

    room_input = ensure_stereo_f32(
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
    room_glue = apply_board(room_input, sr, shared_room_board)

    logger.info("=== Step 3.5: Hybrid Adaptive AI Band Cleanup, Master Bus & -1.0 dBFS Ceiling ===")
    band_bus = ensure_stereo_f32(drums_proc + bass_proc + chords_proc)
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
        band_bus = ensure_stereo_f32(band_bus_cleaned)
        cleanup_report_dict = cleanup_rep.to_dict()
        logger.info("AI Cleanup [remix band_bus]: %s", cleanup_rep.summary())
    summed = ensure_stereo_f32(voc_proc + band_bus + room_glue)
    pre_glue_lufs = min(plan.master_target_lufs - 0.8, -13.5)
    summed = match_lufs(summed, sr, pre_glue_lufs, max_gain_db=6.0)

    master_glue = Pedalboard(
        [
            HighpassFilter(cutoff_frequency_hz=26.0),
            Compressor(threshold_db=-18.0, ratio=1.8, attack_ms=28.0, release_ms=150.0),
            HighShelfFilter(cutoff_frequency_hz=11000.0, gain_db=0.6),
        ]
    )
    mastered = apply_board(summed, sr, master_glue)
    mastered = match_lufs(mastered, sr, plan.master_target_lufs, max_gain_db=10.0)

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
        mastered = apply_board(mastered, sr, ceiling_board)
        post_peak = float(np.max(np.abs(mastered))) if mastered.size else 0.0
        if post_peak > ceiling_lin:
            mastered = ensure_stereo_f32(mastered * (ceiling_lin / post_peak))

    final_lufs = float(pyln.Meter(sr).integrated_loudness(mastered.T.astype(np.float64)))
    final_peak_db = float(20.0 * np.log10(float(np.max(np.abs(mastered))) + 1e-12))

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    stem_label = output_name or f"{s1_dir.name}_{s2_dir.name}_studio_master"

    artifacts: Dict[str, Any] = {}
    mp3_path = export_mp3(mastered, sr, out_root / f"{stem_label}.mp3", bitrate=mp3_bitrate)
    artifacts["mp3"] = mp3_path
    if export_wav:
        artifacts["wav"] = save_wav(mastered, sr, out_root / f"{stem_label}.wav", subtype="PCM_24")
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
            embed_audio_tags(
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
    p.add_argument(
        "--no-clean-ai", action="store_true", default=False, help="Skip Hybrid Adaptive ACE-Step band cleanup"
    )
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%H:%M:%S",
    )
    args = parse_args()
    mix_and_master_track(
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
