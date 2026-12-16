from __future__ import annotations

import argparse
import gc
import inspect
import json
import logging
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import librosa
import numpy as np
import pyloudnorm as pyln
import torch

from studio.pipeline.audio_io import load_audio, sanitize_audio, save_wav

logger = logging.getLogger("step1-vocal-studio")

VOCAL_MODEL = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
DEREVERB_MODEL = "dereverb-echo_mel_band_roformer_sdr_13.4843_v2.ckpt"
DEREVERB_FALLBACK_MODEL = "dereverb_mel_band_roformer_anvuew_sdr_19.1729.ckpt"


def _free_memory() -> None:
    gc.collect()
    if torch.backends.mps.is_available():
        try:
            torch.mps.empty_cache()
        except Exception:
            pass


def _build_separator(output_dir: Path, model_cache_dir: Path, sample_rate: int = 44100):
    try:
        import beartype
        beartype.beartype = lambda fn, *args, **kwargs: fn
    except Exception:
        pass
    from audio_separator.separator import Separator

    sig = inspect.signature(Separator.__init__).parameters
    kwargs: Dict[str, Any] = {
        "output_dir": str(output_dir),
        "output_format": "WAV",
        "sample_rate": sample_rate,
    }
    if "model_file_dir" in sig:
        kwargs["model_file_dir"] = str(model_cache_dir)
    if "use_soundfile" in sig:
        kwargs["use_soundfile"] = True
    if "use_native_fp16" in sig and torch.backends.mps.is_available():
        kwargs["use_native_fp16"] = True
    if "normalization_threshold" in sig:
        kwargs["normalization_threshold"] = 0.95

    return Separator(**kwargs)


def _pick_stem_files(
    generated_files: List[str],
    work_dir: Path,
    primary_keywords: Tuple[str, ...],
) -> Tuple[Path, Optional[Path]]:
    """Matches ONLY the stem tag inside parentheses _(Stem)_ so model names never fool it."""
    paths: List[Path] = []
    for f in generated_files:
        p = Path(f)
        if not p.is_absolute():
            p = work_dir / p
        if p.exists():
            paths.append(p)

    if not paths:
        raise FileNotFoundError(f"audio-separator produced no files in {work_dir}")

    norm_targets = {re.sub(r"[\s_-]+", "", kw.lower()) for kw in primary_keywords}

    primary: Optional[Path] = None
    for p in paths:
        tags = re.findall(r"\(([^)]+)\)", p.stem)
        stem_tag = re.sub(r"[\s_-]+", "", tags[-1].lower()) if tags else ""
        if stem_tag in norm_targets:
            primary = p
            break

    if primary is None:
        primary = paths[0]

    secondary = next((p for p in paths if p != primary), None)
    return primary, secondary


def _run_roformer_pass(
    input_wav: Path,
    model_filename: str,
    primary_keywords: Tuple[str, ...],
    dest_primary: Path,
    dest_secondary: Path,
    model_cache_dir: Path,
    sample_rate: int = 44100,
) -> Tuple[Path, Optional[Path]]:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        sep = _build_separator(
            tmp_path, model_cache_dir=model_cache_dir, sample_rate=sample_rate
        )
        logger.info("Loading model: %s", model_filename)
        sep.load_model(model_filename=model_filename)
        out_files = sep.separate(str(input_wav))

        primary, secondary = _pick_stem_files(out_files, tmp_path, primary_keywords)
        dest_primary.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(primary, dest_primary)
        saved_secondary = None
        if secondary and secondary.exists():
            shutil.copy2(secondary, dest_secondary)
            saved_secondary = dest_secondary

        del sep
        _free_memory()
        return dest_primary, saved_secondary


def _detect_vocal_activity_and_holds(
    dry_vocal: np.ndarray,
    sr: int,
) -> Tuple[List[Dict[str, float]], List[Dict[str, float]], List[Dict[str, float]]]:
    """
    Detects:
      - active_segments: where the singer is singing
      - silent_gaps: instrumental breaks >= 1.5s
      - sustained_holds: long continuous vocal notes >= 1.4s (where drums should soften/breathe)
    """
    mono = np.mean(sanitize_audio(dry_vocal), axis=0)
    duration = mono.shape[0] / float(sr)
    if duration < 0.5:
        return [], [], []

    hop = 512
    rms = librosa.feature.rms(y=mono, frame_length=2048, hop_length=hop)[0]
    times = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=hop)

    peak_rms = float(np.percentile(rms, 95))
    if peak_rms < 1e-4:
        return [], [{"start": 0.0, "end": round(duration, 2)}], []

    thresh = max(peak_rms * 0.10, 0.004)
    is_active = rms >= thresh

    active_segments: List[Dict[str, float]] = []
    in_seg = False
    seg_start = 0.0
    for i, flag in enumerate(is_active):
        if flag and not in_seg:
            seg_start = float(times[i])
            in_seg = True
        elif not flag and in_seg:
            seg_end = float(times[i])
            if active_segments and seg_start - active_segments[-1]["end"] < 0.25:
                active_segments[-1]["end"] = round(seg_end, 2)
            elif seg_end - seg_start >= 0.25:
                active_segments.append(
                    {"start": round(seg_start, 2), "end": round(seg_end, 2)}
                )
            in_seg = False
    if in_seg:
        active_segments.append(
            {"start": round(seg_start, 2), "end": round(duration, 2)}
        )

    silent_gaps: List[Dict[str, float]] = []
    cursor = 0.0
    for seg in active_segments:
        if seg["start"] - cursor >= 1.5:
            silent_gaps.append(
                {"start": round(cursor, 2), "end": round(seg["start"], 2)}
            )
        cursor = seg["end"]
    if duration - cursor >= 1.5:
        silent_gaps.append({"start": round(cursor, 2), "end": round(duration, 2)})

    hold_thresh = peak_rms * 0.32
    is_hold = rms >= hold_thresh
    sustained_holds: List[Dict[str, float]] = []
    in_hold = False
    h_start = 0.0
    for i, flag in enumerate(is_hold):
        if flag and not in_hold:
            h_start = float(times[i])
            in_hold = True
        elif not flag and in_hold:
            h_end = float(times[i])
            if h_end - h_start >= 1.4:
                sustained_holds.append(
                    {
                        "start": round(h_start, 2),
                        "end": round(h_end, 2),
                        "duration": round(h_end - h_start, 2),
                    }
                )
            in_hold = False
    if in_hold and (duration - h_start) >= 1.4:
        sustained_holds.append(
            {
                "start": round(h_start, 2),
                "end": round(duration, 2),
                "duration": round(duration - h_start, 2),
            }
        )

    return active_segments, silent_gaps, sustained_holds


def _transcribe_lyrics(
    dry_vocal_audio: np.ndarray,
    sr: int,
    language: Optional[str] = None,
    whisper_model_size: str = "small",
) -> Tuple[str, List[Dict[str, Any]]]:
    """Extracts line & word-level lyrics from the dry vocal via faster-whisper (bypasses PyAV)."""
    from faster_whisper import WhisperModel

    logger.info(
        "Running faster-whisper (%s) for lyrics & phrasing verification...",
        whisper_model_size,
    )
    mono = np.mean(sanitize_audio(dry_vocal_audio), axis=0).astype(np.float32)
    audio_16k = librosa.resample(mono, orig_sr=sr, target_sr=16000).astype(np.float32)

    model = WhisperModel(whisper_model_size, device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        audio_16k,
        language=language,
        word_timestamps=True,
        vad_filter=True,
        beam_size=5,
    )

    lines: List[Dict[str, Any]] = []
    for seg in segments:
        words = [
            {
                "word": w.word.strip(),
                "start": round(float(w.start), 2),
                "end": round(float(w.end), 2),
                "prob": round(float(w.probability), 2),
            }
            for w in (seg.words or [])
            if w.word.strip()
        ]
        if seg.text.strip():
            lines.append(
                {
                    "start": round(float(seg.start), 2),
                    "end": round(float(seg.end), 2),
                    "text": seg.text.strip(),
                    "words": words,
                }
            )

    detected_lang = getattr(info, "language", language or "unknown")
    del model
    _free_memory()
    return detected_lang, lines


def _compute_qa_report(
    raw_vocal: np.ndarray,
    dry_vocal: np.ndarray,
    reverb_removed: Optional[np.ndarray],
    sr: int,
    active_segments: List[Dict[str, float]],
    lyric_lines: List[Dict[str, Any]],
) -> Dict[str, Any]:
    raw_rms = float(np.sqrt(np.mean(raw_vocal**2) + 1e-12))
    dry_rms = float(np.sqrt(np.mean(dry_vocal**2) + 1e-12))
    dry_peak = float(np.max(np.abs(dry_vocal)))
    dry_peak_dbfs = round(float(20.0 * np.log10(dry_peak + 1e-12)), 2)

    dry_lufs = -70.0
    try:
        val = float(pyln.Meter(sr).integrated_loudness(dry_vocal.T))
        if np.isfinite(val):
            dry_lufs = round(val, 2)
    except Exception:
        pass

    reverb_removed_ratio = 0.0
    if reverb_removed is not None and reverb_removed.shape[1] > 0:
        rev_rms = float(np.sqrt(np.mean(reverb_removed**2) + 1e-12))
        reverb_removed_ratio = round(rev_rms / (raw_rms + 1e-12), 3)

    mono = np.mean(dry_vocal, axis=0)
    spec = np.abs(librosa.stft(mono, n_fft=2048, hop_length=512)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    low_power = float(np.mean(spec[freqs < 85.0, :])) + 1e-12
    voice_power = float(np.mean(spec[(freqs >= 200.0) & (freqs <= 3500.0), :])) + 1e-12
    low_bleed_db = round(float(10.0 * np.log10(low_power / voice_power)), 2)

    warnings: List[str] = []
    status = "PASS"

    if dry_rms < 1e-3 or dry_lufs < -42.0:
        status = "FAIL"
        warnings.append(
            "Dry vocal is nearly silent — de-reverb model may have over-stripped heavy reverb."
        )
    if dry_peak > 0.99:
        warnings.append(
            "Dry vocal approaches 0 dBFS clipping; apply gentle headroom trim in mixing."
        )
    if low_bleed_db > -12.0:
        warnings.append(
            f"Noticeable sub-85Hz bleed ({low_bleed_db} dB vs vocal band); high-pass at 95-110 Hz recommended."
        )
    if not lyric_lines:
        warnings.append(
            "No clear lyrics transcribed (instrumental slice or very faint vocals)."
        )
    if status == "PASS" and warnings:
        status = "WARN"

    duration = dry_vocal.shape[1] / float(sr)
    active_sec = sum(s["end"] - s["start"] for s in active_segments)

    return {
        "gate_status": status,
        "duration_sec": round(duration, 2),
        "vocal_active_sec": round(active_sec, 2),
        "vocal_coverage_pct": round(100.0 * active_sec / max(duration, 0.01), 1),
        "dry_vocal_lufs": dry_lufs,
        "dry_vocal_peak_dbfs": dry_peak_dbfs,
        "reverb_echo_stripped_ratio": reverb_removed_ratio,
        "sub_85hz_bleed_db": low_bleed_db,
        "lyric_lines_detected": len(lyric_lines),
        "warnings": warnings,
    }


def run_step1(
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
    e_idx = (
        int((start_sec + duration_sec) * sr) if duration_sec else full_audio.shape[1]
    )
    clip = sanitize_audio(full_audio[:, s_idx : min(e_idx, full_audio.shape[1])])
    if clip.shape[1] < sr * 2:
        raise ValueError("Selected audio slice is shorter than 2 seconds.")
    save_wav(clip, sr, source_clip_wav, subtype="PCM_24")
    logger.info(
        "Saved source slice (%.1fs) -> '%s'", clip.shape[1] / sr, source_clip_wav
    )

    # 2. BS-RoFormer Vocal Separation
    if force or not vocals_raw_wav.exists() or not instrumental_wav.exists():
        logger.info("=== Step 1.2: BS-RoFormer Vocal Extraction ===")
        _run_roformer_pass(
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
        _run_roformer_pass(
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
            _run_roformer_pass(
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
            logger.warning(
                "Detected inverted de-reverb stem order; auto-swapping dry vocal and reverb tail."
            )
            tmp_swap = track_dir / "_swap_tmp.wav"
            vocals_dry_wav.rename(tmp_swap)
            reverb_tail_wav.rename(vocals_dry_wav)
            tmp_swap.rename(reverb_tail_wav)

    # 4. Vocal Phrasing, Lyrics & QA Verification Gate
    logger.info("=== Step 1.4: Lyrics, Phrasing & QA Verification ===")
    raw_voc_audio, _ = load_audio(vocals_raw_wav, target_sr=sr)
    dry_voc_audio, _ = load_audio(vocals_dry_wav, target_sr=sr)
    rev_audio = (
        load_audio(reverb_tail_wav, target_sr=sr)[0]
        if reverb_tail_wav.exists()
        else None
    )

    active_segs, silent_gaps, holds = _detect_vocal_activity_and_holds(
        dry_voc_audio, sr
    )

    detected_lang = language or "skipped"
    lyric_lines: List[Dict[str, Any]] = []
    if not skip_lyrics:
        detected_lang, lyric_lines = _transcribe_lyrics(
            dry_voc_audio,
            sr=sr,
            language=language,
            whisper_model_size=whisper_size,
        )

    qa = _compute_qa_report(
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
            "vocals_reverb_removed": str(reverb_tail_wav)
            if reverb_tail_wav.exists()
            else None,
            "instrumental": str(instrumental_wav),
        },
        "qa_gate_1": qa,
        "detected_language": detected_lang,
        "vocal_active_segments": active_segs,
        "instrumental_gaps": silent_gaps,
        "sustained_emotional_holds": holds,
        "lyrics": lyric_lines,
    }
    vocal_map_json.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print("\n" + "=" * 62)
    print(f"STEP 1 VERIFICATION GATE : [{qa['gate_status']}]")
    print("=" * 62)
    print(f"Dry Vocal File           : {vocals_dry_wav}")
    print(
        f"Dry Vocal Loudness/Peak  : {qa['dry_vocal_lufs']} LUFS | {qa['dry_vocal_peak_dbfs']} dBFS"
    )
    print(
        f"Echo/Reverb Stripped     : {qa['reverb_echo_stripped_ratio'] * 100:.1f}% of raw vocal energy"
    )
    print(f"Sub-85Hz Bleed           : {qa['sub_85hz_bleed_db']} dB (lower = cleaner)")
    print(
        f"Vocal Coverage           : {qa['vocal_active_sec']}s / {qa['duration_sec']}s ({qa['vocal_coverage_pct']}%)"
    )
    print(
        f"Sustained Holds Found    : {len(holds)} | Instrumental Gaps: {len(silent_gaps)}"
    )
    print(
        f"Detected Language        : {detected_lang} | Lyric Lines: {len(lyric_lines)}"
    )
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
    run_step1(
        input_path=args.input,
        start_sec=args.start,
        duration_sec=args.duration,
        language=args.lang,
        whisper_size=args.whisper_size,
        skip_lyrics=args.skip_lyrics,
        force=args.force,
    )
