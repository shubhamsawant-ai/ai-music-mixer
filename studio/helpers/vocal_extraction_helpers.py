"""Helper functions used by studio.pipeline.vocal_extraction."""

from __future__ import annotations

import gc
import inspect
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

from studio.pipeline.audio_io import sanitize_audio

logger = logging.getLogger("step1-vocal-studio")


def free_memory() -> None:
    gc.collect()
    if torch.backends.mps.is_available():
        try:
            torch.mps.empty_cache()
        except Exception:
            pass


def build_separator(output_dir: Path, model_cache_dir: Path, sample_rate: int = 44100):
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


def pick_stem_files(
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


def run_roformer_pass(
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
        sep = build_separator(tmp_path, model_cache_dir=model_cache_dir, sample_rate=sample_rate)
        logger.info("Loading model: %s", model_filename)
        sep.load_model(model_filename=model_filename)
        out_files = sep.separate(str(input_wav))

        primary, secondary = pick_stem_files(out_files, tmp_path, primary_keywords)
        dest_primary.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(primary, dest_primary)
        saved_secondary = None
        if secondary and secondary.exists():
            shutil.copy2(secondary, dest_secondary)
            saved_secondary = dest_secondary

        del sep
        free_memory()
        return dest_primary, saved_secondary


def detect_vocal_activity_and_holds(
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
                active_segments.append({"start": round(seg_start, 2), "end": round(seg_end, 2)})
            in_seg = False
    if in_seg:
        active_segments.append({"start": round(seg_start, 2), "end": round(duration, 2)})

    silent_gaps: List[Dict[str, float]] = []
    cursor = 0.0
    for seg in active_segments:
        if seg["start"] - cursor >= 1.5:
            silent_gaps.append({"start": round(cursor, 2), "end": round(seg["start"], 2)})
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


def transcribe_lyrics(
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
    free_memory()
    return detected_lang, lines


def compute_qa_report(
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
        warnings.append("Dry vocal is nearly silent — de-reverb model may have over-stripped heavy reverb.")
    if dry_peak > 0.99:
        warnings.append("Dry vocal approaches 0 dBFS clipping; apply gentle headroom trim in mixing.")
    if low_bleed_db > -12.0:
        warnings.append(
            f"Noticeable sub-85Hz bleed ({low_bleed_db} dB vs vocal band); high-pass at 95-110 Hz recommended."
        )
    if not lyric_lines:
        warnings.append("No clear lyrics transcribed (instrumental slice or very faint vocals).")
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
