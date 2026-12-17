from __future__ import annotations

import argparse
import gc
import json
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Optional

import numpy as np

from studio.helpers.instrument_generation_helpers import (
    check_acestep_models,
    craft_arrangement_prompt,
    fit_exact_length,
    save_rough_audition,
    submit_acestep_job,
    verify_instrument,
)
from studio.models.audio_analysis_models import AudioDNA
from studio.pipeline.audio_analysis import analyze_audio, analyze_file
from studio.pipeline.audio_io import load_audio, sanitize_audio, save_wav
from studio.pipeline.stem_separation import extract_stems

logger = logging.getLogger("step2-instruments")


def generate_instrumentals(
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
        raise FileNotFoundError(f"Missing Step 1 output '{vocal_map_path}'. Run step1_vocal_studio.py first.")

    vocal_map = json.loads(vocal_map_path.read_text(encoding="utf-8"))
    if vocal_map.get("qa_gate_1", {}).get("gate_status") == "FAIL":
        raise RuntimeError("Step 1 QA Gate FAILED — fix Step 1 vocal extraction before running Step 2.")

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
    healthy, loaded_models = check_acestep_models(acestep_url)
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
    caption = craft_arrangement_prompt(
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

    lyrics_text = "\n".join(line["text"] for line in vocal_map.get("lyrics", []) if line.get("text")).strip()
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
                    if repair_track in ("keyboard", "piano", "guitar", "strings", "synth", "chords")
                    else repair_track
                )
                st_file = inst_dir / f"{st_name}.wav"
                if st_name != mapped_key and st_file.exists():
                    st_arr, _ = load_audio(st_file, target_sr=sr)
                    ctx += fit_exact_length(st_arr, target_samples) * 0.7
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
            submit_acestep_job(acestep_url, payload, upload_wav, out_raw)

            repaired_audio, _ = load_audio(out_raw, target_sr=sr)
            repaired_audio = fit_exact_length(repaired_audio, target_samples)
            dest_name = (
                "drums" if repair_track == "drums" else ("bass" if repair_track == "bass" else "chords")
            )
            save_wav(repaired_audio, sr, inst_dir / f"{dest_name}.wav", subtype="PCM_24")
            logger.info("Replaced '%s.wav' via surgical ACE-Step LEGO repair.", dest_name)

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
            submit_acestep_job(acestep_url, payload, upload_wav, raw_arrangement_wav)

            # Split generated arrangement into isolated instruments (and discard AI voice!)
            logger.info("=== Step 2.2: Splitting Generated Band into Isolated Instruments ===")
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
                arr = fit_exact_length(arr, target_samples)
                save_wav(arr, sr, inst_dir / f"{target_name}.wav", subtype="PCM_24")

            shutil.rmtree(split_cache, ignore_errors=True)
            gc.collect()

    # Step 2.3: Verification Gate 2 on every isolated instrument
    logger.info("=== Step 2.3: Running Verification Gate 2 on Isolated Instruments ===")
    drums_audio, _ = load_audio(inst_dir / "drums.wav", target_sr=sr)
    bass_audio, _ = load_audio(inst_dir / "bass.wav", target_sr=sr)
    chords_audio, _ = load_audio(inst_dir / "chords.wav", target_sr=sr)

    qa_results = [
        verify_instrument("drums", drums_audio, source_clip, song_dna, sr),
        verify_instrument("bass", bass_audio, source_clip, song_dna, sr),
        verify_instrument("chords", chords_audio, source_clip, song_dna, sr),
    ]

    overall = "PASS"
    if any(r["status"] == "FAIL" for r in qa_results):
        overall = "FAIL"
    elif any(r["status"] == "WARN" for r in qa_results):
        overall = "WARN"

    rough_path = save_rough_audition(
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
    print(f"STEP 2 INSTRUMENT VERIFICATION GATE : [{overall}]  (engine={chosen_engine})")
    print("=" * 68)
    print(f"Style Caption : {caption}\n")
    for r in qa_results:
        extra = ""
        if r["harmonic_match_score"] is not None:
            extra = f" | Key Match={r['harmonic_match_score']:.2f}"
        if r["bpm_delta_vs_song"] is not None:
            extra = f" | BPM={r['detected_bpm']} (delta {r['bpm_delta_vs_song']})"
        print(f"  [{r['status']:4s}] {r['instrument']:7s} | LUFS={r['lufs']:6.1f}{extra}")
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
    p.add_argument("--engine", type=str, choices=["auto", "complete", "cover"], default="auto")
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
    generate_instrumentals(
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
