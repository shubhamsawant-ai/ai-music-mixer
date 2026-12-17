from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from studio.constants.language_style_registry_constants import (
    BUILTIN_LANGUAGES,
    BUILTIN_VOCAL_MIX_STYLES,
    EXTRA_DYNAMIC_STYLES,
)
from studio.helpers.language_style_registry_helpers import dedupe, slugify_id
from studio.models.language_style_registry_models import (
    LanguageSpec,
    RegistryFileSchema,
    StyleSpec,
    WorkflowMode,
)


class MusicRegistryService:
    """
    Thread-safe dynamic registry for music languages and vocal-mix/create/remix/mashup styles.
    Single source of truth shared by FastAPI /api/options, style_utils, seo_service,
    metadata_service, and MultiVocalMashupService.
    """

    def __init__(self, registry_path: Path = Path("data/music_registry.json")) -> None:
        self._lock = threading.RLock()
        self.registry_path = Path(registry_path)

    def _read_custom_file(self) -> RegistryFileSchema:
        if not self.registry_path.is_file():
            return RegistryFileSchema()
        try:
            raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return RegistryFileSchema(**raw)
        except Exception:
            pass
        return RegistryFileSchema()

    def _write_custom_file(self, data: RegistryFileSchema) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry_path.write_text(
            json.dumps(data.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def list_languages(self) -> List[LanguageSpec]:
        with self._lock:
            merged: Dict[str, LanguageSpec] = {lang.code: lang for lang in BUILTIN_LANGUAGES}
            custom = self._read_custom_file()
            for lang in custom.languages:
                merged[lang.code] = lang
            return list(merged.values())

    def get_language(self, code: Optional[str]) -> Optional[LanguageSpec]:
        target = str(code or "").strip().lower()
        if not target:
            return None
        for lang in self.list_languages():
            if lang.code.lower() == target or lang.label.lower() == target:
                return lang
        return None

    def upsert_language(self, payload: Dict[str, Any]) -> LanguageSpec:
        code = slugify_id(payload.get("code") or payload.get("label") or "")
        if not code:
            raise ValueError("Language code or label is required.")
        label = str(payload.get("label") or code.replace("_", " ").title()).strip()
        acestep_lang = str(
            payload.get("acestep_lang") or ("hi" if code in {"hinglish", "punglish"} else "en")
        ).strip()
        script_hint = str(
            payload.get("script_hint") or f"Natural phonetic phrasing for {label} vocals."
        ).strip()

        raw_kw = payload.get("seo_keywords") or []
        if isinstance(raw_kw, str):
            seo_kw = [k.strip() for k in raw_kw.split(",") if k.strip()]
        else:
            seo_kw = [str(k).strip() for k in raw_kw if str(k).strip()]
        if not seo_kw:
            seo_kw = [f"{label.lower()} remix", f"{label.lower()} mashup"]

        raw_h = payload.get("seo_hashtags") or []
        if isinstance(raw_h, str):
            seo_h = [h.strip() for h in re.split(r"[\s,]+", raw_h) if h.strip()]
        else:
            seo_h = [str(h).strip() for h in raw_h if str(h).strip()]
        seo_h = [h if h.startswith("#") else f"#{re.sub(r'[^A-Za-z0-9_]', '', h)}" for h in seo_h]
        seo_h = [h for h in dedupe(seo_h) if len(h) > 1]
        if not seo_h:
            clean_tag = re.sub(r"[^A-Za-z0-9_]", "", label)
            seo_h = [f"#{clean_tag}Music"] if clean_tag else []

        spec = LanguageSpec(
            code=code,
            label=label,
            acestep_lang=acestep_lang,
            script_hint=script_hint,
            seo_keywords=dedupe(seo_kw),
            seo_hashtags=seo_h,
            is_custom=True,
        )

        with self._lock:
            custom = self._read_custom_file()
            remaining = [l for l in custom.languages if l.code != code]
            remaining.append(spec)
            custom.languages = remaining
            self._write_custom_file(custom)
        return spec

    def list_styles(self, mode: Optional[str] = None) -> List[StyleSpec]:
        with self._lock:
            merged: Dict[str, StyleSpec] = {
                s.id: s for s in [*BUILTIN_VOCAL_MIX_STYLES, *EXTRA_DYNAMIC_STYLES]
            }
            custom = self._read_custom_file()
            for st in custom.styles:
                merged[st.id] = st
            items = list(merged.values())
            if mode and mode != "all":
                items = [s for s in items if mode in s.modes]
            return items

    def get_style(self, style_id: Optional[str]) -> Optional[StyleSpec]:
        target = slugify_id(style_id or "")
        if not target:
            return None
        for st in self.list_styles():
            if st.id == target:
                return st
        return None

    def upsert_style(self, payload: Dict[str, Any]) -> StyleSpec:
        sid = slugify_id(payload.get("id") or payload.get("label") or "")
        if not sid:
            raise ValueError("Style id or label is required.")
        label = str(payload.get("label") or sid.replace("_", " ").title()).strip()

        raw_modes = payload.get("modes") or ["create", "remix", "mashup"]
        if isinstance(raw_modes, str):
            raw_modes = [m.strip().lower() for m in raw_modes.split(",") if m.strip()]
        modes: List[WorkflowMode] = [m for m in raw_modes if m in ("create", "remix", "mashup")] or [
            "create",
            "remix",
            "mashup",
        ]

        bpm_min = max(45, min(200, int(payload.get("bpm_min") or 95)))
        bpm_max = max(bpm_min, min(210, int(payload.get("bpm_max") or 145)))
        default_bpm = max(
            bpm_min, min(bpm_max, int(payload.get("default_bpm") or ((bpm_min + bpm_max) // 2)))
        )
        target_lufs = float(payload.get("target_lufs") if payload.get("target_lufs") is not None else -9.5)
        vocal_pocket_db = float(
            payload.get("vocal_pocket_db") if payload.get("vocal_pocket_db") is not None else -3.0
        )

        raw_kw = payload.get("seo_keywords") or []
        if isinstance(raw_kw, str):
            seo_kw = [k.strip() for k in raw_kw.split(",") if k.strip()]
        else:
            seo_kw = [str(k).strip() for k in raw_kw if str(k).strip()]
        if not seo_kw:
            seo_kw = [label.lower(), f"{label.lower()} mix", f"{default_bpm} bpm"]

        raw_h = payload.get("seo_hashtags") or []
        if isinstance(raw_h, str):
            seo_h = [h.strip() for h in re.split(r"[\s,]+", raw_h) if h.strip()]
        else:
            seo_h = [str(h).strip() for h in raw_h if str(h).strip()]
        seo_h = [h if h.startswith("#") else f"#{re.sub(r'[^A-Za-z0-9_]', '', h)}" for h in seo_h]
        seo_h = [h for h in dedupe(seo_h) if len(h) > 1]
        if not seo_h:
            clean_tag = re.sub(r"[^A-Za-z0-9_]", "", label)
            seo_h = [f"#{clean_tag}"] if clean_tag else []

        spec = StyleSpec(
            id=sid,
            label=label,
            modes=modes,
            bpm_min=bpm_min,
            bpm_max=bpm_max,
            default_bpm=default_bpm,
            target_lufs=target_lufs,
            default_video_mode=str(payload.get("default_video_mode") or "bass_quake").strip(),
            vocal_pocket_db=vocal_pocket_db,
            acestep_tags=str(
                payload.get("acestep_tags") or f"{label.lower()}, clean mix, punchy low end, vocal pocket"
            ).strip(),
            seo_keywords=dedupe(seo_kw),
            seo_hashtags=seo_h,
            description=str(payload.get("description") or f"Custom vocal-mix style: {label}").strip(),
            is_custom=True,
        )

        with self._lock:
            custom = self._read_custom_file()
            remaining = [s for s in custom.styles if s.id != sid]
            remaining.append(spec)
            custom.styles = remaining
            self._write_custom_file(custom)
        return spec

    def export_catalog(self) -> Dict[str, Any]:
        langs = self.list_languages()
        styles = self.list_styles()
        return {
            "languages": [l.code for l in langs],
            "languages_catalog": [l.model_dump(mode="json") for l in langs],
            "styles_catalog": [s.model_dump(mode="json") for s in styles],
            "mashup_styles": [s.id for s in styles if "mashup" in s.modes],
            "workflows": [
                {"id": "create", "label": "Create (Original)"},
                {"id": "remix", "label": "Remix (Single Vocal)"},
                {"id": "mashup", "label": "Mashup (Multi-Song Vocals + Lyrics)"},
            ],
        }


_DEFAULT_REGISTRY = MusicRegistryService()


def get_default_registry() -> MusicRegistryService:
    return _DEFAULT_REGISTRY


def set_default_registry_path(path: Path) -> MusicRegistryService:
    global _DEFAULT_REGISTRY
    _DEFAULT_REGISTRY = MusicRegistryService(registry_path=path)
    return _DEFAULT_REGISTRY
