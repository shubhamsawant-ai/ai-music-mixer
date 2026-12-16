from __future__ import annotations

import base64
import json
import logging
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

import librosa
import numpy as np
import soundfile as sf
from pedalboard import Compressor, Gain, HighpassFilter, Limiter, Pedalboard, Reverb
from pydantic import BaseModel, Field

from studio.orchestrator.metadata_service import (
    build_youtube_optimized_metadata,
    embed_metadata_into_file,
    load_metadata_defaults,
    review_music_metadata,
    save_metadata_to_disk,
)
from studio.orchestrator.seo_service import (
    generate_youtube_seo_kit,
    save_seo_kit_to_disk,
)
from studio.orchestrator.version_utils import (
    discover_versions,
    strip_version_suffix,
)
from studio.pipeline.analyzer import analyze_file
from studio.pipeline.stems import extract_stems
from studio.pipeline.step3_producer_mix import (
    _apply_board,
    _ensure_stereo_f32,
    _match_lufs,
    _vocal_mid_pocket,
)
from studio.services.music_registry import MusicRegistryService, get_default_registry

logger = logging.getLogger("momentumfx.mashup")

AUDIO_EXTS = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac"}

_NOTE_TO_PC: Dict[str, int] = {
    "C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3,
    "E": 4, "F": 5, "F#": 6, "GB": 6, "G": 7, "G#": 8,
    "AB": 8, "A": 9, "A#": 10, "BB": 10, "B": 11,
}


class VocalSourceSlot(BaseModel):
    source_path: str
    label: str = ""
    role: Literal["lead_vocal", "hook_vocal", "harmony_layer", "backing_bed"] = "lead_vocal"
    use_stem: Literal["vocals", "no_vocals", "full"] = "vocals"
    start_sec: float = 0.0
    end_sec: Optional[float] = None
    target_offset_sec: float = 0.0
    gain_db: float = 0.0
    fade_sec: float = 0.35
    detected_bpm: Optional[float] = None
    detected_key: Optional[str] = None
    lyrics_snippet: str = ""


class MashupPlanRequest(BaseModel):
    title: str = "Multi-Song Vocal Mashup"
    style: str = "bollywood_club_mashup"
    language: str = "hinglish"
    master_bpm: Optional[float] = None
    master_key: Optional[str] = None
    backing_mode: Literal["source_instrumental", "none"] = "source_instrumental"
    custom_lyrics: str = ""
    skip_lyrics: bool = False
    sources: List[VocalSourceSlot] = Field(default_factory=list)


class MashupRenderRequest(MashupPlanRequest):
    slug: Optional[str] = None
    extract_stems_if_missing: bool = False
    auto_generate_seo: bool = True
    auto_embed_metadata: bool = True
    search_query: Optional[str] = None
    cover_path: Optional[str] = None
    export_mp3: bool = True


def _parse_key_signature(key_str: Optional[str]) -> Optional[Tuple[int, str]]:
    text = str(key_str or "").strip()
    if not text:
        return None
    m = re.match(r"^([A-Ga-g][#b]?)\s*(minor|major|min|maj|m)?", text)
    if not m:
        return None
    note = m.group(1).upper()
    pc = _NOTE_TO_PC.get(note)
    if pc is None:
        return None
    mode_raw = (m.group(2) or "major").lower()
    mode = "minor" if mode_raw in {"minor", "min", "m"} else "major"
    return pc, mode


_PC_TO_MAJOR_KEY: Tuple[str, ...] = (
    "C major", "C# major", "D major", "Eb major", "E major", "F major",
    "F# major", "G major", "Ab major", "A major", "Bb major", "B major",
)
_PC_TO_MINOR_KEY: Tuple[str, ...] = (
    "A minor", "Bb minor", "B minor", "C minor", "C# minor", "D minor",
    "Eb minor", "E minor", "F minor", "F# minor", "G minor", "G# minor",
)


def _suggest_centered_master_key(keys: List[str], prefer_minor: bool = True) -> Optional[str]:
    parsed = [p for k in keys if (p := _parse_key_signature(k)) is not None]
    if len(parsed) < 2:
        return None
    rels = [((pc + 3) % 12 if mode == "minor" else pc) for pc, mode in parsed]
    best_rel = rels[0]
    best_max_shift = 12
    best_sum_shift = 144
    for cand in range(12):
        shifts = [abs(((cand - r + 6) % 12) - 6) for r in rels]
        m_shift = max(shifts)
        s_shift = sum(shifts)
        if (m_shift, s_shift) < (best_max_shift, best_sum_shift):
            best_max_shift = m_shift
            best_sum_shift = s_shift
            best_rel = cand
    return _PC_TO_MINOR_KEY[best_rel] if prefer_minor else _PC_TO_MAJOR_KEY[best_rel]


def compute_pitch_shift_semitones(
    source_key: Optional[str],
    target_key: Optional[str],
    max_semitones: int = 4,
) -> Tuple[int, str]:
    """
    Computes exact shortest harmonic semitone shift (-6..+6) between source_key and target_key.
    Accounts for relative major/minor equivalence (e.g. A minor <-> C major = 0 shift)
    and never truncates an interval into an out-of-tune pitch.
    """
    src = _parse_key_signature(source_key)
    tgt = _parse_key_signature(target_key)
    if src is None or tgt is None:
        return 0, "unknown"

    src_pc, src_mode = src
    tgt_pc, tgt_mode = tgt
    # Map minor to relative major pitch class so harmonic relatives align with 0 semitones
    src_rel = (src_pc + 3) % 12 if src_mode == "minor" else src_pc
    tgt_rel = (tgt_pc + 3) % 12 if tgt_mode == "minor" else tgt_pc

    raw_delta = (tgt_rel - src_rel) % 12
    if raw_delta > 6:
        raw_delta -= 12

    if abs(raw_delta) <= 2:
        compat = "excellent"
    elif abs(raw_delta) <= max_semitones:
        compat = "good"
    else:
        compat = "caution"

    return int(raw_delta), compat


def _allocate_next_version_dir(output_dir: Path, base_slug: str) -> Tuple[int, Path]:
    base = strip_version_suffix(base_slug)
    existing = discover_versions(Path(output_dir), base)
    max_ver = max((int(v.get("version") or 0) for v in existing), default=0)
    next_ver = max_ver + 1
    ver_dir = Path(output_dir) / base / f"{base}_v{next_ver}"
    return next_ver, ver_dir


def _safe_slug(raw: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")
    return s or "mfx_mashup"


def _db_to_gain(db: float) -> float:
    return float(10.0 ** (float(db) / 20.0))


def _to_samples_first(audio: np.ndarray) -> np.ndarray:
    """Guarantees (num_samples, 2) float32 layout for slicing, librosa, and soundfile."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.ascontiguousarray(np.stack([arr, arr], axis=1), dtype=np.float32)
    if arr.shape[0] <= 2 and arr.shape[1] > 2:
        arr = arr.T
    if arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    return np.ascontiguousarray(arr[:, :2], dtype=np.float32)


def _to_channels_first(audio: np.ndarray) -> np.ndarray:
    """Guarantees (2, num_samples) float32 layout expected by Pedalboard and step3_producer_mix."""
    return np.ascontiguousarray(_to_samples_first(audio).T, dtype=np.float32)


def _unwrap_audio(result: Any) -> np.ndarray:
    return _to_samples_first(result[0] if isinstance(result, tuple) else result)


def _load_audio_stereo(path: Path, target_sr: int = 44100) -> Tuple[np.ndarray, int]:
    data, _ = librosa.load(str(path), sr=target_sr, mono=False)
    return _to_samples_first(data), target_sr



def _time_stretch_stereo(stereo: np.ndarray, rate: float, sr: int = 44100) -> np.ndarray:
    safe_rate = float(np.clip(rate, 0.72, 1.38))
    if abs(safe_rate - 1.0) < 0.01:
        return stereo
    try:
        import pyrubberband as pyrb  # type: ignore[import-untyped]

        stretched = pyrb.time_stretch(stereo.astype(np.float64), sr, safe_rate)
        return _to_samples_first(stretched)
    except Exception:
        left = librosa.effects.time_stretch(stereo[:, 0].astype(np.float32), rate=safe_rate)
        right = librosa.effects.time_stretch(stereo[:, 1].astype(np.float32), rate=safe_rate)
        n = min(len(left), len(right))
        out = np.stack([left[:n], right[:n]], axis=1).astype(np.float32)
        return np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)


def _pitch_shift_stereo(stereo: np.ndarray, sr: int, semitones: int) -> np.ndarray:
    if semitones == 0:
        return stereo
    try:
        import pyrubberband as pyrb  # type: ignore[import-untyped]

        shifted = pyrb.pitch_shift(stereo.astype(np.float64), sr, float(semitones))
        return _to_samples_first(shifted)
    except Exception:
        left = librosa.effects.pitch_shift(stereo[:, 0].astype(np.float32), sr=sr, n_steps=float(semitones))
        right = librosa.effects.pitch_shift(stereo[:, 1].astype(np.float32), sr=sr, n_steps=float(semitones))
        n = min(len(left), len(right))
        out = np.stack([left[:n], right[:n]], axis=1).astype(np.float32)
        return np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)


def _apply_edge_fades(stereo: np.ndarray, sr: int, fade_sec: float = 0.35) -> np.ndarray:
    out = stereo.copy()
    n = len(out)
    if n < 64:
        return out
    f = min(int(max(0.02, fade_sec) * sr), n // 3)
    if f > 1:
        ramp = np.linspace(0.0, 1.0, f, dtype=np.float32)[:, None]
        out[:f] *= ramp
        out[-f:] *= ramp[::-1]
    return out


class MultiVocalMashupService:
    """
    Clean domain service for inspecting `vocal/` inputs, planning harmonic/tempo-locked
    multi-song vocal mashups, rendering mastered audio into canonical versioned directories,
    and automatically binding YouTube SEO + file metadata.
    """

    def __init__(
        self,
        vocal_root: Path = Path("vocal"),
        output_dir: Path = Path("output"),
        cover_dir: Path = Path("cover_image"),
        registry: Optional[MusicRegistryService] = None,
    ) -> None:
        self.vocal_root = Path(vocal_root)
        self.output_dir = Path(output_dir)
        self.cover_dir = Path(cover_dir)
        self.registry = registry or get_default_registry()

    def _safe_resolve_vocal(self, rel_or_abs: str) -> Path:
        raw = str(rel_or_abs or "").strip()
        if not raw:
            raise ValueError("Empty source audio path.")
        p = Path(raw)
        if not p.is_absolute():
            cand_in_vocal = (self.vocal_root / p).resolve()
            if cand_in_vocal.is_file():
                return cand_in_vocal
            cand_cwd = (self.vocal_root.resolve().parent / p).resolve()
            if cand_cwd.is_file():
                return cand_cwd
        resolved = p.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Audio input not found: '{raw}'")
        return resolved

    def _find_cached_stems(self, audio_path: Path) -> Dict[str, str]:
        """Checks vocal/<stem>/ for pre-extracted vocals/no_vocals/dry_vocal files."""
        found: Dict[str, str] = {}
        parent = audio_path.parent
        stem_folder = self.vocal_root / audio_path.stem
        search_dirs = [parent, stem_folder]
        for d in search_dirs:
            if not d.is_dir():
                continue
            for cand_name, key in (
                ("dry_vocal.wav", "vocals"),
                ("vocals.wav", "vocals"),
                ("raw_vocal.wav", "vocals"),
                ("no_vocals.wav", "no_vocals"),
                ("instrumental.wav", "no_vocals"),
            ):
                f = d / cand_name
                if f.is_file() and key not in found:
                    found[key] = str(f.resolve())
        return found

    def list_vocal_library(self, quick_analyze: bool = False) -> List[Dict[str, Any]]:
        """Lists songs and pre-extracted vocal stems available under vocal/."""
        self.vocal_root.mkdir(parents=True, exist_ok=True)
        items: List[Dict[str, Any]] = []
        seen_paths: set[str] = set()

        for fp in sorted(self.vocal_root.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in AUDIO_EXTS:
                continue
            if fp.name.startswith(".") or ".meta_tmp" in fp.name:
                continue
            res_str = str(fp.resolve())
            if res_str in seen_paths:
                continue
            seen_paths.add(res_str)

            rel = fp.relative_to(self.vocal_root).as_posix()
            stems = self._find_cached_stems(fp)
            cache_meta = fp.parent / f"{fp.stem}.dna.json"
            dna: Dict[str, Any] = {}
            if cache_meta.is_file():
                try:
                    dna = json.loads(cache_meta.read_text(encoding="utf-8"))
                except Exception:
                    dna = {}
            elif quick_analyze:
                dna = self.analyze_vocal_source(res_str, run_demucs=False)

            items.append(
                {
                    "id": rel,
                    "label": fp.stem.replace("_", " ").title(),
                    "filename": fp.name,
                    "path": f"vocal/{rel}",
                    "abs_path": res_str,
                    "size_bytes": fp.stat().st_size,
                    "bpm": dna.get("bpm"),
                    "key": dna.get("key"),
                    "duration_sec": dna.get("duration_sec"),
                    "has_vocal_stem": bool(stems.get("vocals")),
                    "has_instrumental_stem": bool(stems.get("no_vocals")),
                    "stems": stems,
                }
            )
        return items

    def save_uploaded_vocal(self, filename: str, data_url_or_b64: str) -> Dict[str, Any]:
        """Saves an uploaded audio track into vocal/uploads/ and auto-analyzes BPM & Key."""
        safe_name = re.sub(r"[^A-Za-z0-9._\-]+", "_", Path(filename).name).strip("_")
        if not safe_name:
            safe_name = f"vocal_{int(datetime.now(timezone.utc).timestamp())}.wav"
        ext = Path(safe_name).suffix.lower()
        if ext not in AUDIO_EXTS:
            raise ValueError(f"Unsupported audio format '{ext}'. Allowed: {sorted(AUDIO_EXTS)}")

        raw_b64 = data_url_or_b64.split(",", 1)[1] if "," in data_url_or_b64 else data_url_or_b64
        audio_bytes = base64.b64decode(raw_b64)
        if not audio_bytes:
            raise ValueError("Uploaded audio payload is empty.")

        dest_dir = self.vocal_root / "uploads"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / safe_name
        dest.write_bytes(audio_bytes)

        dna = self.analyze_vocal_source(str(dest), run_demucs=False)
        rel = dest.relative_to(self.vocal_root).as_posix()
        return {
            "id": rel,
            "label": dest.stem.replace("_", " ").title(),
            "filename": dest.name,
            "path": f"vocal/{rel}",
            "abs_path": str(dest.resolve()),
            "size_bytes": dest.stat().st_size,
            **dna,
        }

    def analyze_vocal_source(self, source_path: str, run_demucs: bool = False) -> Dict[str, Any]:
        fp = self._safe_resolve_vocal(source_path)
        dna_obj = analyze_file(fp, target_sr=22050)
        key_str = f"{dna_obj.key} {dna_obj.scale}".strip() if getattr(dna_obj, "scale", "") else str(dna_obj.key)
        stems = self._find_cached_stems(fp)

        if run_demucs and (not stems.get("vocals") or not stems.get("no_vocals")):
            extracted = extract_stems(fp, vocal_root=self.vocal_root, reuse=True)
            if isinstance(extracted, dict):
                if extracted.get("vocals"):
                    stems["vocals"] = str(Path(extracted["vocals"]).resolve())
                if extracted.get("no_vocals"):
                    stems["no_vocals"] = str(Path(extracted["no_vocals"]).resolve())

        result = {
            "path": str(fp),
            "bpm": round(float(dna_obj.bpm), 1),
            "key": key_str,
            "duration_sec": round(float(dna_obj.duration_sec), 2),
            "stems": stems,
            "has_vocal_stem": bool(stems.get("vocals")),
            "has_instrumental_stem": bool(stems.get("no_vocals")),
        }
        try:
            cache_meta = fp.parent / f"{fp.stem}.dna.json"
            cache_meta.write_text(json.dumps(result, indent=2), encoding="utf-8")
        except Exception:
            pass
        return result

    def plan_mashup(self, req: MashupPlanRequest) -> Dict[str, Any]:
        if not req.sources:
            raise ValueError("Select at least 1 song input (2+ recommended for multi-song vocal mashup).")

        style_spec = self.registry.get_style(req.style)
        lang_spec = self.registry.get_language(req.language)

        analyzed_slots: List[Dict[str, Any]] = []
        bpms: List[float] = []
        first_key: Optional[str] = None

        for idx, slot in enumerate(req.sources):
            fp = self._safe_resolve_vocal(slot.source_path)
            if slot.detected_bpm and slot.detected_key:
                bpm, key_str = float(slot.detected_bpm), str(slot.detected_key)
                dur_sec = float(slot.end_sec or 0.0)
                stems = self._find_cached_stems(fp)
            else:
                info = self.analyze_vocal_source(str(fp), run_demucs=False)
                bpm = float(info["bpm"])
                key_str = str(info["key"])
                dur_sec = float(info["duration_sec"])
                stems = info["stems"]

            if bpm > 0:
                bpms.append(bpm)
            if first_key is None and key_str:
                first_key = key_str

            analyzed_slots.append(
                {
                    "index": idx,
                    "slot": slot.model_dump(mode="json"),
                    "abs_path": str(fp),
                    "label": slot.label or fp.stem.replace("_", " ").title(),
                    "detected_bpm": round(bpm, 1),
                    "detected_key": key_str,
                    "duration_sec": dur_sec,
                    "stems": stems,
                }
            )

        master_bpm = float(
            req.master_bpm
            or (style_spec.default_bpm if style_spec else 0)
            or (sum(bpms) / len(bpms) if bpms else 128.0)
        )
        if req.master_key:
            master_key = str(req.master_key).strip()
        else:
            slot_keys = [str(e["detected_key"]) for e in analyzed_slots if e.get("detected_key")]
            first_parsed = _parse_key_signature(first_key)
            prefer_minor = (first_parsed[1] == "minor") if first_parsed else True
            centered = _suggest_centered_master_key(slot_keys, prefer_minor=prefer_minor)
            if centered and first_key:
                max_from_first = max(
                    abs(compute_pitch_shift_semitones(k, first_key)[0]) for k in slot_keys
                )
                master_key = centered if max_from_first > 4 else first_key
            else:
                master_key = str(first_key or "A minor").strip()

        warnings: List[str] = []
        plan_tracks: List[Dict[str, Any]] = []
        for entry in analyzed_slots:
            s_bpm = float(entry["detected_bpm"] or master_bpm)
            stretch_ratio = round(master_bpm / s_bpm, 3) if s_bpm > 0 else 1.0
            semitones, compat = compute_pitch_shift_semitones(entry["detected_key"], master_key, max_semitones=4)

            if stretch_ratio < 0.82 or stretch_ratio > 1.25:
                warnings.append(
                    f"'{entry['label']}' tempo ratio ({stretch_ratio:.2f}x from {s_bpm} -> {master_bpm} BPM) is wide; consider choosing a closer Master BPM."
                )
            if compat == "caution":
                warnings.append(
                    f"'{entry['label']}' ({entry['detected_key']}) requires a wide {semitones:+d} st harmonic shift to match {master_key}; consider a midpoint Master Key for natural vocal timbre."
                )

            plan_tracks.append(
                {
                    "index": entry["index"],
                    "label": entry["label"],
                    "source_path": entry["slot"]["source_path"],
                    "role": entry["slot"]["role"],
                    "use_stem": entry["slot"]["use_stem"],
                    "detected_bpm": entry["detected_bpm"],
                    "detected_key": entry["detected_key"],
                    "stretch_ratio": stretch_ratio,
                    "pitch_shift_semitones": semitones,
                    "harmonic_compatibility": compat,
                    "start_sec": entry["slot"]["start_sec"],
                    "end_sec": entry["slot"]["end_sec"],
                    "target_offset_sec": entry["slot"]["target_offset_sec"],
                    "gain_db": entry["slot"]["gain_db"],
                    "has_vocal_stem": bool(entry["stems"].get("vocals")),
                    "has_instrumental_stem": bool(entry["stems"].get("no_vocals")),
                }
            )

        return {
            "title": req.title,
            "style": style_spec.id if style_spec else req.style,
            "style_label": style_spec.label if style_spec else req.style.replace("_", " ").title(),
            "language": lang_spec.code if lang_spec else req.language,
            "language_label": lang_spec.label if lang_spec else req.language,
            "master_bpm": round(master_bpm, 1),
            "master_key": master_key,
            "target_lufs": style_spec.target_lufs if style_spec else -9.5,
            "vocal_pocket_db": style_spec.vocal_pocket_db if style_spec else -3.0,
            "default_video_mode": style_spec.default_video_mode if style_spec else "bass_quake",
            "tracks": plan_tracks,
            "warnings": warnings,
            "ready": len(plan_tracks) >= 1,
        }

    def render_mashup(
        self,
        req: MashupRenderRequest,
        *,
        trend_service: Any = None,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        metadata_defaults_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        plan = self.plan_mashup(req)
        sr = 44100
        style_spec = self.registry.get_style(plan["style"])
        lang_spec = self.registry.get_language(plan["language"])
        master_bpm = float(plan["master_bpm"])
        master_key = str(plan["master_key"])
        target_lufs = float(plan["target_lufs"])
        vocal_pocket_db = float(plan["vocal_pocket_db"])

        lead_clips: List[Tuple[int, np.ndarray]] = []
        harmony_clips: List[Tuple[int, np.ndarray]] = []
        backing_clips: List[Tuple[int, np.ndarray]] = []
        covered_bed_ranges: List[Tuple[int, int]] = []
        source_names: List[str] = []

        for idx, slot in enumerate(req.sources):
            tplan = plan["tracks"][idx]
            fp = self._safe_resolve_vocal(slot.source_path)
            stems = self._find_cached_stems(fp)

            if req.extract_stems_if_missing and slot.use_stem in {"vocals", "no_vocals"} and not stems.get(slot.use_stem):
                info = self.analyze_vocal_source(str(fp), run_demucs=True)
                stems = info["stems"]

            chosen_file = fp
            if slot.use_stem == "vocals" and stems.get("vocals"):
                chosen_file = Path(stems["vocals"])
            elif slot.use_stem == "no_vocals" and stems.get("no_vocals"):
                chosen_file = Path(stems["no_vocals"])

            stereo, _ = _load_audio_stereo(chosen_file, target_sr=sr)
            start_samp = max(0, int(float(slot.start_sec or 0.0) * sr))
            end_samp = (
                min(len(stereo), int(float(slot.end_sec) * sr))
                if slot.end_sec is not None and float(slot.end_sec) > float(slot.start_sec or 0.0)
                else len(stereo)
            )
            seg = stereo[start_samp:end_samp]
            if len(seg) < sr // 4:
                seg = stereo

            # Tempo lock + harmonic pitch shift
            seg = _time_stretch_stereo(seg, float(tplan["stretch_ratio"]), sr=sr)
            seg = _pitch_shift_stereo(seg, sr, int(tplan["pitch_shift_semitones"]))
            seg = _apply_edge_fades(seg, sr, fade_sec=float(slot.fade_sec or 0.35))
            seg = (seg * _db_to_gain(float(slot.gain_db or 0.0))).astype(np.float32)

            offset_samp = max(0, int(float(slot.target_offset_sec or 0.0) * sr))
            source_names.append(tplan["label"])

            if slot.role == "backing_bed" or slot.use_stem == "no_vocals":
                backing_clips.append((offset_samp, seg))
                covered_bed_ranges.append((offset_samp, offset_samp + len(seg)))
            else:
                is_harmony = slot.role == "harmony_layer"
                vocal_board = Pedalboard(
                    [
                        HighpassFilter(cutoff_frequency_hz=120.0 if is_harmony else 95.0),
                        Compressor(threshold_db=-18.0, ratio=3.0, attack_ms=8.0, release_ms=90.0),
                        Reverb(
                            room_size=0.30 if is_harmony else 0.22,
                            damping=0.55,
                            wet_level=0.16 if is_harmony else 0.09,
                            dry_level=0.88 if is_harmony else 0.95,
                        ),
                    ]
                )
                polished = _unwrap_audio(_apply_board(_to_channels_first(seg), sr, vocal_board))
                if is_harmony:
                    mid = 0.5 * (polished[:, 0] + polished[:, 1])
                    side = 0.5 * (polished[:, 0] - polished[:, 1]) * 1.35
                    polished = np.stack([mid + side, mid - side], axis=1).astype(np.float32)
                    harmony_clips.append((offset_samp, polished))
                else:
                    lead_clips.append((offset_samp, polished))

                # Fill uncovered timeline windows with time/key-locked source instrumental when backing_mode == source_instrumental
                if req.backing_mode == "source_instrumental" and stems.get("no_vocals"):
                    bed_stereo, _ = _load_audio_stereo(Path(stems["no_vocals"]), target_sr=sr)
                    bed_seg = bed_stereo[start_samp:end_samp] if end_samp <= len(bed_stereo) else bed_stereo
                    bed_seg = _time_stretch_stereo(bed_seg, float(tplan["stretch_ratio"]), sr=sr)
                    bed_seg = _pitch_shift_stereo(bed_seg, sr, int(tplan["pitch_shift_semitones"]))
                    bed_seg = _apply_edge_fades(bed_seg, sr, fade_sec=0.45)
                    bed_end = offset_samp + len(bed_seg)
                    overlaps_existing = any(
                        max(offset_samp, s0) < min(bed_end, e0) - int(0.5 * sr)
                        for s0, e0 in covered_bed_ranges
                    )
                    if not overlaps_existing:
                        backing_clips.append((offset_samp, bed_seg))
                        covered_bed_ranges.append((offset_samp, bed_end))

        all_vocal_clips = lead_clips + harmony_clips
        total_samples = max(
            [off + len(clip) for off, clip in (all_vocal_clips + backing_clips)] or [sr * 4]
        )
        lead_bus = np.zeros((total_samples, 2), dtype=np.float32)
        for off, clip in lead_clips:
            lead_bus[off : off + len(clip)] += clip

        harmony_bus = np.zeros((total_samples, 2), dtype=np.float32)
        for off, clip in harmony_clips:
            harmony_bus[off : off + len(clip)] += clip

        if len(harmony_clips) > 0 and len(lead_clips) > 0:
            harmony_bus = _unwrap_audio(
                _vocal_mid_pocket(_to_channels_first(harmony_bus), _to_channels_first(lead_bus), sr, duck_db=2.5)
            )
        vocal_bus = (lead_bus + harmony_bus * 0.85).astype(np.float32)

        backing_bus = np.zeros((total_samples, 2), dtype=np.float32)
        for off, clip in backing_clips:
            backing_bus[off : off + len(clip)] += clip

        # Dynamic mid-pocket ducking on backing bed when vocals are active
        if len(backing_clips) > 0 and len(all_vocal_clips) > 0:
            backing_bus = _unwrap_audio(
                _vocal_mid_pocket(
                    _to_channels_first(backing_bus),
                    _to_channels_first(vocal_bus),
                    sr,
                    duck_db=abs(vocal_pocket_db),
                )
            )

        raw_mix = (backing_bus * 0.88 + vocal_bus * 0.95).astype(np.float32)
        peak = float(np.max(np.abs(raw_mix))) if len(raw_mix) else 0.0
        if peak > 0.95:
            raw_mix = (raw_mix / peak) * 0.92

        # Final studio LUFS match + peak-gated -1.0 dBFS ceiling (no Pedalboard makeup-gain overshoot)
        master = _unwrap_audio(_match_lufs(_to_channels_first(raw_mix), sr, target_lufs=target_lufs, max_gain_db=10.0))
        m_peak = float(np.max(np.abs(master))) if len(master) else 0.0
        ceiling_lin = 0.8912509  # -1.0 dBFS
        if m_peak > ceiling_lin:
            ceiling_board = Pedalboard(
                [
                    Gain(gain_db=0.9),
                    Limiter(threshold_db=-0.1, release_ms=80.0),
                    Gain(gain_db=-1.0),
                ]
            )
            master = _unwrap_audio(_apply_board(_to_channels_first(master), sr, ceiling_board))
            post_peak = float(np.max(np.abs(master))) if len(master) else 0.0
            if post_peak > ceiling_lin:
                master = (master * (ceiling_lin / post_peak)).astype(np.float32)

        base_slug = strip_version_suffix(req.slug or _safe_slug(req.title))
        ver_num, ver_dir = _allocate_next_version_dir(self.output_dir, base_slug)
        ver_dir.mkdir(parents=True, exist_ok=True)

        raw_wav = ver_dir / f"{base_slug}_v{ver_num}_raw.wav"
        master_wav = ver_dir / f"{base_slug}_v{ver_num}_master.wav"
        sf.write(str(raw_wav), raw_mix, sr, subtype="PCM_24")
        sf.write(str(master_wav), master, sr, subtype="PCM_24")

        stems_dir = ver_dir / "stems"
        stems_dir.mkdir(parents=True, exist_ok=True)
        vocal_bus_wav = stems_dir / "vocal_bus.wav"
        backing_bus_wav = stems_dir / "backing_bus.wav"
        sf.write(str(vocal_bus_wav), vocal_bus, sr, subtype="PCM_24")
        sf.write(str(backing_bus_wav), backing_bus, sr, subtype="PCM_24")

        mp3_path = ver_dir / f"{base_slug}_v{ver_num}.mp3"
        mp3_str = ""
        ffmpeg = shutil.which("ffmpeg")
        if req.export_mp3 and ffmpeg:
            proc = subprocess.run(
                [ffmpeg, "-y", "-v", "error", "-i", str(master_wav), "-b:a", "320k", str(mp3_path)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and mp3_path.is_file():
                mp3_str = str(mp3_path.resolve())

        duration_sec = round(total_samples / float(sr), 2)
        lyrics_blocks: List[str] = []
        for idx, slot in enumerate(req.sources):
            if slot.lyrics_snippet.strip():
                lyrics_blocks.append(f"[Vocal {idx + 1}: {plan['tracks'][idx]['label']}]\n{slot.lyrics_snippet.strip()}")
        if req.custom_lyrics.strip():
            lyrics_blocks.append(f"[Custom Lyrics Mix]\n{req.custom_lyrics.strip()}")
        combined_lyrics = "\n\n".join(lyrics_blocks)

        spec_dict: Dict[str, Any] = {
            "mode": "mashup",
            "slug": base_slug,
            "title": req.title.strip() or base_slug.replace("_", " ").title(),
            "style": plan["style"],
            "bpm": int(round(master_bpm)),
            "duration": int(round(duration_sec)),
            "key": master_key,
            "target_lufs": target_lufs,
            "lang": plan["language"],
            "voice_type": "duet" if len(all_vocal_clips) > 1 else "male",
            "video_mode": plan["default_video_mode"],
            "cover_path": req.cover_path,
            "prompt": style_spec.acestep_tags if style_spec else plan["style_label"],
            "lyrics_text": combined_lyrics,
            "mashup_sources": source_names,
        }

        seo_kit: Optional[Dict[str, Any]] = None
        if req.auto_generate_seo:
            default_query = (
                req.search_query
                or f"{req.title} {' '.join(source_names[:2])} {plan['style_label']} {plan['language_label']} {int(round(master_bpm))} bpm mashup"
            )
            seo_kit = generate_youtube_seo_kit(
                spec_dict,
                trend_service=trend_service,
                llm_fn=llm_fn,
                search_query=default_query,
                category="mashup",
                version=ver_num,
                has_video_mp4=False,
                has_thumbnail_or_cover=bool(req.cover_path),
                audio_judge_score=None,
            )
            save_seo_kit_to_disk(self.output_dir, base_slug, ver_dir, seo_kit)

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
            meta["custom_tags"]["workflow_mode"] = "mashup"
            meta["custom_tags"]["language"] = lang_spec.label if lang_spec else plan["language"]
            meta["custom_tags"]["mashup_sources"] = " x ".join(source_names)

            embed_results: List[Dict[str, Any]] = []
            for fp_str in [mp3_str, str(master_wav.resolve())]:
                if fp_str and Path(fp_str).is_file():
                    embed_results.append(embed_metadata_into_file(Path(fp_str), meta))

            review = review_music_metadata(
                meta,
                spec=spec_dict,
                seo_kit=seo_kit,
                defaults=defaults,
                has_cover_or_thumb=bool(req.cover_path),
                has_audio_file=True,
                has_video_mp4=False,
                llm_fn=None,
            )
            meta_record = {
                "version": ver_num,
                "base_slug": base_slug,
                "metadata": meta,
                "review": review,
                "embed_results": embed_results,
                "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            }
            save_metadata_to_disk(self.output_dir, base_slug, ver_dir, meta_record)

        manifest = {
            "version": ver_num,
            "base_slug": base_slug,
            "spec": spec_dict,
            "plan": plan,
            "artifacts": {
                "track_dir": str(ver_dir.resolve()),
                "raw_wav": str(raw_wav.resolve()),
                "master_wav": str(master_wav.resolve()),
                "mp3": mp3_str,
                "duration_sec": duration_sec,
                "stems": {
                    "vocal_bus": str(vocal_bus_wav.resolve()),
                    "backing_bus": str(backing_bus_wav.resolve()),
                },
            },
            "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
        (ver_dir / "mashup_manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        # Also write track.json so existing catalog backfill & disk run loaders pick it up automatically
        (ver_dir / "track.json").write_text(
            json.dumps(
                {
                    "slug": base_slug,
                    "title": spec_dict["title"],
                    "mode": "mashup",
                    "style": spec_dict["style"],
                    "bpm": spec_dict["bpm"],
                    "key": spec_dict["key"],
                    "lang": spec_dict["lang"],
                    "duration": spec_dict["duration"],
                    "master_wav": str(master_wav.resolve()),
                    "mp3": mp3_str,
                    "mashup_sources": source_names,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        return {
            "thread_id": f"disk_{base_slug}",
            "base_slug": base_slug,
            "version": ver_num,
            "spec": spec_dict,
            "plan": plan,
            "artifacts": manifest["artifacts"],
            "seo_report": seo_kit,
            "metadata_record": meta_record,
        }
