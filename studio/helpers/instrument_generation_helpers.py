"""Helper functions used by studio.pipeline.instrument_generation."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import librosa
import numpy as np
import pyloudnorm as pyln
import requests

from studio.models.audio_analysis_models import AudioDNA
from studio.pipeline.audio_analysis import analyze_audio
from studio.pipeline.audio_io import sanitize_audio, save_wav
from studio.services.acestep_client import AceStepClient

logger = logging.getLogger("step2-instruments")


def check_acestep_models(base_url: str) -> Tuple[bool, List[str]]:
    """Delegates ACE-Step health & model discovery to studio.services.acestep_client."""
    return AceStepClient(base_url).check_models()


def craft_arrangement_prompt(
    user_prompt: str,
    song_dna: AudioDNA,
    ref_dna: Optional[AudioDNA],
    instruments: str,
    ollama_url: str,
    model_name: str,
    use_llm: bool,
) -> str:
    """
    Uses Ollama to translate your prompt + Reference Style DNA (idea only, never copied audio)
    into a clean ACE-Step arrangement prompt, then immediately unloads Ollama to free RAM.
    """
    ref_note = (
        f"Reference feel inspiration (tonal energy only, do not copy): "
        f"{ref_dna.tonal_feel}, target loudness feel around {ref_dna.integrated_lufs} LUFS."
        if ref_dna
        else "No external reference."
    )

    fallback = (
        f"{user_prompt.strip()}, studio-quality cohesive arrangement featuring {instruments}, "
        f"warm deep sub bass, crisp solid kick and soft percussion, smooth harmonic chords in {song_dna.key}, "
        "wide open mid-range space for lead vocal, calm natural flow, no harsh synths, no siren risers"
    )

    if not use_llm:
        return fallback

    sys_prompt = (
        "You are a senior music producer writing a single concise style caption (max 45 words) "
        "for an AI backing-band generator (ACE-Step 1.5).\n"
        f"User request: {user_prompt}\n"
        f"Instruments to focus on: {instruments}\n"
        f"Song key & tempo: {song_dna.key}, ~{song_dna.bpm} BPM\n"
        f"{ref_note}\n"
        "Rules:\n"
        "- Focus strictly on crisp, solid, natural, stress-relieving studio instrumentation.\n"
        "- Leave clear mid-range space for a human singer.\n"
        "- Explicitly avoid harsh lead synths, siren risers, or chaotic EDM breakdowns.\n"
        "- Output ONLY the single-line music style caption, no quotes or commentary."
    )
    try:
        resp = requests.post(
            f"{ollama_url.rstrip('/')}/api/generate",
            json={
                "model": model_name,
                "prompt": sys_prompt,
                "stream": False,
                "keep_alive": 0,  # Immediately unload Ollama from unified RAM before ACE-Step runs
                "options": {"temperature": 0.35},
            },
            timeout=35,
        )
        resp.raise_for_status()
        caption = str(resp.json().get("response", "")).strip().strip('"').strip("'")
        if caption:
            logger.info(
                "Ollama crafted arrangement caption (and unloaded from RAM): %s",
                caption,
            )
            return caption
    except requests.RequestException as exc:
        logger.warning(
            "Ollama prompt helper unavailable (%s); using clean structured caption.",
            exc,
        )

    return fallback


def stringify_form(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def submit_acestep_job(
    base_url: str,
    payload: Dict[str, Any],
    src_audio_path: Path,
    dest_wav: Path,
    timeout_sec: int = 900,
) -> Path:
    root = base_url.rstrip("/")
    form_data = {k: stringify_form(v) for k, v in payload.items() if v is not None}

    with open(src_audio_path, "rb") as f:
        resp = requests.post(
            f"{root}/release_task",
            data=form_data,
            files={"src_audio": (src_audio_path.name, f, "audio/wav")},
            timeout=90,
        )
    resp.raise_for_status()
    body = resp.json()
    task_id = (
        (body.get("data") or {}).get("task_id") if isinstance(body.get("data"), dict) else body.get("task_id")
    )
    if not task_id:
        raise RuntimeError(f"ACE-Step /release_task failed to return task_id: {body}")

    logger.info(
        "ACE-Step task submitted (id=%s, mode=%s)...",
        task_id[:8],
        payload.get("task_type"),
    )
    t0 = time.time()
    last_log = t0

    while time.time() - t0 < timeout_sec:
        q = requests.post(f"{root}/query_result", json={"task_id_list": [task_id]}, timeout=30)
        q.raise_for_status()
        items = q.json().get("data") or []
        if items:
            info = items[0]
            status = int(info.get("status", 0))
            if status == 2:
                raise RuntimeError(f"ACE-Step generation failed: {info}")
            if status == 1:
                raw_res = info.get("result")
                res_list = json.loads(raw_res) if isinstance(raw_res, str) else (raw_res or [])
                if not res_list or not res_list[0].get("file"):
                    raise RuntimeError(f"ACE-Step returned empty file result: {info}")
                rel_url = res_list[0]["file"]
                dl_url = rel_url if rel_url.startswith("http") else f"{root}{rel_url}"
                dl = requests.get(dl_url, timeout=120)
                dl.raise_for_status()
                dest_wav.parent.mkdir(parents=True, exist_ok=True)
                dest_wav.write_bytes(dl.content)
                logger.info(
                    "Downloaded ACE-Step arrangement -> '%s' in %ds",
                    dest_wav,
                    int(time.time() - t0),
                )
                return dest_wav

        if time.time() - last_log >= 10.0:
            logger.info("ACE-Step working (%ds elapsed)...", int(time.time() - t0))
            last_log = time.time()
        time.sleep(2.0)

    raise TimeoutError(f"ACE-Step task {task_id} timed out after {timeout_sec}s.")


def fit_exact_length(audio: np.ndarray, target_samples: int) -> np.ndarray:
    clean = sanitize_audio(audio)
    if clean.shape[1] == target_samples:
        return clean
    out = np.zeros((2, target_samples), dtype=np.float32)
    n = min(clean.shape[1], target_samples)
    out[:, :n] = clean[:, :n]
    return out


def chroma_similarity(a: np.ndarray, b: np.ndarray, sr: int) -> float:
    """Measures harmonic alignment (0.0 to 1.0) between an instrument stem and the original song."""
    ma = np.mean(sanitize_audio(a), axis=0)
    mb = np.mean(sanitize_audio(b), axis=0)
    n = min(ma.shape[0], mb.shape[0])
    if n < sr or float(np.max(np.abs(ma))) < 1e-4 or float(np.max(np.abs(mb))) < 1e-4:
        return 0.0
    ca = np.mean(librosa.feature.chroma_cqt(y=ma[:n], sr=sr, hop_length=2048), axis=1)
    cb = np.mean(librosa.feature.chroma_cqt(y=mb[:n], sr=sr, hop_length=2048), axis=1)
    denom = float(np.linalg.norm(ca) * np.linalg.norm(cb)) + 1e-9
    return round(float(np.dot(ca, cb) / denom), 3)


def verify_instrument(
    name: str,
    stem_audio: np.ndarray,
    ref_song_audio: np.ndarray,
    song_dna: AudioDNA,
    sr: int,
) -> Dict[str, Any]:
    clean = sanitize_audio(stem_audio)
    dna = analyze_audio(clean, sr)
    peak = float(np.max(np.abs(clean)))
    rms = float(np.sqrt(np.mean(clean**2) + 1e-12))

    # Measure 2-4 kHz harshness ratio (helps Step 3 tame ear fatigue)
    mono = np.mean(clean, axis=0)
    spec = np.abs(librosa.stft(mono, n_fft=2048, hop_length=512)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    harsh_p = float(np.mean(spec[(freqs >= 2000.0) & (freqs <= 4200.0), :])) + 1e-12
    full_p = float(np.mean(spec[(freqs >= 40.0) & (freqs <= 12000.0), :])) + 1e-12
    harsh_ratio_db = round(float(10.0 * np.log10(harsh_p / full_p)), 2)

    harmonic_sim = chroma_similarity(clean, ref_song_audio, sr) if name in ("bass", "chords") else None

    # Tempo lock delta allowing half/double-time match
    bpm_delta = None
    if name == "drums" and song_dna.bpm > 45.0 and dna.bpm > 45.0:
        diffs = [abs(dna.bpm * m - song_dna.bpm) for m in (0.5, 1.0, 2.0)]
        bpm_delta = round(min(diffs), 2)

    warnings: List[str] = []
    status = "PASS"

    if rms < 2e-3 or dna.integrated_lufs < -42.0:
        status = "FAIL"
        warnings.append(
            f"'{name}' stem is nearly silent ({dna.integrated_lufs} LUFS) — regenerate or adjust prompt."
        )
    if peak > 0.995:
        warnings.append("Peaks near 0 dBFS; Step 3 will trim headroom.")
    if harmonic_sim is not None and harmonic_sim < 0.62:
        status = "WARN" if status == "PASS" else status
        warnings.append(
            f"Low harmonic similarity ({harmonic_sim:.2f}) vs original song — check for key clash by ear."
        )
    if bpm_delta is not None and bpm_delta > 4.5:
        status = "WARN" if status == "PASS" else status
        warnings.append(f"Drum BPM ({dna.bpm}) differs from song ({song_dna.bpm}) by {bpm_delta} BPM.")
    if name == "chords" and harsh_ratio_db > 3.0:
        warnings.append(
            f"Bright/harsh upper-mids ({harsh_ratio_db:+.1f} dB); Step 3 should apply gentle vocal pocket."
        )

    if status == "PASS" and warnings:
        status = "WARN"

    return {
        "instrument": name,
        "status": status,
        "lufs": dna.integrated_lufs,
        "detected_bpm": dna.bpm,
        "detected_key": dna.key,
        "bpm_delta_vs_song": bpm_delta,
        "harmonic_match_score": harmonic_sim,
        "harsh_2_4khz_db": harsh_ratio_db,
        "warnings": warnings,
    }


def save_rough_audition(
    vocals_dry: np.ndarray,
    drums: np.ndarray,
    bass: np.ndarray,
    chords: np.ndarray,
    sr: int,
    dest_wav: Path,
) -> Path:
    """Quick, clean rough balance so you can ear-verify Step 2 before Step 3 mastering."""

    def _match_lufs(arr: np.ndarray, target_lufs: float) -> np.ndarray:
        if float(np.max(np.abs(arr))) < 1e-4:
            return arr
        try:
            cur = float(pyln.Meter(sr).integrated_loudness(arr.T))
            if np.isfinite(cur) and cur > -60.0:
                gain = 10.0 ** (np.clip(target_lufs - cur, -18.0, 12.0) / 20.0)
                return arr * float(gain)
        except Exception:
            pass
        return arr

    v = _match_lufs(vocals_dry, -16.0)
    d = _match_lufs(drums, -20.5)
    b = _match_lufs(bass, -21.0)
    c = _match_lufs(chords, -23.5)

    mix = sanitize_audio(v + d + b + c)
    peak = float(np.max(np.abs(mix)))
    if peak > 0.92:
        mix = mix * (0.92 / peak)
    save_wav(mix, sr, dest_wav, subtype="PCM_24")
    return dest_wav
