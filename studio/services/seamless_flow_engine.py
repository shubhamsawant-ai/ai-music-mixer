from __future__ import annotations

import hashlib
import json
import logging
import math
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import librosa
import numpy as np
import soundfile as sf
from pedalboard import Limiter, Pedalboard

from studio.models.session import ArrangementSection, SessionManifest, SessionPreviewRequest, SessionRenderRequest
from studio.orchestrator.metadata_service import (
    build_youtube_optimized_metadata,
    embed_metadata_into_file,
    load_metadata_defaults,
    review_music_metadata,
    save_metadata_to_disk,
)
from studio.orchestrator.seo_service import generate_youtube_seo_kit, save_seo_kit_to_disk
from studio.orchestrator.version_utils import discover_versions, strip_version_suffix
from studio.pipeline.step3_producer_mix import _apply_board, _match_lufs
from studio.services.fx_engine import FxEngineService, get_default_fx_engine

logger = logging.getLogger("momentumfx.flow")


def _to_samples_first(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.ascontiguousarray(np.stack([arr, arr], axis=1), dtype=np.float32)
    if arr.shape[0] <= 2 and arr.shape[1] > 2:
        arr = arr.T
    if arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    return np.ascontiguousarray(arr[:, :2], dtype=np.float32)


def _to_channels_first(audio: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(_to_samples_first(audio).T, dtype=np.float32)


def _unwrap_audio(result: Any) -> np.ndarray:
    return _to_samples_first(result[0] if isinstance(result, tuple) else result)


def _load_stereo(path: Path, target_sr: int = 44100) -> Tuple[np.ndarray, int]:
    data, _ = librosa.load(str(path), sr=target_sr, mono=False)
    return _to_samples_first(data), target_sr


def _allocate_next_version_dir(output_dir: Path, base_slug: str) -> Tuple[int, Path]:
    base = strip_version_suffix(base_slug)
    existing = discover_versions(Path(output_dir), base)
    max_ver = max((int(v.get("version") or 0) for v in existing), default=0)
    next_ver = max_ver + 1
    ver_dir = Path(output_dir) / base / f"{base}_v{next_ver}"
    return next_ver, ver_dir


def compute_waveform_peaks(stereo_nf: np.ndarray, num_bins: int = 200) -> List[float]:
    """Extracts lightweight normalized peak envelope [0.0..1.0] for instant React timeline rendering."""
    arr = _to_samples_first(stereo_nf)
    n = len(arr)
    if n == 0 or num_bins <= 0:
        return []
    mono_abs = np.max(np.abs(arr), axis=1)
    bins = min(num_bins, n)
    edges = np.linspace(0, n, bins + 1, dtype=np.int64)
    peaks = [float(np.max(mono_abs[edges[i] : max(edges[i] + 1, edges[i + 1])])) for i in range(bins)]
    max_p = max(peaks) if peaks else 1.0
    scale = max_p if max_p > 1e-6 else 1.0
    return [round(min(1.0, p / scale), 3) for p in peaks]


def apply_section_energy_contour(
    stereo_nf: np.ndarray,
    sr: int,
    sections: Sequence[ArrangementSection],
    depth_db: float = 3.0,
) -> np.ndarray:
    """
    Applies smooth, musical dynamic contrast across sections so quiet intros/breakdowns
    breathe naturally and main drops hit harder without abrupt jumps.
    """
    out = _to_samples_first(stereo_nf).copy()
    total = len(out)
    if total < 64 or not sections:
        return out

    # Build piecewise gain envelope in linear scale, smoothed over ~0.35s transitions
    env = np.ones(total, dtype=np.float32)
    energies = [float(s.energy) for s in sections]
    mean_e = sum(energies) / max(1, len(energies))

    for sec in sections:
        s_i = max(0, min(total, int(sec.start_sec * sr)))
        e_i = max(s_i, min(total, int(sec.end_sec * sr)))
        if e_i <= s_i:
            continue
        delta_db = float(np.clip((float(sec.energy) - mean_e) * depth_db * 1.6, -depth_db, depth_db))
        gain = float(10.0 ** (delta_db / 20.0))
        env[s_i:e_i] = gain

    win = max(16, min(total // 8, int(0.35 * sr)))
    if win > 4:
        kernel = np.ones(win, dtype=np.float32) / float(win)
        env = np.convolve(env, kernel, mode="same").astype(np.float32)

    out *= env[:, None]
    return out


def extend_to_target_flow(
    stereo_nf: np.ndarray,
    sr: int,
    *,
    bpm: float,
    target_duration_sec: float,
    sections: Optional[Sequence[ArrangementSection]] = None,
    crossfade_beats: float = 2.0,
) -> np.ndarray:
    """
    Seamlessly extends (or cleanly trims) audio to `target_duration_sec` on bar-aligned
    boundaries using equal-power cosine crossfades so tempo, beat phase, and musical
    flow remain continuous across ~3-minute tracks.
    """
    src = _to_samples_first(stereo_nf)
    target_samples = max(sr, int(round(float(target_duration_sec) * sr)))
    n = len(src)
    if n < 64:
        return np.zeros((target_samples, 2), dtype=np.float32)

    if abs(n - target_samples) <= int(0.25 * sr):
        return src[:target_samples] if n >= target_samples else np.pad(src, ((0, target_samples - n), (0, 0)))

    if n > target_samples:
        trimmed = src[:target_samples].copy()
        fade_out = min(int(1.2 * sr), len(trimmed) // 6)
        if fade_out > 4:
            ramp = np.cos(np.linspace(0.0, 0.5 * math.pi, fade_out, dtype=np.float32))[:, None]
            trimmed[-fade_out:] *= ramp
        return trimmed

    # Beat-locked phrase extraction from the core body of the source
    safe_bpm = max(60.0, min(190.0, float(bpm or 124.0)))
    beat_sec = 60.0 / safe_bpm
    bar_samples = max(256, int(round(beat_sec * 4.0 * sr)))
    xfade = max(128, min(n // 4, int(round(beat_sec * crossfade_beats * sr))))

    # Pick an interior bar-aligned loop phrase (avoiding very start intro silence / very end fade)
    usable_bars = max(1, (n - xfade) // bar_samples)
    if usable_bars >= 4:
        skip_bars = 1
        phrase_bars = max(2, usable_bars - 2)
        p_start = skip_bars * bar_samples
        p_end = min(n, p_start + phrase_bars * bar_samples)
        phrase = src[p_start:p_end]
    else:
        phrase = src

    if len(phrase) <= xfade * 2:
        phrase = src
        xfade = max(64, min(xfade, len(phrase) // 4))

    # Precompute equal-power crossfade curves (sin^2 + cos^2 = 1 -> constant perceived loudness)
    theta = np.linspace(0.0, 0.5 * math.pi, xfade, dtype=np.float32)[:, None]
    fade_in_eq = np.sin(theta)
    fade_out_eq = np.cos(theta)

    # Start with original opening body up to last xfade margin
    pieces: List[np.ndarray] = [src]
    current_len = len(src)

    while current_len < target_samples:
        prev = pieces[-1]
        if len(prev) > xfade and len(phrase) > xfade:
            head = prev[:-xfade]
            blend = (prev[-xfade:] * fade_out_eq + phrase[:xfade] * fade_in_eq).astype(np.float32)
            tail = phrase[xfade:]
            pieces[-1] = head
            pieces.append(blend)
            pieces.append(tail)
            current_len = sum(len(c) for c in pieces)
        else:
            pieces.append(phrase)
            current_len += len(phrase)

    stitched = np.concatenate(pieces, axis=0)[:target_samples].astype(np.float32)

    # Smooth outro release
    outro_fade = min(int(1.0 * sr), len(stitched) // 10)
    if outro_fade > 4:
        stitched[-outro_fade:] *= np.cos(np.linspace(0.0, 0.5 * math.pi, outro_fade, dtype=np.float32))[:, None]

    if sections:
        stitched = apply_section_energy_contour(stitched, sr, sections, depth_db=2.2)

    return stitched


def patch_audio_window(
    base_audio: np.ndarray,
    replacement_segment: np.ndarray,
    sr: int,
    *,
    start_sec: float,
    end_sec: float,
    crossfade_sec: float = 0.18,
) -> np.ndarray:
    """
    Splices `replacement_segment` cleanly into [start_sec, end_sec] of `base_audio`
    using equal-power cosine edge ramps so untouched regions remain bit-accurate.
    """
    out = _to_samples_first(base_audio).copy()
    rep = _to_samples_first(replacement_segment)
    total = len(out)
    s_i = max(0, min(total, int(round(start_sec * sr))))
    e_i = max(s_i, min(total, int(round(end_sec * sr))))
    win_len = e_i - s_i
    if win_len < 16 or len(rep) < 16:
        return out

    if len(rep) >= win_len:
        fitted = rep[:win_len]
    else:
        fitted = np.pad(rep, ((0, win_len - len(rep)), (0, 0)))

    xf = min(int(round(crossfade_sec * sr)), win_len // 4)
    mask = np.ones((win_len, 1), dtype=np.float32)
    if xf > 2:
        theta = np.linspace(0.0, 0.5 * math.pi, xf, dtype=np.float32)[:, None]
        mask[:xf] = np.sin(theta) ** 2
        mask[-xf:] = np.cos(theta) ** 2

    out[s_i:e_i] = (out[s_i:e_i] * (1.0 - mask) + fitted * mask).astype(np.float32)
    return out


class SeamlessFlowEngine:
    """
    Manages dirty-node caching, ~3-minute seamless bar-locked stretching,
    partial timeframe section patching, verified FX mixdown, fast region previews,
    and automatic YouTube SEO + embedded metadata binding for SessionManifest.
    """

    def __init__(
        self,
        *,
        output_dir: Path = Path("output"),
        fx_engine: Optional[FxEngineService] = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.fx_engine = fx_engine or get_default_fx_engine()

    def cache_dir(self, base_slug: str) -> Path:
        return self.output_dir / base_slug / "cache"

    def compute_generator_fingerprint(self, manifest: SessionManifest) -> str:
        """
        Fingerprints heavy generation inputs (prompt, lyrics, style, BPM, key, vocal sources).
        Changes strictly to FX chains, target LUFS, or section energy do NOT alter this hash,
        enabling fast incremental DSP re-renders.
        """
        payload = {
            "workflow_intent": manifest.spec.workflow_intent,
            "style": manifest.spec.style,
            "language": manifest.spec.language,
            "master_bpm": round(float(manifest.spec.master_bpm), 2),
            "master_key": manifest.spec.master_key,
            "voice_type": manifest.spec.voice_type,
            "voice_description": manifest.spec.voice_description,
            "music_prompt": manifest.spec.music_prompt,
            "lyrics_text": manifest.spec.lyrics_text,
            "layers": [
                {
                    "id": l.id,
                    "kind": l.kind,
                    "source_path": l.source_path,
                    "start_sec": l.start_sec,
                    "end_sec": l.end_sec,
                    "target_offset_sec": l.target_offset_sec,
                    "stretch_ratio": l.stretch_ratio,
                    "pitch_shift_semitones": l.pitch_shift_semitones,
                }
                for l in manifest.layers
            ],
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def compute_dsp_fingerprint(self, manifest: SessionManifest) -> str:
        """Fingerprints fast DSP parameters (FX chains, target LUFS, layer gains, section contour)."""
        payload = {
            "target_duration_sec": manifest.spec.target_duration_sec,
            "target_lufs": round(float(manifest.spec.target_lufs), 2),
            "sections": [s.model_dump(mode="json") for s in manifest.sections],
            "layer_dsp": [
                {
                    "id": l.id,
                    "gain_db": l.gain_db,
                    "pan": l.pan,
                    "muted": l.muted,
                    "solo": l.solo,
                    "fx_chain": [f.model_dump(mode="json") for f in l.fx_chain],
                }
                for l in manifest.layers
            ],
            "master_fx": [f.model_dump(mode="json") for f in manifest.master_fx],
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def get_dirty_status(self, manifest: SessionManifest) -> Dict[str, Any]:
        cdir = self.cache_dir(manifest.base_slug)
        base_wav = cdir / "base_clean.wav"
        meta_file = cdir / "cache_meta.json"
        cur_gen = self.compute_generator_fingerprint(manifest)
        cur_dsp = self.compute_dsp_fingerprint(manifest)

        cached_gen = ""
        cached_dsp = ""
        if meta_file.is_file():
            try:
                cm = json.loads(meta_file.read_text(encoding="utf-8"))
                cached_gen = str(cm.get("gen_hash") or "")
                cached_dsp = str(cm.get("dsp_hash") or "")
            except Exception:
                pass

        has_base = base_wav.is_file()
        needs_full_gen = (not has_base) or (cur_gen != cached_gen)
        needs_dsp = needs_full_gen or (cur_dsp != cached_dsp)
        mode = "full_generate" if needs_full_gen else ("incremental_dsp" if needs_dsp else "up_to_date")
        return {
            "has_cached_base": has_base,
            "cached_base_wav": str(base_wav.resolve()) if has_base else None,
            "gen_hash": cur_gen,
            "dsp_hash": cur_dsp,
            "needs_full_generate": needs_full_gen,
            "needs_dsp_mix": needs_dsp,
            "recommended_render_mode": mode,
        }

    def _save_base_cache(self, base_slug: str, audio_nf: np.ndarray, sr: int, gen_hash: str, dsp_hash: str) -> Path:
        cdir = self.cache_dir(base_slug)
        cdir.mkdir(parents=True, exist_ok=True)
        base_wav = cdir / "base_clean.wav"
        sf.write(str(base_wav), _to_samples_first(audio_nf), sr, subtype="PCM_16")
        (cdir / "cache_meta.json").write_text(
            json.dumps({"gen_hash": gen_hash, "dsp_hash": dsp_hash, "sr": sr}, indent=2),
            encoding="utf-8",
        )
        return base_wav

    def _resolve_window(
        self,
        manifest: SessionManifest,
        section_id: Optional[str],
        start_sec: Optional[float],
        end_sec: Optional[float],
    ) -> Optional[Tuple[float, float, str]]:
        if section_id:
            for s in manifest.sections:
                if s.id.lower() == section_id.strip().lower():
                    return float(s.start_sec), float(s.end_sec), f"section:{s.id}"
            raise ValueError(f"Section '{section_id}' not found in session arrangement.")
        if start_sec is not None and end_sec is not None:
            if float(end_sec) <= float(start_sec) + 0.1:
                raise ValueError("end_sec must be greater than start_sec.")
            return float(start_sec), float(end_sec), f"range:{start_sec}-{end_sec}"
        return None

    def render_incremental_session(
        self,
        manifest: SessionManifest,
        req: SessionRenderRequest,
        *,
        base_generator_fn: Callable[[SessionManifest, SessionRenderRequest], Path],
        trend_service: Any = None,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        metadata_defaults_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        sr = 44100
        status = self.get_dirty_status(manifest)
        window = self._resolve_window(manifest, req.section_id, req.start_sec, req.end_sec)

        used_cache = False
        if window is not None and status["has_cached_base"] and not req.force_full_regen:
            render_mode = "partial_section_patch"
            used_cache = True
            base_audio, _ = _load_stereo(Path(status["cached_base_wav"]), target_sr=sr)
        elif not status["needs_full_generate"] and not req.force_full_regen:
            render_mode = "incremental_dsp"
            used_cache = True
            base_audio, _ = _load_stereo(Path(status["cached_base_wav"]), target_sr=sr)
        else:
            render_mode = "full_generate"
            generated_wav = Path(base_generator_fn(manifest, req))
            if not generated_wav.is_file():
                raise FileNotFoundError(f"Base generator did not produce audio file: {generated_wav}")
            base_audio, _ = _load_stereo(generated_wav, target_sr=sr)

        # Seamless ~3-minute bar-locked flow extension if shorter than session target
        if req.stretch_to_target and manifest.spec.target_duration_sec > 0:
            cur_sec = len(base_audio) / float(sr)
            if cur_sec + 0.5 < float(manifest.spec.target_duration_sec):
                base_audio = extend_to_target_flow(
                    base_audio,
                    sr,
                    bpm=manifest.spec.master_bpm,
                    target_duration_sec=float(manifest.spec.target_duration_sec),
                    sections=manifest.sections,
                )

        # Cache clean base audio so subsequent FX / timeframe edits run in incremental DSP mode
        cached_base_path = self._save_base_cache(
            manifest.base_slug,
            base_audio,
            sr,
            gen_hash=status["gen_hash"],
            dsp_hash=status["dsp_hash"],
        )

        # Collect all enabled verified FX nodes (layer chains + master bus)
        layer_fx_nodes = [
            node
            for lyr in manifest.layers
            if not lyr.muted
            for node in lyr.fx_chain
            if node.enabled
        ]
        all_fx = [*layer_fx_nodes, *(n for n in manifest.master_fx if n.enabled)]

        if window is not None:
            w_start, w_end, _ = window
            # Process full chain on copy, then splice ONLY the requested timeframe seamlessly
            processed_full = self.fx_engine.apply_fx_chain(
                base_audio,
                sr,
                all_fx,
                bpm=manifest.spec.master_bpm,
                sections=manifest.sections,
            )
            processed_full = apply_section_energy_contour(processed_full, sr, manifest.sections, depth_db=2.0)
            s_i = max(0, min(len(processed_full), int(round(w_start * sr))))
            e_i = max(s_i, min(len(processed_full), int(round(w_end * sr))))
            fx_mixed = patch_audio_window(
                base_audio,
                processed_full[s_i:e_i],
                sr,
                start_sec=w_start,
                end_sec=w_end,
                crossfade_sec=0.18,
            )
        else:
            fx_mixed = self.fx_engine.apply_fx_chain(
                base_audio,
                sr,
                all_fx,
                bpm=manifest.spec.master_bpm,
                sections=manifest.sections,
            )

        # Master loudness target + true-peak safety limiter (-1.0 dBTP)
        master = _unwrap_audio(
            _match_lufs(
                _to_channels_first(fx_mixed),
                sr,
                target_lufs=float(manifest.spec.target_lufs),
                max_gain_db=10.0,
            )
        )
        master_board = Pedalboard([Limiter(threshold_db=-1.0, release_ms=80.0)])
        master = _unwrap_audio(_apply_board(_to_channels_first(master), sr, master_board))

        # Write canonical versioned artifacts into output/<base_slug>/<base_slug>_v<N>/
        ver_num, ver_dir = _allocate_next_version_dir(self.output_dir, manifest.base_slug)
        ver_dir.mkdir(parents=True, exist_ok=True)

        raw_wav = ver_dir / f"{manifest.base_slug}_v{ver_num}_raw.wav"
        master_wav = ver_dir / f"{manifest.base_slug}_v{ver_num}_master.wav"
        sf.write(str(raw_wav), _to_samples_first(fx_mixed), sr, subtype="PCM_16")
        sf.write(str(master_wav), _to_samples_first(master), sr, subtype="PCM_16")

        mp3_path = ver_dir / f"{manifest.base_slug}_v{ver_num}.mp3"
        mp3_str = ""
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            proc = subprocess.run(
                [ffmpeg, "-y", "-v", "error", "-i", str(master_wav), "-b:a", "320k", str(mp3_path)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and mp3_path.is_file():
                mp3_str = str(mp3_path.resolve())

        duration_sec = round(len(master) / float(sr), 2)
        peaks = compute_waveform_peaks(master, num_bins=200)
        elapsed_sec = round(time.perf_counter() - t0, 2)

        spec_dict: Dict[str, Any] = {
            "mode": "mashup" if manifest.spec.workflow_intent == "mashup" else ("remix" if manifest.spec.workflow_intent == "remix" else "create"),
            "slug": manifest.base_slug,
            "title": manifest.spec.title,
            "style": manifest.spec.style,
            "bpm": int(round(manifest.spec.master_bpm)),
            "duration": int(round(duration_sec)),
            "key": manifest.spec.master_key,
            "target_lufs": float(manifest.spec.target_lufs),
            "lang": manifest.spec.language,
            "voice_type": "male" if manifest.spec.voice_type == "instrumental" else manifest.spec.voice_type,
            "video_mode": manifest.spec.video_mode,
            "cover_path": manifest.spec.cover_path,
            "prompt": manifest.spec.music_prompt,
            "lyrics_text": manifest.spec.lyrics_text,
            "mashup_sources": [l.label for l in manifest.layers if l.kind == "vocal_stem"],
        }

        seo_kit: Optional[Dict[str, Any]] = None
        if req.auto_generate_seo:
            seo_kit = generate_youtube_seo_kit(
                spec_dict,
                trend_service=trend_service,
                llm_fn=llm_fn,
                search_query=manifest.spec.search_query or manifest.spec.title,
                category=manifest.spec.workflow_intent,
                version=ver_num,
                has_video_mp4=False,
                has_thumbnail_or_cover=bool(manifest.spec.cover_path),
                audio_judge_score=manifest.judge.score if manifest.judge else None,
            )
            save_seo_kit_to_disk(self.output_dir, manifest.base_slug, ver_dir, seo_kit)

        meta_record: Optional[Dict[str, Any]] = None
        if req.auto_embed_metadata:
            defaults = load_metadata_defaults(metadata_defaults_path)
            meta = build_youtube_optimized_metadata(
                spec_dict,
                seo_kit=seo_kit,
                version=ver_num,
                defaults=defaults,
            )
            meta.setdefault("custom_tags", {})
            meta["custom_tags"]["render_mode"] = render_mode
            meta["custom_tags"]["fx_count"] = str(len(all_fx))

            embed_results: List[Dict[str, Any]] = []
            for fp_str in [mp3_str, str(master_wav.resolve())]:
                if fp_str and Path(fp_str).is_file():
                    embed_results.append(embed_metadata_into_file(Path(fp_str), meta))

            review = review_music_metadata(
                meta,
                spec=spec_dict,
                seo_kit=seo_kit,
                defaults=defaults,
                has_cover_or_thumb=bool(manifest.spec.cover_path),
                has_audio_file=True,
                has_video_mp4=False,
                llm_fn=None,
            )
            meta_record = {
                "version": ver_num,
                "base_slug": manifest.base_slug,
                "metadata": meta,
                "review": review,
                "embed_results": embed_results,
            }
            save_metadata_to_disk(self.output_dir, manifest.base_slug, ver_dir, meta_record)

        # Write track.json in BOTH version folder and root base_slug folder for Release Desk & catalog sync
        track_payload = {
            "slug": manifest.base_slug,
            "title": manifest.spec.title,
            "mode": spec_dict["mode"],
            "style": manifest.spec.style,
            "bpm": spec_dict["bpm"],
            "key": manifest.spec.master_key,
            "lang": manifest.spec.language,
            "duration": spec_dict["duration"],
            "spec": spec_dict,
            "artifacts": {
                "version": ver_num,
                "track_dir": str(ver_dir.resolve()),
                "raw_wav": str(raw_wav.resolve()),
                "master_wav": str(master_wav.resolve()),
                "mp3": mp3_str,
                "duration_sec": duration_sec,
            },
            "seo_report": seo_kit or {},
            "status": "audio_rendered",
            "master_wav": str(master_wav.resolve()),
            "mp3": mp3_str,
            "render_mode": render_mode,
            "version": ver_num,
        }
        track_json_str = json.dumps(track_payload, indent=2, ensure_ascii=False)
        (ver_dir / "track.json").write_text(track_json_str, encoding="utf-8")
        (self.output_dir / manifest.base_slug / "track.json").write_text(
            track_json_str, encoding="utf-8"
        )

        return {
            "version": ver_num,
            "render_mode": render_mode,
            "used_cache": used_cache,
            "elapsed_sec": elapsed_sec,
            "artifacts": {
                "version": ver_num,
                "render_mode": render_mode,
                "used_cache": used_cache,
                "elapsed_sec": elapsed_sec,
                "track_dir": str(ver_dir.resolve()),
                "cached_base_wav": str(cached_base_path.resolve()),
                "raw_wav": str(raw_wav.resolve()),
                "master_wav": str(master_wav.resolve()),
                "mp3": mp3_str,
                "duration_sec": duration_sec,
                "patched_window": window[2] if window else None,
                "waveform_peaks": peaks,
            },
            "seo_report": seo_kit,
            "metadata_record": meta_record,
        }

    def render_preview_clip(
        self,
        manifest: SessionManifest,
        req: SessionPreviewRequest,
    ) -> Dict[str, Any]:
        """
        Renders a fast 2–60s section/range audition clip with the current FX pills
        from the cached base audio (or latest master) without creating a new version.
        """
        t0 = time.perf_counter()
        sr = 44100
        cdir = self.cache_dir(manifest.base_slug)
        source_wav: Optional[Path] = None
        for cand in (
            cdir / "base_clean.wav",
            Path(str(manifest.artifacts.get("master_wav") or "")),
            Path(str(manifest.artifacts.get("raw_wav") or "")),
        ):
            if str(cand) and cand.is_file():
                source_wav = cand
                break
        if source_wav is None:
            raise FileNotFoundError(
                "No rendered or cached audio exists yet for this session. Approve and render v1 first to audition FX previews."
            )

        audio, _ = _load_stereo(source_wav, target_sr=sr)
        total_sec = len(audio) / float(sr)

        window = self._resolve_window(manifest, req.section_id, req.start_sec, req.end_sec)
        if window is not None:
            w_start, w_end, label = window
        else:
            w_start, w_end, label = 0.0, min(total_sec, float(req.max_duration_sec)), "opening_preview"

        w_start = max(0.0, min(total_sec - 0.5, w_start))
        w_end = min(total_sec, max(w_start + 1.0, min(w_end, w_start + float(req.max_duration_sec))))

        all_fx = [
            *(n for lyr in manifest.layers if not lyr.muted for n in lyr.fx_chain if n.enabled),
            *(n for n in manifest.master_fx if n.enabled),
        ]
        # Shift section coordinates locally so section-scoped FX align inside the preview slice
        s_i = int(round(w_start * sr))
        e_i = min(len(audio), int(round(w_end * sr)))
        local_clip = audio[s_i:e_i]
        shifted_sections = [
            s.model_copy(
                update={
                    "start_sec": max(0.0, s.start_sec - w_start),
                    "end_sec": max(0.0, s.end_sec - w_start),
                }
            )
            for s in manifest.sections
            if s.end_sec > w_start and s.start_sec < w_end
        ]

        wet = self.fx_engine.apply_fx_chain(
            local_clip,
            sr,
            all_fx,
            bpm=manifest.spec.master_bpm,
            sections=shifted_sections,
        )
        master_board = Pedalboard([Limiter(threshold_db=-1.0, release_ms=80.0)])
        wet = _unwrap_audio(_apply_board(_to_channels_first(wet), sr, master_board))

        cdir.mkdir(parents=True, exist_ok=True)
        prev_hash = hashlib.sha256(
            f"{self.compute_dsp_fingerprint(manifest)}:{w_start:.2f}:{w_end:.2f}".encode("utf-8")
        ).hexdigest()[:10]
        prev_name = f"preview_{prev_hash}.wav"
        prev_path = cdir / prev_name
        sf.write(str(prev_path), _to_samples_first(wet), sr, subtype="PCM_16")

        return {
            "session_id": manifest.session_id,
            "preview_filename": prev_name,
            "audio_url": f"/api/sessions/{manifest.session_id}/audio?preview={prev_name}",
            "window_label": label,
            "start_sec": round(w_start, 2),
            "end_sec": round(w_end, 2),
            "duration_sec": round(len(wet) / float(sr), 2),
            "elapsed_sec": round(time.perf_counter() - t0, 2),
            "waveform_peaks": compute_waveform_peaks(wet, num_bins=120),
        }
