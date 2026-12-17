from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from studio.constants.vocal_extraction_constants import DEREVERB_FALLBACK_MODEL, DEREVERB_MODEL, VOCAL_MODEL
from studio.helpers.vocal_extraction_helpers import (
    compute_qa_report,
    detect_vocal_activity_and_holds,
    run_roformer_pass,
    transcribe_lyrics,
)
from studio.pipeline.audio_io import load_audio, sanitize_audio, save_wav

logger = logging.getLogger("step1-vocal-studio")


def extract_vocals(
    input_path: Path,
    vocal_root: Path = Path("vocal"),
    start_sec: float = 0.0,
    duration_sec: Optional[float] = None,
    language: Optional[str] = None,
    whisper_size: str = "small",
    skip_lyrics: bool = False,
    force: bool = False,
) -> Path:
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"Input file not found: {src}")

    sr = 44100
    slice_tag = f"_{int(start_sec)}s_{int(duration_sec)}s" if duration_sec else ""
    track_dir = Path(vocal_root) / f"{src.stem}{slice_tag}"
    track_dir.mkdir(parents=True, exist_ok=True)
    model_cache = Path(".model_cache/audio_separator").resolve()
    model_cache.mkdir(parents=True, exist_ok=True)

    source_clip_wav = track_dir / "source_clip.wav"
    vocals_raw_wav = track_dir / "vocals_raw.wav"
    instrumental_wav = track_dir / "instrumental.wav"
    vocals_dry_wav = track_dir / "vocals_dry.wav"
    reverb_tail_wav = track_dir / "vocals_reverb_removed.wav"
    vocal_map_json = track_dir / "vocal_map.json"

    # 1. Load & slice source audio
    logger.info("=== Step 1.1: Preparing Audio Slice ('%s') ===", src.name)
    full_audio, sr = load_audio(src, target_sr=sr)
    s_idx = int(max(0.0, start_sec) * sr)
    e_idx = int((start_sec + duration_sec) * sr) if duration_sec else full_audio.shape[1]
    clip = sanitize_audio(full_audio[:, s_idx : min(e_idx, full_audio.shape[1])])
    if clip.shape[1] < sr * 2:
        raise ValueError("Selected audio slice is shorter than 2 seconds.")
    save_wav(clip, sr, source_clip_wav, subtype="PCM_24")
    logger.info("Saved source slice (%.1fs) -> '%s'", clip.shape[1] / sr, source_clip_wav)

    # 2. BS-RoFormer Vocal Separation
    if force or not vocals_raw_wav.exists() or not instrumental_wav.exists():
        logger.info("=== Step 1.2: BS-RoFormer Vocal Extraction ===")
        run_roformer_pass(
            input_wav=source_clip_wav,
            model_filename=VOCAL_MODEL,
            primary_keywords=("vocal", "vocals"),
            dest_primary=vocals_raw_wav,
            dest_secondary=instrumental_wav,
            model_cache_dir=model_cache,
            sample_rate=sr,
        )
    else:
        logger.info("Reusing cached '%s'", vocals_raw_wav)

    # 3. MelBand RoFormer De-Reverb + De-Echo
    used_dereverb_model = DEREVERB_MODEL
    if force or not vocals_dry_wav.exists():
        logger.info("=== Step 1.3: AI De-Reverb & De-Echo ===")
        run_roformer_pass(
            input_wav=vocals_raw_wav,
            model_filename=DEREVERB_MODEL,
            primary_keywords=(
                "dry",
                "noreverb",
                "no_reverb",
                "no reverb",
                "no_echo",
                "no echo",
            ),
            dest_primary=vocals_dry_wav,
            dest_secondary=reverb_tail_wav,
            model_cache_dir=model_cache,
            sample_rate=sr,
        )

        dry_check, _ = load_audio(vocals_dry_wav, target_sr=sr)
        if float(np.sqrt(np.mean(dry_check**2))) < 2e-3:
            logger.warning(
                "Primary de-reverb over-stripped heavy reverb; auto-retrying with %s...",
                DEREVERB_FALLBACK_MODEL,
            )
            used_dereverb_model = DEREVERB_FALLBACK_MODEL
            run_roformer_pass(
                input_wav=vocals_raw_wav,
                model_filename=DEREVERB_FALLBACK_MODEL,
                primary_keywords=("noreverb", "no_reverb", "no reverb", "dry"),
                dest_primary=vocals_dry_wav,
                dest_secondary=reverb_tail_wav,
                model_cache_dir=model_cache,
                sample_rate=sr,
            )
    else:
        logger.info("Reusing cached '%s'", vocals_dry_wav)

    # Physics sanity guard: dry vocal always carries more energy than the stripped reverb tail
    if vocals_dry_wav.exists() and reverb_tail_wav.exists():
        d_chk, _ = load_audio(vocals_dry_wav, target_sr=sr)
        r_chk, _ = load_audio(reverb_tail_wav, target_sr=sr)
        if float(np.sqrt(np.mean(d_chk**2))) < float(np.sqrt(np.mean(r_chk**2))) * 0.85:
            logger.warning("Detected inverted de-reverb stem order; auto-swapping dry vocal and reverb tail.")
            tmp_swap = track_dir / "_swap_tmp.wav"
            vocals_dry_wav.rename(tmp_swap)
            reverb_tail_wav.rename(vocals_dry_wav)
            tmp_swap.rename(reverb_tail_wav)

    # 4. Vocal Phrasing, Lyrics & QA Verification Gate
    logger.info("=== Step 1.4: Lyrics, Phrasing & QA Verification ===")
    raw_voc_audio, _ = load_audio(vocals_raw_wav, target_sr=sr)
    dry_voc_audio, _ = load_audio(vocals_dry_wav, target_sr=sr)
    rev_audio = load_audio(reverb_tail_wav, target_sr=sr)[0] if reverb_tail_wav.exists() else None

    active_segs, silent_gaps, holds = detect_vocal_activity_and_holds(dry_voc_audio, sr)

    detected_lang = language or "skipped"
    lyric_lines: List[Dict[str, Any]] = []
    if not skip_lyrics:
        detected_lang, lyric_lines = transcribe_lyrics(
            dry_voc_audio,
            sr=sr,
            language=language,
            whisper_model_size=whisper_size,
        )

    qa = compute_qa_report(
        raw_vocal=raw_voc_audio,
        dry_vocal=dry_voc_audio,
        reverb_removed=rev_audio,
        sr=sr,
        active_segments=active_segs,
        lyric_lines=lyric_lines,
    )

    report = {
        "source_file": str(src),
        "slice": {"start_sec": start_sec, "duration_sec": round(clip.shape[1] / sr, 2)},
        "models": {
            "vocal_separator": VOCAL_MODEL,
            "dereverb_echo": used_dereverb_model,
            "lyrics_asr": None if skip_lyrics else f"faster-whisper-{whisper_size}",
        },
        "artifacts": {
            "source_clip": str(source_clip_wav),
            "vocals_raw": str(vocals_raw_wav),
            "vocals_dry": str(vocals_dry_wav),
            "vocals_reverb_removed": str(reverb_tail_wav) if reverb_tail_wav.exists() else None,
            "instrumental": str(instrumental_wav),
        },
        "qa_gate_1": qa,
        "detected_language": detected_lang,
        "vocal_active_segments": active_segs,
        "instrumental_gaps": silent_gaps,
        "sustained_emotional_holds": holds,
        "lyrics": lyric_lines,
    }
    vocal_map_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n" + "=" * 62)
    print(f"STEP 1 VERIFICATION GATE : [{qa['gate_status']}]")
    print("=" * 62)
    print(f"Dry Vocal File           : {vocals_dry_wav}")
    print(f"Dry Vocal Loudness/Peak  : {qa['dry_vocal_lufs']} LUFS | {qa['dry_vocal_peak_dbfs']} dBFS")
    print(f"Echo/Reverb Stripped     : {qa['reverb_echo_stripped_ratio'] * 100:.1f}% of raw vocal energy")
    print(f"Sub-85Hz Bleed           : {qa['sub_85hz_bleed_db']} dB (lower = cleaner)")
    print(
        f"Vocal Coverage           : {qa['vocal_active_sec']}s / {qa['duration_sec']}s ({qa['vocal_coverage_pct']}%)"
    )
    print(f"Sustained Holds Found    : {len(holds)} | Instrumental Gaps: {len(silent_gaps)}")
    print(f"Detected Language        : {detected_lang} | Lyric Lines: {len(lyric_lines)}")
    if qa["warnings"]:
        print("Warnings:")
        for w in qa["warnings"]:
            print(f"  - {w}")
    if lyric_lines:
        print("\nTranscribed Lyrics Preview:")
        for line in lyric_lines[:8]:
            print(f"  [{line['start']:5.2f}s -> {line['end']:5.2f}s] {line['text']}")
    print(f"\nFull verification map saved to: {vocal_map_json}\n")
    return vocal_map_json


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Step 1: BS-RoFormer Separation + De-Echo + Lyrics & QA Verification"
    )
    p.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Path to song (e.g., input/my_song_clean.mp3)",
    )
    p.add_argument(
        "--start",
        type=float,
        default=0.0,
        help="Start offset in seconds (use 32 for fast chorus test).",
    )
    p.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Optional slice length in seconds (e.g., 45).",
    )
    p.add_argument(
        "--lang",
        type=str,
        default=None,
        help="Optional language hint for Whisper (e.g., hi or en).",
    )
    p.add_argument(
        "--whisper-size",
        type=str,
        default="small",
        choices=["tiny", "base", "small", "medium"],
    )
    p.add_argument("--skip-lyrics", action="store_true", default=False)
    p.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Re-run even if cached stems exist.",
    )
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%H:%M:%S",
    )
    args = parse_args()
    extract_vocals(
        input_path=args.input,
        start_sec=args.start,
        duration_sec=args.duration,
        language=args.lang,
        whisper_size=args.whisper_size,
        skip_lyrics=args.skip_lyrics,
        force=args.force,
    )
