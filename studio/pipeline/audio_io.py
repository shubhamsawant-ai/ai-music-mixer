from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import soundfile as sf


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def sanitize_audio(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=0)
    elif arr.ndim == 2:
        # Ensure channels-first (C, N) where C <= N; transpose if (N, C) with C <= 8
        if arr.shape[0] > 8 and arr.shape[1] <= 8:
            arr = arr.T
        if arr.shape[0] == 1:
            arr = np.repeat(arr, 2, axis=0)
        elif arr.shape[0] > 2:
            arr = arr[:2, :]
    else:
        raise ValueError(f"Unsupported audio array shape: {arr.shape}")

    peak = float(np.max(np.abs(arr))) if arr.size > 0 else 0.0
    if peak > 4.0:
        arr = arr * (4.0 / peak)
    return np.ascontiguousarray(arr, dtype=np.float32)


def _decode_with_ffmpeg(file_path: Path, target_sr: int) -> np.ndarray:
    if not has_ffmpeg():
        raise RuntimeError(
            f"Cannot decode '{file_path.name}' without ffmpeg installed. "
            "Install ffmpeg (e.g., `brew install ffmpeg` or `sudo apt install ffmpeg`)."
        )

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_wav = Path(tmpdir) / "decoded.wav"
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(file_path),
            "-ac",
            "2",
            "-ar",
            str(target_sr),
            "-c:a",
            "pcm_f32le",
            str(tmp_wav),
        ]
        subprocess.run(cmd, check=True)
        data, _ = sf.read(str(tmp_wav), always_2d=True, dtype="float32")
        return sanitize_audio(data.T)


def load_audio(
    file_path: Path | str,
    target_sr: Optional[int] = 44100,
    mono: bool = False,
) -> Tuple[np.ndarray, int]:
    """Loads audio as float32 stereo (2, N) (or 1D if mono=True) with FFmpeg fallback."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")
    if path.suffix.lower() not in {".mp3", ".wav", ".flac", ".m4a", ".ogg"}:
        raise ValueError(f"Unsupported audio format '{path.suffix}' for file: {path}")

    resolved_sr = int(target_sr) if target_sr is not None else 44100

    if path.suffix.lower() in {".mp3", ".m4a", ".ogg"}:
        audio = _decode_with_ffmpeg(path, resolved_sr)
        out_sr = resolved_sr
    else:
        try:
            data, sr = sf.read(str(path), always_2d=True, dtype="float32")
            audio = sanitize_audio(data.T)
            out_sr = int(sr)
            if target_sr is not None and out_sr != resolved_sr and audio.shape[1] > 0:
                import librosa

                left = librosa.resample(audio[0], orig_sr=out_sr, target_sr=resolved_sr)
                right = librosa.resample(audio[1], orig_sr=out_sr, target_sr=resolved_sr)
                audio = sanitize_audio(np.stack([left, right], axis=0))
                out_sr = resolved_sr
        except Exception:
            audio = _decode_with_ffmpeg(path, resolved_sr)
            out_sr = resolved_sr

    if mono:
        return np.mean(audio, axis=0, dtype=np.float32), out_sr
    return audio, out_sr


def save_wav(
    audio: np.ndarray, sr: int, output_path: Path | str, subtype: str = "PCM_24"
) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    clean = np.clip(sanitize_audio(audio), -1.0, 1.0)
    sf.write(str(out), clean.T, samplerate=int(sr), subtype=subtype)
    return out


def export_mp3(
    audio: np.ndarray, sr: int, output_path: Path | str, bitrate: str = "320k"
) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    clean = np.clip(sanitize_audio(audio), -1.0, 1.0)

    if not has_ffmpeg():
        fallback_wav = out.with_suffix(".wav")
        save_wav(clean, sr, fallback_wav, subtype="PCM_16")
        raise RuntimeError(
            f"ffmpeg not found; wrote fallback WAV to '{fallback_wav}' instead of MP3 '{out}'."
        )

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_wav = Path(tmpdir) / "to_encode.wav"
        save_wav(clean, sr, tmp_wav, subtype="PCM_24")
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(tmp_wav),
            "-codec:a",
            "libmp3lame",
            "-b:a",
            str(bitrate),
            str(out),
        ]
        subprocess.run(cmd, check=True)

    return out
