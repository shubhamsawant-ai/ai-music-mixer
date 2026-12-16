from __future__ import annotations

import base64
import json
import logging
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple

import librosa
import numpy as np
import soundfile as sf
from pedalboard import Compressor, Gain, HighpassFilter, Limiter, Pedalboard, Reverb
from pydantic import BaseModel, Field

from studio.orchestrator.assist import _extract_json
from studio.orchestrator.version_utils import discover_versions, strip_version_suffix
from studio.pipeline.analyzer import analyze_file
from studio.pipeline.stems import extract_stems
from studio.pipeline.step3_producer_mix import _apply_board, _match_lufs, _vocal_mid_pocket
from studio.services.ai_metadata_seo_service import generate_ai_release_package
from studio.services.music_registry import MusicRegistryService, get_default_registry
from studio.services.style_remix_service import probe_audio_duration_sec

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
    source_duration_sec: Optional[float] = None
    lyrics_snippet: str = ""
    pulled_lines: List[str] = Field(default_factory=list)


class MashupPlanRequest(BaseModel):
    title: str = "Multi-Song Vocal Mashup"
    style: str = "bollywood_club_mashup"
    language: str = "hinglish"
    master_bpm: Optional[float] = None
    master_key: Optional[str] = None
    backing_mode: Literal["source_instrumental", "none"] = "source_instrumental"
    custom_lyrics: str = ""
    use_ai_lyrics: bool = True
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


def calculate_mashup_duration_sec(
    source_durations_sec: Sequence[float],
    *,
    crossfade_allowance_sec: float = 6.0,
) -> float:
    valid = [float(d) for d in source_durations_sec if d is not None and float(d) > 1.0]
    if not valid:
        return 180.0
    if len(valid) == 1:
        return round(valid[0], 2)
    mean_dur = sum(valid) / float(len(valid))
    bridge = min(18.0, max(0.0, (len(valid) - 1) * (crossfade_allowance_sec / 2.0)))
    return round(mean_dur + bridge, 2)


def extract_song_lyric_lines(audio_path: Path, vocal_root: Path = Path("vocal")) -> List[str]:
    fp = Path(audio_path)
    for cand in (
        fp.parent / "vocal_map.json",
        Path(vocal_root) / fp.stem / "vocal_map.json",
        fp.with_suffix(".txt"),
        fp.parent / f"{fp.stem}.lyrics.txt",
    ):
        if not cand.is_file():
            continue
        try:
            if cand.suffix.lower() == ".json":
                data = json.loads(cand.read_text(encoding="utf-8"))
                raw_lyr = data.get("lyrics")
                if isinstance(raw_lyr, list):
                    lines = [
                        str(item.get("text", "")).strip()
                        for item in raw_lyr
                        if isinstance(item, dict) and str(item.get("text", "")).strip()
                    ]
                    if lines:
                        return lines
                elif isinstance(raw_lyr, str) and raw_lyr.strip():
                    return [ln.strip() for ln in raw_lyr.splitlines() if ln.strip()]
            else:
                lines = [ln.strip() for ln in cand.read_text(encoding="utf-8").splitlines() if ln.strip()]
                if lines:
                    return lines
        except Exception:
            continue
    return []


def compose_ai_mashup_lyrics(
    *,
    title: str,
    sources: Sequence[VocalSourceSlot],
    style_label: str,
    language_label: str,
    custom_lyrics: str = "",
    llm_fn: Optional[Callable[[str, str], str]] = None,
) -> str:
    pulled_entries: List[Dict[str, Any]] = []
    for idx, slot in enumerate(sources):
        lines = [ln.strip() for ln in (slot.pulled_lines or []) if str(ln).strip()]
        if slot.lyrics_snippet.strip():
            for ln in slot.lyrics_snippet.splitlines():
                s = ln.strip()
                if s and s not in lines:
                    lines.append(s)
        pulled_entries.append({
            "track": idx + 1,
            "label": slot.label or Path(slot.source_path).stem.replace("_", " ").title(),
            "role": slot.role,
            "pulled_lines": lines,
        })
    if not any(e["pulled_lines"] for e in pulled_entries) and not custom_lyrics.strip():
        return ""
    if callable(llm_fn):
        try:
            parsed = _extract_json(
                llm_fn(
                    "You are a master mashup producer and lyricist. Combine pulled lyric lines into cohesive [Section] mashup lyrics in the requested style/language. Return JSON: {\"lyrics_text\": str}.",
                    json.dumps(
                        {
                            "title": title,
                            "style": style_label,
                            "language": language_label,
                            "tracks": pulled_entries,
                            "custom": custom_lyrics.strip(),
                        },
                        ensure_ascii=False,
                    ),
                )
            )
            composed = str(parsed.get("lyrics_text") or "").strip()
            if composed:
                return composed + "\n"
        except Exception:
            pass
    blocks: List[str] = [f"[Intro]\n[Instrumental - {style_label} groove build]"]
    for idx, entry in enumerate(pulled_entries):
        if entry["pulled_lines"]:
            sec_tag = (
                f"[Drop / Hook Blend: {entry['label']}]"
                if entry["role"] == "hook_vocal"
                else f"[Verse {idx + 1}: {entry['label']}]"
            )
            blocks.append(f"{sec_tag}\n" + "\n".join(entry["pulled_lines"]))
    if custom_lyrics.strip():
        blocks.append(f"[Mashup Bridge & Drop Chant]\n{custom_lyrics.strip()}")
    blocks.append(f"[Outro]\n[Instrumental - {style_label} DJ mix-out]")
    return "\n\n".join(blocks).strip() + "\n"


def _parse_key_signature(key_str: Optional[str]) -> Optional[Tuple[int, str]]:
    text = str(key_str or "").strip()
    if not text:
        return None
    m = re.match(r"^([A-Ga-g][#b]?)\s*(minor|major|min|maj|m)?", text)
    if not m:
        return None
    pc = _NOTE_TO_PC.get(m.group(1).upper())
    if pc is None:
        return None
    mode = "minor" if (m.group(2) or "major").lower() in {"minor", "min", "m"} else "major"
    return pc, mode


_PC_TO_MAJOR_KEY = (
    "C major", "C# major", "D major", "Eb major", "E major", "F major",
    "F# major", "G major", "Ab major", "A major", "Bb major", "B major",
)
_PC_TO_MINOR_KEY = (
    "A minor", "Bb minor", "B minor", "C minor", "C# minor", "D minor",
    "Eb minor", "E minor", "F minor", "F# minor", "G minor", "G# minor",
)


def _suggest_centered_master_key(keys: List[str], prefer_minor: bool = True) -> Optional[str]:
    parsed = [p for k in keys if (p := _parse_key_signature(k)) is not None]
    if len(parsed) < 2:
        return None
    rels = [((pc + 3) % 12 if mode == "minor" else pc) for pc, mode in parsed]
    best_rel, best_max, best_sum = rels[0], 12, 144
    for cand in range(12):
        shifts = [abs(((cand - r + 6) % 12) - 6) for r in rels]
        if (max(shifts), sum(shifts)) < (best_max, best_sum):
            best_rel, best_max, best_sum = cand, max(shifts), sum(shifts)
    return _PC_TO_MINOR_KEY[best_rel] if prefer_minor else _PC_TO_MAJOR_KEY[best_rel]


def compute_pitch_shift_semitones(
    source_key: Optional[str],
    target_key: Optional[str],
    max_semitones: int = 4,
) -> Tuple[int, str]:
    src, tgt = _parse_key_signature(source_key), _parse_key_signature(target_key)
    if src is None or tgt is None:
        return 0, "unknown"
    src_rel = (src[0] + 3) % 12 if src[1] == "minor" else src[0]
    tgt_rel = (tgt[0] + 3) % 12 if tgt[1] == "minor" else tgt[0]
    delta = (tgt_rel - src_rel) % 12
    if delta > 6:
        delta -= 12
    compat = "excellent" if abs(delta) <= 2 else ("good" if abs(delta) <= max_semitones else "caution")
    return int(delta), compat


def _allocate_next_version_dir(output_dir: Path, base_slug: str) -> Tuple[int, Path]:
    base = strip_version_suffix(base_slug)
    existing = discover_versions(Path(output_dir), base)
    next_ver = max((int(v.get("version") or 0) for v in existing), default=0) + 1
    return next_ver, Path(output_dir) / base / f"{base}_v{next_ver}"


def _safe_slug(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_") or "mfx_mashup"


def _db_to_gain(db: float) -> float:
    return float(10.0 ** (float(db) / 20.0))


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


def _load_audio_stereo(path: Path, target_sr: int = 44100) -> Tuple[np.ndarray, int]:
    data, _ = librosa.load(str(path), sr=target_sr, mono=False)
    return _to_samples_first(data), target_sr


def _time_stretch_stereo(stereo: np.ndarray, rate: float, sr: int = 44100) -> np.ndarray:
    safe_rate = float(np.clip(rate, 0.72, 1.38))
    if abs(safe_rate - 1.0) < 0.01:
        return stereo
    left = librosa.effects.time_stretch(stereo[:, 0].astype(np.float32), rate=safe_rate)
    right = librosa.effects.time_stretch(stereo[:, 1].astype(np.float32), rate=safe_rate)
    n = min(len(left), len(right))
    return np.nan_to_num(
        np.stack([left[:n], right[:n]], axis=1).astype(np.float32),
        nan=0.0, posinf=0.0, neginf=0.0,
    )


def _pitch_shift_stereo(stereo: np.ndarray, sr: int, semitones: int) -> np.ndarray:
    if semitones == 0:
        return stereo
    left = librosa.effects.pitch_shift(stereo[:, 0].astype(np.float32), sr=sr, n_steps=float(semitones))
    right = librosa.effects.pitch_shift(stereo[:, 1].astype(np.float32), sr=sr, n_steps=float(semitones))
    n = min(len(left), len(right))
    return np.nan_to_num(
        np.stack([left[:n], right[:n]], axis=1).astype(np.float32),
        nan=0.0, posinf=0.0, neginf=0.0,
    )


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


class MultiTrackMashupService:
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
            for base in (self.vocal_root, self.vocal_root.resolve().parent):
                cand = (base / p).resolve()
                if cand.is_file():
                    return cand
        resolved = p.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Audio input not found: '{raw}'")
        return resolved

    def _find_cached_stems(self, audio_path: Path) -> Dict[str, str]:
        found: Dict[str, str] = {}
        for d in (audio_path.parent, self.vocal_root / audio_path.stem):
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
        self.vocal_root.mkdir(parents=True, exist_ok=True)
        items: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for fp in sorted(self.vocal_root.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in AUDIO_EXTS or fp.name.startswith(".") or ".meta_tmp" in fp.name:
                continue
            res_str = str(fp.resolve())
            if res_str in seen:
                continue
            seen.add(res_str)
            rel = fp.relative_to(self.vocal_root).as_posix()
            stems = self._find_cached_stems(fp)
            dna: Dict[str, Any] = {}
            cache_meta = fp.parent / f"{fp.stem}.dna.json"
            if cache_meta.is_file():
                try:
                    dna = json.loads(cache_meta.read_text(encoding="utf-8"))
                except Exception:
                    dna = {}
            elif quick_analyze:
                dna = self.analyze_vocal_source(res_str, run_demucs=False)
            dur = dna.get("duration_sec")
            if dur is None:
                try:
                    dur = probe_audio_duration_sec(fp)
                except Exception:
                    dur = None
            items.append({
                "id": rel,
                "label": fp.stem.replace("_", " ").title(),
                "filename": fp.name,
                "path": f"vocal/{rel}",
                "abs_path": res_str,
                "size_bytes": fp.stat().st_size,
                "bpm": dna.get("bpm"),
                "key": dna.get("key"),
                "duration_sec": dur,
                "has_vocal_stem": bool(stems.get("vocals")),
                "has_instrumental_stem": bool(stems.get("no_vocals")),
                "lyric_lines": extract_song_lyric_lines(fp, vocal_root=self.vocal_root),
                "stems": stems,
            })
        return items

    def save_uploaded_vocal(self, filename: str, data_url_or_b64: str) -> Dict[str, Any]:
        safe_name = (
            re.sub(r"[^A-Za-z0-9._\-]+", "_", Path(filename).name).strip("_")
            or f"vocal_{int(datetime.now(timezone.utc).timestamp())}.wav"
        )
        if Path(safe_name).suffix.lower() not in AUDIO_EXTS:
            raise ValueError("Unsupported audio format.")
        raw_b64 = data_url_or_b64.split(",", 1)[1] if "," in data_url_or_b64 else data_url_or_b64
        audio_bytes = base64.b64decode(raw_b64)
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
                for k in ("vocals", "no_vocals"):
                    if extracted.get(k):
                        stems[k] = str(Path(extracted[k]).resolve())
        result = {
            "path": str(fp),
            "bpm": round(float(dna_obj.bpm), 1),
            "key": key_str,
            "duration_sec": round(float(dna_obj.duration_sec), 2),
            "stems": stems,
            "has_vocal_stem": bool(stems.get("vocals")),
            "has_instrumental_stem": bool(stems.get("no_vocals")),
            "lyric_lines": extract_song_lyric_lines(fp, vocal_root=self.vocal_root),
        }
        try:
            (fp.parent / f"{fp.stem}.dna.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        except Exception:
            pass
        return result

    def plan_mashup(
        self,
        req: MashupPlanRequest,
        *,
        llm_fn: Optional[Callable[[str, str], str]] = None,
    ) -> Dict[str, Any]:
        if not req.sources:
            raise ValueError("Select at least 1 song input.")
        style_spec = self.registry.get_style(req.style)
        lang_spec = self.registry.get_language(req.language)
        style_label = style_spec.label if style_spec else req.style.replace("_", " ").title()
        lang_label = lang_spec.label if lang_spec else req.language

        analyzed_slots: List[Dict[str, Any]] = []
        bpms: List[float] = []
        source_durations: List[float] = []
        first_key: Optional[str] = None
        for idx, slot in enumerate(req.sources):
            fp = self._safe_resolve_vocal(slot.source_path)
            if slot.detected_bpm and slot.detected_key:
                bpm, key_str = float(slot.detected_bpm), str(slot.detected_key)
                dur_sec = float(slot.source_duration_sec or slot.end_sec or probe_audio_duration_sec(fp))
                stems = self._find_cached_stems(fp)
                avail_lines = extract_song_lyric_lines(fp, vocal_root=self.vocal_root)
            else:
                info = self.analyze_vocal_source(str(fp), run_demucs=False)
                bpm = float(info["bpm"])
                key_str = str(info["key"])
                dur_sec = float(slot.source_duration_sec or info["duration_sec"])
                stems = info["stems"]
                avail_lines = info.get("lyric_lines") or []
            if bpm > 0:
                bpms.append(bpm)
            if dur_sec > 0:
                source_durations.append(dur_sec)
            if first_key is None and key_str:
                first_key = key_str
            analyzed_slots.append({
                "index": idx,
                "slot": slot.model_dump(mode="json"),
                "abs_path": str(fp),
                "label": slot.label or fp.stem.replace("_", " ").title(),
                "detected_bpm": round(bpm, 1),
                "detected_key": key_str,
                "duration_sec": dur_sec,
                "stems": stems,
                "available_lyric_lines": avail_lines,
            })

        calc_dur = calculate_mashup_duration_sec(source_durations)
        mins, secs = int(calc_dur // 60), int(round(calc_dur % 60))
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
            centered = _suggest_centered_master_key(
                slot_keys, prefer_minor=(first_parsed[1] == "minor") if first_parsed else True
            )
            master_key = (
                centered
                if (centered and first_key and max(abs(compute_pitch_shift_semitones(k, first_key)[0]) for k in slot_keys) > 4)
                else str(first_key or "A minor").strip()
            )

        plan_tracks = []
        for entry in analyzed_slots:
            s_bpm = float(entry["detected_bpm"] or master_bpm)
            stretch_ratio = round(master_bpm / s_bpm, 3) if s_bpm > 0 else 1.0
            semitones, compat = compute_pitch_shift_semitones(entry["detected_key"], master_key, max_semitones=4)
            plan_tracks.append({
                "index": entry["index"],
                "label": entry["label"],
                "source_path": entry["slot"]["source_path"],
                "role": entry["slot"]["role"],
                "use_stem": entry["slot"]["use_stem"],
                "detected_bpm": entry["detected_bpm"],
                "detected_key": entry["detected_key"],
                "source_duration_sec": entry["duration_sec"],
                "stretch_ratio": stretch_ratio,
                "pitch_shift_semitones": semitones,
                "harmonic_compatibility": compat,
                "start_sec": entry["slot"]["start_sec"],
                "end_sec": entry["slot"]["end_sec"],
                "target_offset_sec": entry["slot"]["target_offset_sec"],
                "gain_db": entry["slot"]["gain_db"],
                "pulled_lines": entry["slot"].get("pulled_lines") or [],
                "available_lyric_lines": entry["available_lyric_lines"],
                "has_vocal_stem": bool(entry["stems"].get("vocals")),
                "has_instrumental_stem": bool(entry["stems"].get("no_vocals")),
            })

        composed_lyrics = (
            compose_ai_mashup_lyrics(
                title=req.title,
                sources=req.sources,
                style_label=style_label,
                language_label=lang_label,
                custom_lyrics=req.custom_lyrics,
                llm_fn=llm_fn if req.use_ai_lyrics else None,
            )
            if not req.skip_lyrics
            else ""
        )
        return {
            "title": req.title,
            "style": style_spec.id if style_spec else req.style,
            "style_label": style_label,
            "language": lang_spec.code if lang_spec else req.language,
            "language_label": lang_label,
            "master_bpm": round(master_bpm, 1),
            "master_key": master_key,
            "target_lufs": style_spec.target_lufs if style_spec else -9.5,
            "vocal_pocket_db": style_spec.vocal_pocket_db if style_spec else -3.0,
            "default_video_mode": style_spec.default_video_mode if style_spec else "bass_quake",
            "duration_applicable": False,
            "calculated_duration_sec": calc_dur,
            "calculated_duration_label": f"{mins}m {secs:02d}s ({calc_dur:.1f}s — auto-calculated from {len(source_durations)} track(s))",
            "composed_lyrics": composed_lyrics,
            "tracks": plan_tracks,
            "warnings": [],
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
        plan = self.plan_mashup(req, llm_fn=llm_fn)
        sr = 44100
        style_spec = self.registry.get_style(plan["style"])
        lead_clips, harmony_clips, backing_clips, source_names = [], [], [], []
        for idx, slot in enumerate(req.sources):
            tplan = plan["tracks"][idx]
            fp = self._safe_resolve_vocal(slot.source_path)
            stems = self._find_cached_stems(fp)
            chosen = (
                Path(stems["vocals"])
                if slot.use_stem == "vocals" and stems.get("vocals")
                else (Path(stems["no_vocals"]) if slot.use_stem == "no_vocals" and stems.get("no_vocals") else fp)
            )
            stereo, _ = _load_audio_stereo(chosen, target_sr=sr)
            s_i = max(0, int(float(slot.start_sec or 0.0) * sr))
            e_i = (
                min(len(stereo), int(float(slot.end_sec) * sr))
                if slot.end_sec is not None and float(slot.end_sec) > float(slot.start_sec or 0.0)
                else len(stereo)
            )
            seg = stereo[s_i:e_i] if (e_i - s_i) >= sr // 4 else stereo
            seg = (
                _apply_edge_fades(
                    _pitch_shift_stereo(
                        _time_stretch_stereo(seg, float(tplan["stretch_ratio"]), sr=sr),
                        sr,
                        int(tplan["pitch_shift_semitones"]),
                    ),
                    sr,
                    float(slot.fade_sec or 0.35),
                )
                * _db_to_gain(float(slot.gain_db or 0.0))
            ).astype(np.float32)
            off = max(0, int(float(slot.target_offset_sec or 0.0) * sr))
            source_names.append(tplan["label"])
            if slot.role == "backing_bed" or slot.use_stem == "no_vocals":
                backing_clips.append((off, seg))
            elif slot.role == "harmony_layer":
                harmony_clips.append((off, seg))
            else:
                lead_clips.append((off, seg))

        total_samples = max([off + len(clip) for off, clip in (lead_clips + harmony_clips + backing_clips)] or [sr * 4])
        lead_bus = np.zeros((total_samples, 2), dtype=np.float32)
        for off, clip in lead_clips:
            lead_bus[off : off + len(clip)] += clip
        harmony_bus = np.zeros((total_samples, 2), dtype=np.float32)
        for off, clip in harmony_clips:
            harmony_bus[off : off + len(clip)] += clip
        vocal_bus = (lead_bus + harmony_bus * 0.85).astype(np.float32)
        backing_bus = np.zeros((total_samples, 2), dtype=np.float32)
        for off, clip in backing_clips:
            backing_bus[off : off + len(clip)] += clip
        raw_mix = (backing_bus * 0.88 + vocal_bus * 0.95).astype(np.float32)
        master = _unwrap_audio(
            _apply_board(
                _to_channels_first(_unwrap_audio(_match_lufs(_to_channels_first(raw_mix), sr, target_lufs=float(plan["target_lufs"]), max_gain_db=10.0))),
                sr,
                Pedalboard([Limiter(threshold_db=-1.0, release_ms=80.0)]),
            )
        )
        base_slug = strip_version_suffix(req.slug or _safe_slug(req.title))
        ver_num, ver_dir = _allocate_next_version_dir(self.output_dir, base_slug)
        ver_dir.mkdir(parents=True, exist_ok=True)
        raw_wav, master_wav = ver_dir / f"{base_slug}_v{ver_num}_raw.wav", ver_dir / f"{base_slug}_v{ver_num}_master.wav"
        sf.write(str(raw_wav), raw_mix, sr, subtype="PCM_24")
        sf.write(str(master_wav), master, sr, subtype="PCM_24")
        mp3_path = ver_dir / f"{base_slug}_v{ver_num}.mp3"
        mp3_str = ""
        if req.export_mp3 and shutil.which("ffmpeg"):
            proc = subprocess.run(
                [ffmpeg := shutil.which("ffmpeg"), "-y", "-v", "error", "-i", str(master_wav), "-b:a", "320k", str(mp3_path)],
                capture_output=True, text=True, timeout=30, check=False,
            )
            if proc.returncode == 0 and mp3_path.is_file():
                mp3_str = str(mp3_path.resolve())
        spec_dict = {
            "mode": "mashup",
            "slug": base_slug,
            "title": req.title.strip() or base_slug.replace("_", " ").title(),
            "style": plan["style"],
            "bpm": int(round(float(plan["master_bpm"]))),
            "duration": int(round(total_samples / float(sr))),
            "calculated_duration_sec": plan["calculated_duration_sec"],
            "key": str(plan["master_key"]),
            "target_lufs": float(plan["target_lufs"]),
            "lang": plan["language"],
            "voice_type": "duet" if len(lead_clips + harmony_clips) > 1 else "male",
            "video_mode": plan["default_video_mode"],
            "cover_path": req.cover_path,
            "prompt": style_spec.acestep_tags if style_spec else plan["style_label"],
            "lyrics_text": plan.get("composed_lyrics") or req.custom_lyrics or "",
            "mashup_sources": source_names,
        }
        rel_pack = (
            generate_ai_release_package(
                spec_dict=spec_dict,
                workflow_mode="mashup",
                output_dir=self.output_dir,
                base_slug=base_slug,
                version_dir=ver_dir,
                version=ver_num,
                master_wav=master_wav,
                mp3_path=Path(mp3_str) if mp3_str else None,
                cover_path=req.cover_path,
                trend_service=trend_service,
                llm_fn=llm_fn,
                metadata_defaults_path=metadata_defaults_path,
                embed_into_files=req.auto_embed_metadata,
            )
            if (req.auto_generate_seo or req.auto_embed_metadata)
            else {"seo_report": None, "metadata_record": None}
        )
        return {
            "thread_id": f"disk_{base_slug}",
            "base_slug": base_slug,
            "version": ver_num,
            "spec": spec_dict,
            "plan": plan,
            "artifacts": {
                "track_dir": str(ver_dir.resolve()),
                "raw_wav": str(raw_wav.resolve()),
                "master_wav": str(master_wav.resolve()),
                "mp3": mp3_str,
                "duration_sec": round(total_samples / float(sr), 2),
            },
            "seo_report": rel_pack["seo_report"] if req.auto_generate_seo else None,
            "metadata_record": rel_pack["metadata_record"] if req.auto_embed_metadata else None,
        }


MultiVocalMashupService = MultiTrackMashupService
