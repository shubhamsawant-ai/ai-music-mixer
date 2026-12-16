from __future__ import annotations

import argparse
import gc
import json
import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import librosa
import numpy as np
import pyloudnorm as pyln
import requests

from studio.pipeline.analyzer import AudioDNA, analyze_audio, analyze_file
from studio.pipeline.audio_io import load_audio, sanitize_audio, save_wav
from studio.pipeline.stems import extract_stems
from studio.services.acestep_client import AceStepClient

logger = logging.getLogger("step2-instruments")


def _check_acestep_models(base_url: str) -> Tuple[bool, List[str]]:
    """Delegates ACE-Step health & model discovery to studio.services.acestep_client."""
    return AceStepClient(base_url).check_models()


def _craft_arrangement_prompt(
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


def _stringify_form(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def _submit_acestep_job(
    base_url: str,
    payload: Dict[str, Any],
    src_audio_path: Path,
    dest_wav: Path,
    timeout_sec: int = 900,
) -> Path:
    root = base_url.rstrip("/")
    form_data = {k: _stringify_form(v) for k, v in payload.items() if v is not None}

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
        (body.get("data") or {}).get("task_id")
        if isinstance(body.get("data"), dict)
        else body.get("task_id")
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
        q = requests.post(
            f"{root}/query_result", json={"task_id_list": [task_id]}, timeout=30
        )
        q.raise_for_status()
        items = q.json().get("data") or []
        if items:
            info = items[0]
            status = int(info.get("status", 0))
            if status == 2:
                raise RuntimeError(f"ACE-Step generation failed: {info}")
            if status == 1:
                raw_res = info.get("result")
                res_list = (
                    json.loads(raw_res) if isinstance(raw_res, str) else (raw_res or [])
                )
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


def _fit_exact_length(audio: np.ndarray, target_samples: int) -> np.ndarray:
    clean = sanitize_audio(audio)
    if clean.shape[1] == target_samples:
        return clean
    out = np.zeros((2, target_samples), dtype=np.float32)
    n = min(clean.shape[1], target_samples)
    out[:, :n] = clean[:, :n]
    return out


def _chroma_similarity(a: np.ndarray, b: np.ndarray, sr: int) -> float:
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


def _verify_instrument(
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

    harmonic_sim = (
        _chroma_similarity(clean, ref_song_audio, sr)
        if name in ("bass", "chords")
        else None
    )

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
        warnings.append(
            f"Drum BPM ({dna.bpm}) differs from song ({song_dna.bpm}) by {bpm_delta} BPM."
        )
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


def _save_rough_audition(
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


def run_step2(
    step1_dir: Path,
    user_prompt: str,
    reference_path: Optional[Path] = None,
    engine: str = "auto",
    instruments: str = "drums, bass, keyboard, guitar",
    cover_strength: float = 0.62,
    repair_track: Optional[str] = None,
    acestep_url: str = "http://127.0.0.1:8001",
    steps: Optional[int] = None,
    ollama_url: str = "http://localhost:11434",
    ollama_model: str = "llama3.1:8b",
    use_llm: bool = True,
    tag: str = "default",
    vocal_language: Optional[str] = None,
    cache_fingerprint: Optional[str] = None,
) -> Path:
    s1_dir = Path(step1_dir)
    vocal_map_path = s1_dir / "vocal_map.json"
    if not vocal_map_path.exists():
        raise FileNotFoundError(
            f"Missing Step 1 output '{vocal_map_path}'. Run step1_vocal_studio.py first."
        )

    vocal_map = json.loads(vocal_map_path.read_text(encoding="utf-8"))
    if vocal_map.get("qa_gate_1", {}).get("gate_status") == "FAIL":
        raise RuntimeError(
            "Step 1 QA Gate FAILED — fix Step 1 vocal extraction before running Step 2."
        )

    vocals_dry_path = Path(vocal_map["artifacts"]["vocals_dry"])
    source_clip_path = Path(vocal_map["artifacts"]["source_clip"])

    sr = 44100
    vocals_dry, sr = load_audio(vocals_dry_path, target_sr=sr)
    source_clip, _ = load_audio(source_clip_path, target_sr=sr)
    target_samples = vocals_dry.shape[1]
    clip_sec = target_samples / float(sr)

    song_dna = analyze_audio(source_clip, sr)
    logger.info(
        "Step 1 Anchor DNA | BPM=%.1f | Key=%s | Duration=%.1fs",
        song_dna.bpm,
        song_dna.key,
        clip_sec,
    )

    ref_dna: Optional[AudioDNA] = None
    if reference_path and Path(reference_path).exists():
        logger.info(
            "Extracting Reference Style DNA (idea only, zero audio copied) from '%s'",
            reference_path.name,
        )
        ref_dna = analyze_file(Path(reference_path), target_sr=sr)

    # Check ACE-Step server & loaded model
    healthy, loaded_models = _check_acestep_models(acestep_url)
    if not healthy:
        raise RuntimeError(
            f"ACE-Step 1.5 server not reachable at {acestep_url}. "
            "Start it in Terminal 1 with `./start_api_server_macos.sh`."
        )

    has_base = any("base" in m.lower() for m in loaded_models)
    logger.info("ACE-Step online | Loaded models: %s", loaded_models or ["default"])

    if repair_track:
        if not has_base:
            raise RuntimeError(
                f"--repair-track '{repair_track}' requires ACE-Step `complete/lego` base model. "
                "Restart ACE-Step with `ACESTEP_CONFIG_PATH=acestep-v15-base ./start_api_server_macos.sh`."
            )
        chosen_engine = "lego"
    elif engine == "auto":
        chosen_engine = "complete" if has_base else "cover"
    else:
        if engine == "complete" and not has_base:
            logger.warning(
                "Requested --engine complete, but server loaded %s (not base). "
                "Falling back to 'cover' mode — or restart server with ACESTEP_CONFIG_PATH=acestep-v15-base.",
                loaded_models,
            )
            chosen_engine = "cover"
        else:
            chosen_engine = engine

    # Craft arrangement style prompt (and unload Ollama immediately to protect RAM)
    caption = _craft_arrangement_prompt(
        user_prompt=user_prompt,
        song_dna=song_dna,
        ref_dna=ref_dna,
        instruments=instruments,
        ollama_url=ollama_url,
        model_name=ollama_model,
        use_llm=use_llm,
    )

    folder_name = "step2_instruments" if tag == "default" else f"step2_{tag}"
    inst_dir = s1_dir / folder_name
    inst_dir.mkdir(parents=True, exist_ok=True)

    lyrics_text = "\n".join(
        line["text"] for line in vocal_map.get("lyrics", []) if line.get("text")
    ).strip()
    req_lang = (vocal_language or "").strip().lower()
    detected_lang = str(vocal_map.get("detected_language") or "").strip().lower()
    if req_lang and req_lang not in ("auto", "skipped", "unknown"):
        vocal_lang = req_lang
    elif detected_lang and detected_lang not in ("skipped", "unknown"):
        vocal_lang = detected_lang
    else:
        vocal_lang = "hi"

    # Build lightweight 16-bit WAV upload for ACE-Step
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)

        if chosen_engine == "lego" and repair_track:
            # Build context mix from vocals_dry + all OTHER existing stems (excluding the track being repaired)
            ctx = vocals_dry.copy()
            for st_name in ("drums", "bass", "chords"):
                mapped_key = (
                    "chords"
                    if repair_track
                    in ("keyboard", "piano", "guitar", "strings", "synth", "chords")
                    else repair_track
                )
                st_file = inst_dir / f"{st_name}.wav"
                if st_name != mapped_key and st_file.exists():
                    st_arr, _ = load_audio(st_file, target_sr=sr)
                    ctx += _fit_exact_length(st_arr, target_samples) * 0.7
            ctx = sanitize_audio(ctx)
            peak = float(np.max(np.abs(ctx)))
            if peak > 0.92:
                ctx *= 0.92 / peak
            upload_wav = tmp_path / "lego_context.wav"
            save_wav(ctx, sr, upload_wav, subtype="PCM_16")

            payload = {
                "task_type": "lego",
                "instruction": f"Generate the {repair_track} track based on the audio context:",
                "prompt": f"{repair_track} track: {caption}",
                "lyrics": lyrics_text or "[Instrumental]",
                "vocal_language": vocal_lang,
                "repainting_start": 0.0,
                "repainting_end": -1.0,
                "inference_steps": steps or 36,
                "batch_size": 1,
                "thinking": False,
                "audio_format": "wav",
            }
            out_raw = inst_dir / f"repaired_{repair_track}_raw.wav"
            _submit_acestep_job(acestep_url, payload, upload_wav, out_raw)

            repaired_audio, _ = load_audio(out_raw, target_sr=sr)
            repaired_audio = _fit_exact_length(repaired_audio, target_samples)
            dest_name = (
                "drums"
                if repair_track == "drums"
                else ("bass" if repair_track == "bass" else "chords")
            )
            save_wav(
                repaired_audio, sr, inst_dir / f"{dest_name}.wav", subtype="PCM_24"
            )
            logger.info(
                "Replaced '%s.wav' via surgical ACE-Step LEGO repair.", dest_name
            )

        else:
            raw_arrangement_wav = inst_dir / "ai_arrangement_raw.wav"

            if chosen_engine == "complete":
                upload_wav = tmp_path / "vocals_dry_16bit.wav"
                save_wav(vocals_dry, sr, upload_wav, subtype="PCM_16")
                payload = {
                    "task_type": "complete",
                    "instruction": f"Complete the input track with {instruments}:",
                    "prompt": caption,
                    "lyrics": lyrics_text or "",
                    "vocal_language": vocal_lang,
                    "bpm": int(round(song_dna.bpm)),
                    "key_scale": song_dna.key if song_dna.key != "Unknown" else None,
                    "inference_steps": steps or 36,
                    "batch_size": 1,
                    "thinking": False,
                    "audio_format": "wav",
                }
            else:
                # Fast turbo/base full-slice cover: locks to real melody & live tempo, then strips AI voice
                upload_wav = tmp_path / "source_clip_16bit.wav"
                save_wav(source_clip, sr, upload_wav, subtype="PCM_16")
                payload = {
                    "task_type": "cover",
                    "prompt": caption,
                    "lyrics": lyrics_text or "",
                    "vocal_language": vocal_lang,
                    "audio_cover_strength": float(np.clip(cover_strength, 0.25, 0.90)),
                    "bpm": int(round(song_dna.bpm)),
                    "key_scale": song_dna.key if song_dna.key != "Unknown" else None,
                    "inference_steps": steps or (36 if has_base else 8),
                    "batch_size": 1,
                    "thinking": False,
                    "audio_format": "wav",
                }

            logger.info(
                "=== Step 2.1: Generating Cohesive Band via ACE-Step (%s mode) ===",
                chosen_engine,
            )
            _submit_acestep_job(acestep_url, payload, upload_wav, raw_arrangement_wav)

            # Split generated arrangement into isolated instruments (and discard AI voice!)
            logger.info(
                "=== Step 2.2: Splitting Generated Band into Isolated Instruments ==="
            )
            split_cache = inst_dir / "_split_work"
            if split_cache.exists():
                shutil.rmtree(split_cache)
            split_paths = extract_stems(
                raw_arrangement_wav, vocal_root=split_cache, sample_rate=sr, reuse=False
            )

            mapping = {
                "drums": split_paths["drums"],
                "bass": split_paths["bass"],
                "chords": split_paths["other"],
            }
            for target_name, src_stem in mapping.items():
                arr, _ = load_audio(src_stem, target_sr=sr)
                arr = _fit_exact_length(arr, target_samples)
                save_wav(arr, sr, inst_dir / f"{target_name}.wav", subtype="PCM_24")

            shutil.rmtree(split_cache, ignore_errors=True)
            gc.collect()

    # Step 2.3: Verification Gate 2 on every isolated instrument
    logger.info("=== Step 2.3: Running Verification Gate 2 on Isolated Instruments ===")
    drums_audio, _ = load_audio(inst_dir / "drums.wav", target_sr=sr)
    bass_audio, _ = load_audio(inst_dir / "bass.wav", target_sr=sr)
    chords_audio, _ = load_audio(inst_dir / "chords.wav", target_sr=sr)

    qa_results = [
        _verify_instrument("drums", drums_audio, source_clip, song_dna, sr),
        _verify_instrument("bass", bass_audio, source_clip, song_dna, sr),
        _verify_instrument("chords", chords_audio, source_clip, song_dna, sr),
    ]

    overall = "PASS"
    if any(r["status"] == "FAIL" for r in qa_results):
        overall = "FAIL"
    elif any(r["status"] == "WARN" for r in qa_results):
        overall = "WARN"

    rough_path = _save_rough_audition(
        vocals_dry=vocals_dry,
        drums=drums_audio,
        bass=bass_audio,
        chords=chords_audio,
        sr=sr,
        dest_wav=inst_dir / "rough_audition.wav",
    )

    report_path = inst_dir / "step2_instruments_report.json"
    report_data = {
        "step1_dir": str(s1_dir),
        "cache_fingerprint": cache_fingerprint,
        "engine_used": chosen_engine,
        "caption_used": caption,
        "reference_style_dna": ref_dna.model_dump() if ref_dna else None,
        "song_anchor_dna": song_dna.model_dump(),
        "qa_gate_2_overall": overall,
        "instruments": qa_results,
        "artifacts": {
            "vocals_dry": str(vocals_dry_path),
            "drums": str(inst_dir / "drums.wav"),
            "bass": str(inst_dir / "bass.wav"),
            "chords": str(inst_dir / "chords.wav"),
            "rough_audition": str(rough_path),
        },
    }
    report_path.write_text(json.dumps(report_data, indent=2), encoding="utf-8")

    print("\n" + "=" * 68)
    print(
        f"STEP 2 INSTRUMENT VERIFICATION GATE : [{overall}]  (engine={chosen_engine})"
    )
    print("=" * 68)
    print(f"Style Caption : {caption}\n")
    for r in qa_results:
        extra = ""
        if r["harmonic_match_score"] is not None:
            extra = f" | Key Match={r['harmonic_match_score']:.2f}"
        if r["bpm_delta_vs_song"] is not None:
            extra = f" | BPM={r['detected_bpm']} (delta {r['bpm_delta_vs_song']})"
        print(
            f"  [{r['status']:4s}] {r['instrument']:7s} | LUFS={r['lufs']:6.1f}{extra}"
        )
        for w in r["warnings"]:
            print(f"         -> {w}")
    print(f"\nIsolated Stems Folder : {inst_dir}")
    print(f"Rough Ear-Check Mix   : {rough_path}")
    print(f"Full Gate 2 Report    : {report_path}\n")
    return report_path


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Step 2 (Option B): Cohesive Arrangement + Per-Instrument Split + Gate 2 QA"
    )
    p.add_argument(
        "--step1-dir",
        type=Path,
        required=True,
        help="Folder created by Step 1 (e.g., vocal/my_song_clean_32s_45s)",
    )
    p.add_argument(
        "--prompt",
        type=str,
        default="soothing modern chill acoustic and warm lo-fi pop arrangement, crisp solid kick, deep smooth sub bass, soft Rhodes chords",
        help="Describe the musical mood & instruments you want around the singer.",
    )
    p.add_argument(
        "--reference",
        type=Path,
        default=None,
        help="Optional reference song for Style DNA idea only (no audio copied).",
    )
    p.add_argument(
        "--instruments",
        type=str,
        default="drums, bass, keyboard, guitar",
        help="Target instruments for complete mode.",
    )
    p.add_argument(
        "--engine", type=str, choices=["auto", "complete", "cover"], default="auto"
    )
    p.add_argument(
        "--cover-strength",
        type=float,
        default=0.62,
        help="Adherence to live tempo & melody in cover mode (0.45-0.75).",
    )
    p.add_argument(
        "--repair-track",
        type=str,
        default=None,
        help="Regenerate ONLY one track via LEGO (base model): drums, bass, keyboard, guitar.",
    )
    p.add_argument("--acestep-url", type=str, default="http://127.0.0.1:8001")
    p.add_argument(
        "--steps",
        type=int,
        default=None,
        help="Override inference steps (default: 8 for turbo, 36 for base).",
    )
    p.add_argument(
        "--model",
        type=str,
        default="llama3.1:8b",
        help="Ollama model for prompt crafting.",
    )
    p.add_argument("--no-llm", action="store_true", default=False)
    p.add_argument(
        "--tag",
        type=str,
        default="default",
        help="Subfolder tag so multiple styles don't overwrite each other (e.g., acoustic, house).",
    )
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%H:%M:%S",
    )
    args = parse_args()
    run_step2(
        step1_dir=args.step1_dir,
        user_prompt=args.prompt,
        reference_path=args.reference,
        engine=args.engine,
        instruments=args.instruments,
        cover_strength=args.cover_strength,
        repair_track=args.repair_track,
        acestep_url=args.acestep_url,
        steps=args.steps,
        ollama_model=args.model,
        use_llm=not args.no_llm,
        tag=args.tag,
    )
