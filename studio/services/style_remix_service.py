from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import soundfile as sf

from studio.pipeline.audio_analysis import analyze_file
from studio.services.language_style_registry import MusicRegistryService, get_default_registry


def probe_audio_duration_sec(audio_path: Path) -> float:
    fp = Path(audio_path)
    if not fp.is_file():
        raise FileNotFoundError(f"Source audio file not found: '{fp}'")
    try:
        info = sf.info(str(fp))
        if info.samplerate > 0 and info.frames > 0:
            return round(float(info.frames) / float(info.samplerate), 2)
    except Exception:
        pass
    dna = analyze_file(fp, target_sr=22050)
    return round(float(dna.duration_sec), 2)


class StyleRemixService:
    def __init__(
        self, vocal_root: Path = Path("vocal"), registry: Optional[MusicRegistryService] = None
    ) -> None:
        self.vocal_root = Path(vocal_root)
        self.registry = registry or get_default_registry()

    def resolve_source_track(self, path_str: str) -> Path:
        raw = str(path_str or "").strip()
        if not raw:
            raise ValueError("Remix mode requires an attached source track.")
        p = Path(raw)
        if not p.is_absolute():
            for base in (self.vocal_root, self.vocal_root.resolve().parent):
                cand = (base / p).resolve()
                if cand.is_file():
                    return cand
        resolved = p.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Attached remix source track not found: '{raw}'")
        return resolved

    def inspect_remix_source(self, path_str: str, style_id: Optional[str] = None) -> Dict[str, Any]:
        fp = self.resolve_source_track(path_str)
        duration_sec = probe_audio_duration_sec(fp)
        dna = analyze_file(fp, target_sr=22050)
        key_str = f"{dna.key} {dna.scale}".strip() if getattr(dna, "scale", "") else str(dna.key)
        st_spec = self.registry.get_style(style_id) if style_id else None
        return {
            "source_path": str(fp),
            "filename": fp.name,
            "duration_sec": duration_sec,
            "duration_applicable": False,
            "duration_note": f"Auto-locked to source track length ({duration_sec:.1f}s) — manual duration is not applicable for Remix.",
            "detected_bpm": round(float(dna.bpm), 1),
            "detected_key": key_str,
            "style": st_spec.id if st_spec else (style_id or "acoustic"),
            "style_label": st_spec.label if st_spec else (style_id or "Acoustic").replace("_", " ").title(),
            "target_lufs": st_spec.target_lufs if st_spec else -10.5,
        }
