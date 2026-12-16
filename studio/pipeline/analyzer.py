from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict

import librosa
import numpy as np
import pyloudnorm as pyln
from pydantic import BaseModel, Field

from studio.pipeline.audio_io import load_audio, sanitize_audio

logger = logging.getLogger(__name__)

PITCH_CLASSES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_MAJOR_PROFILE = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
    dtype=np.float32,
)
_MINOR_PROFILE = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
    dtype=np.float32,
)
_MAJOR_PROFILE /= np.linalg.norm(_MAJOR_PROFILE)
_MINOR_PROFILE /= np.linalg.norm(_MINOR_PROFILE)


class AudioDNA(BaseModel):
    duration_sec: float = 0.0
    bpm: float = 100.0
    first_beat_sec: float = 0.0
    key: str = "Unknown"
    key_root_pc: int = 0
    key_mode: str = "minor"
    key_confidence: float = 0.0
    integrated_lufs: float = -16.0
    crest_factor_db: float = 10.0
    band_db: Dict[str, float] = Field(default_factory=dict)
    tonal_feel: str = "balanced"


def detect_key(audio: np.ndarray, sr: int) -> tuple[str, int, str, float]:
    mono = np.mean(sanitize_audio(audio), axis=0)
    if mono.shape[0] < sr or float(np.max(np.abs(mono))) < 1e-4:
        return "Unknown", 0, "minor", 0.0

    max_samps = int(90 * sr)
    if mono.shape[0] > max_samps:
        start = (mono.shape[0] - max_samps) // 2
        mono = mono[start : start + max_samps]

    try:
        chroma = np.mean(
            librosa.feature.chroma_cqt(y=mono, sr=sr, hop_length=2048), axis=1
        ).astype(np.float32)
        norm = float(np.linalg.norm(chroma))
        if norm < 1e-6:
            return "Unknown", 0, "minor", 0.0
        vec = chroma / norm

        best_score, best_root, best_mode = -1.0, 0, "minor"
        for root in range(12):
            for mode_name, prof in (
                ("major", _MAJOR_PROFILE),
                ("minor", _MINOR_PROFILE),
            ):
                score = float(np.dot(vec, np.roll(prof, root)))
                if score > best_score:
                    best_score, best_root, best_mode = score, root, mode_name

        return (
            f"{PITCH_CLASSES[best_root]} {best_mode}",
            best_root,
            best_mode,
            round(best_score, 3),
        )
    except Exception as exc:
        logger.warning("Key detection skipped: %s", exc)
        return "Unknown", 0, "minor", 0.0


def detect_rhythm(audio: np.ndarray, sr: int) -> tuple[float, float, np.ndarray]:
    mono = np.mean(sanitize_audio(audio), axis=0)
    if mono.shape[0] < sr * 2 or float(np.max(np.abs(mono))) < 1e-4:
        return 100.0, 0.0, np.array([], dtype=np.float32)

    try:
        onset_env = librosa.onset.onset_strength(y=mono, sr=sr, hop_length=512)
        tempo, beat_frames = librosa.beat.beat_track(
            onset_envelope=onset_env, sr=sr, hop_length=512, trim=False
        )
        bpm = float(np.atleast_1d(tempo)[0])
        if not np.isfinite(bpm) or bpm < 45.0 or bpm > 210.0:
            bpm = 100.0
        beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=512).astype(
            np.float32
        )
        first_beat = float(beat_times[0]) if beat_times.size > 0 else 0.0
        return round(bpm, 2), round(first_beat, 3), beat_times
    except Exception as exc:
        logger.warning("Rhythm detection skipped: %s", exc)
        return 100.0, 0.0, np.array([], dtype=np.float32)


def analyze_audio(audio: np.ndarray, sr: int) -> AudioDNA:
    clean = sanitize_audio(audio)
    n = clean.shape[1]
    duration = round(n / float(sr), 2) if sr > 0 else 0.0
    mono = np.mean(clean, axis=0)

    peak = float(np.max(np.abs(clean))) if n > 0 else 0.0
    rms = float(np.sqrt(np.mean(clean**2))) if n > 0 else 0.0
    crest = round(
        max(0.0, 20.0 * np.log10(peak + 1e-12) - 20.0 * np.log10(rms + 1e-12)), 2
    )

    lufs = -16.0
    if peak >= 1e-4 and n >= sr // 4:
        try:
            val = float(pyln.Meter(sr).integrated_loudness(clean.T))
            if np.isfinite(val):
                lufs = round(val, 2)
        except Exception:
            pass

    bands = {"sub_low": -90.0, "low_mid": -90.0, "high_mid": -90.0, "air": -90.0}
    if n >= 2048 and peak >= 1e-4:
        spec = np.abs(librosa.stft(mono, n_fft=2048, hop_length=512)) ** 2
        freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
        for name, (lo, hi) in {
            "sub_low": (25.0, 140.0),
            "low_mid": (140.0, 750.0),
            "high_mid": (750.0, 4800.0),
            "air": (4800.0, 15000.0),
        }.items():
            mask = (freqs >= lo) & (freqs < hi)
            bands[name] = round(
                float(10.0 * np.log10(float(np.mean(spec[mask, :])) + 1e-12)), 2
            )

    bpm, first_beat, _ = detect_rhythm(clean, sr)
    key_label, root_pc, mode, conf = detect_key(clean, sr)

    # Human-readable tonal feel summary (used as an "idea" for Ollama, never copied audio)
    feels = []
    if bands["sub_low"] - bands["high_mid"] > 6.0:
        feels.append("warm deep bass")
    if bands["air"] > -45.0:
        feels.append("crisp bright top-end")
    else:
        feels.append("smooth soft highs")
    if crest >= 11.0:
        feels.append("open natural dynamics")
    else:
        feels.append("tight punchy loudness")

    return AudioDNA(
        duration_sec=duration,
        bpm=bpm,
        first_beat_sec=first_beat,
        key=key_label,
        key_root_pc=root_pc,
        key_mode=mode,
        key_confidence=conf,
        integrated_lufs=lufs,
        crest_factor_db=crest,
        band_db=bands,
        tonal_feel=", ".join(feels),
    )


def analyze_file(path: Path, target_sr: int = 44100) -> AudioDNA:
    """Extracts pure numeric style DNA from a file (used for --reference ideas without copying audio)."""
    audio, sr = load_audio(Path(path), target_sr=target_sr)
    return analyze_audio(audio, sr=sr)
