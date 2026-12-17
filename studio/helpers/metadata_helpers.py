"""Helper functions used by studio.cockpit.routes.metadata."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Optional

from studio.models.music_metadata_models import MusicMetadata
from studio.services.music_metadata_service import sanitize_custom_tags


def resolve_cover_file(cover_path: Optional[str], cover_dir: Path, output_dir: Path) -> Optional[Path]:
    if not cover_path:
        return None
    raw = str(cover_path).strip()
    candidates = [
        Path(raw),
        Path(cover_dir) / Path(raw).name,
        Path(output_dir).resolve().parent / raw,
    ]
    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def coerce_metadata_dict(raw: Dict[str, Any]) -> Dict[str, Any]:
    data = dict(raw or {})
    kw = data.get("keywords", [])
    if isinstance(kw, str):
        data["keywords"] = [k.strip() for k in kw.split(",") if k.strip()]
    elif isinstance(kw, list):
        data["keywords"] = [str(k).strip() for k in kw if str(k).strip()]
    else:
        data["keywords"] = []

    hashes = data.get("hashtags", [])
    if isinstance(hashes, str):
        data["hashtags"] = [h.strip() for h in re.split(r"[\s,]+", hashes) if h.strip()]
    elif isinstance(hashes, list):
        data["hashtags"] = [str(h).strip() for h in hashes if str(h).strip()]
    else:
        data["hashtags"] = []

    if data.get("bpm") is not None:
        data["bpm"] = str(data["bpm"]).strip()
    if data.get("date") is not None:
        data["date"] = str(data["date"]).strip()

    data["custom_tags"] = sanitize_custom_tags(data.get("custom_tags"))

    return MusicMetadata(**{k: v for k, v in data.items() if k in MusicMetadata.model_fields}).model_dump(
        mode="json"
    )
