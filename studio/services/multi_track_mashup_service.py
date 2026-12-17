from __future__ import annotations

import base64
import json
import logging
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import soundfile as sf
from pedalboard import Limiter, Pedalboard

from studio.constants.multi_track_mashup_constants import AUDIO_EXTS
from studio.helpers.audio_helpers import db_to_gain
from studio.helpers.multi_track_mashup_helpers import (
    allocate_next_version_dir,
    apply_edge_fades,
    load_audio_stereo,
    parse_key_signature,
    pitch_shift_stereo,
    safe_slug,
    suggest_centered_master_key,
    time_stretch_stereo,
    to_channels_first,
    unwrap_audio,
)
from studio.helpers.producer_mix_helpers import apply_board, match_lufs
from studio.models.multi_track_mashup_models import MashupPlanRequest, VocalSourceSlot
from studio.orchestrator.ai_assistant import _extract_json
from studio.pipeline.audio_analysis import analyze_file
from studio.pipeline.stem_separation import extract_stems
from studio.services.ai_metadata_seo_service import generate_ai_release_package
from studio.services.language_style_registry import MusicRegistryService, get_default_registry
from studio.services.style_remix_service import probe_audio_duration_sec
from studio.utils.track_versions import strip_version_suffix

logger = logging.getLogger("momentumfx.mashup")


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
        pulled_entries.append(
            {
                "track": idx + 1,
                "label": slot.label or Path(slot.source_path).stem.replace("_", " ").title(),
                "role": slot.role,
                "pulled_lines": lines,
            }
        )
    if not any(e["pulled_lines"] for e in pulled_entries) and not custom_lyrics.strip():
        return ""
    if callable(llm_fn):
        try:
            parsed = _extract_json(
                llm_fn(
                    'You are a master mashup producer and lyricist. Combine pulled lyric lines into cohesive [Section] mashup lyrics in the requested style/language. Return JSON: {"lyrics_text": str}.',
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


def compute_pitch_shift_semitones(
    source_key: Optional[str],
    target_key: Optional[str],
    max_semitones: int = 4,
) -> Tuple[int, str]:
    src, tgt = parse_key_signature(source_key), parse_key_signature(target_key)
    if src is None or tgt is None:
        return 0, "unknown"
    src_rel = (src[0] + 3) % 12 if src[1] == "minor" else src[0]
    tgt_rel = (tgt[0] + 3) % 12 if tgt[1] == "minor" else tgt[0]
    delta = (tgt_rel - src_rel) % 12
    if delta > 6:
        delta -= 12
    compat = "excellent" if abs(delta) <= 2 else ("good" if abs(delta) <= max_semitones else "caution")
    return int(delta), compat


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
            if (
                not fp.is_file()
                or fp.suffix.lower() not in AUDIO_EXTS
                or fp.name.startswith(".")
                or ".meta_tmp" in fp.name
            ):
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
                    "duration_sec": dur,
                    "has_vocal_stem": bool(stems.get("vocals")),
                    "has_instrumental_stem": bool(stems.get("no_vocals")),
                    "lyric_lines": extract_song_lyric_lines(fp, vocal_root=self.vocal_root),
                    "stems": stems,
                }
            )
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
        key_str = (
            f"{dna_obj.key} {dna_obj.scale}".strip() if getattr(dna_obj, "scale", "") else str(dna_obj.key)
        )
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
                    "available_lyric_lines": avail_lines,
                }
            )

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
            first_parsed = parse_key_signature(first_key)
            centered = suggest_centered_master_key(
                slot_keys, prefer_minor=(first_parsed[1] == "minor") if first_parsed else True
            )
            master_key = (
                centered
                if (
                    centered
                    and first_key
                    and max(abs(compute_pitch_shift_semitones(k, first_key)[0]) for k in slot_keys) > 4
                )
                else str(first_key or "A minor").strip()
            )

        plan_tracks = []
        for entry in analyzed_slots:
            s_bpm = float(entry["detected_bpm"] or master_bpm)
            stretch_ratio = round(master_bpm / s_bpm, 3) if s_bpm > 0 else 1.0
            semitones, compat = compute_pitch_shift_semitones(
                entry["detected_key"], master_key, max_semitones=4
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
                }
            )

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
                else (
                    Path(stems["no_vocals"])
                    if slot.use_stem == "no_vocals" and stems.get("no_vocals")
                    else fp
                )
            )
            stereo, _ = load_audio_stereo(chosen, target_sr=sr)
            s_i = max(0, int(float(slot.start_sec or 0.0) * sr))
            e_i = (
                min(len(stereo), int(float(slot.end_sec) * sr))
                if slot.end_sec is not None and float(slot.end_sec) > float(slot.start_sec or 0.0)
                else len(stereo)
            )
            seg = stereo[s_i:e_i] if (e_i - s_i) >= sr // 4 else stereo
            seg = (
                apply_edge_fades(
                    pitch_shift_stereo(
                        time_stretch_stereo(seg, float(tplan["stretch_ratio"]), sr=sr),
                        sr,
                        int(tplan["pitch_shift_semitones"]),
                    ),
                    sr,
                    float(slot.fade_sec or 0.35),
                )
                * db_to_gain(float(slot.gain_db or 0.0))
            ).astype(np.float32)
            off = max(0, int(float(slot.target_offset_sec or 0.0) * sr))
            source_names.append(tplan["label"])
            if slot.role == "backing_bed" or slot.use_stem == "no_vocals":
                backing_clips.append((off, seg))
            elif slot.role == "harmony_layer":
                harmony_clips.append((off, seg))
            else:
                lead_clips.append((off, seg))

        total_samples = max(
            [off + len(clip) for off, clip in (lead_clips + harmony_clips + backing_clips)] or [sr * 4]
        )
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
        master = unwrap_audio(
            apply_board(
                to_channels_first(
                    unwrap_audio(
                        match_lufs(
                            to_channels_first(raw_mix),
                            sr,
                            target_lufs=float(plan["target_lufs"]),
                            max_gain_db=10.0,
                        )
                    )
                ),
                sr,
                Pedalboard([Limiter(threshold_db=-1.0, release_ms=80.0)]),
            )
        )
        base_slug = strip_version_suffix(req.slug or safe_slug(req.title))
        ver_num, ver_dir = allocate_next_version_dir(self.output_dir, base_slug)
        ver_dir.mkdir(parents=True, exist_ok=True)
        raw_wav, master_wav = (
            ver_dir / f"{base_slug}_v{ver_num}_raw.wav",
            ver_dir / f"{base_slug}_v{ver_num}_master.wav",
        )
        sf.write(str(raw_wav), raw_mix, sr, subtype="PCM_24")
        sf.write(str(master_wav), master, sr, subtype="PCM_24")
        mp3_path = ver_dir / f"{base_slug}_v{ver_num}.mp3"
        mp3_str = ""
        if req.export_mp3 and shutil.which("ffmpeg"):
            proc = subprocess.run(
                [
                    ffmpeg := shutil.which("ffmpeg"),
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(master_wav),
                    "-b:a",
                    "320k",
                    str(mp3_path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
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
