"""Helper functions used by studio.services.track_catalog_service."""

from __future__ import annotations

import re
from pathlib import Path


def apply_versioned_catalog_slug(data, path_hint=None):
    """Returns a shallow copy of a state/track dict with slug='<base>_v<N>' when version > 1."""
    if not isinstance(data, dict):
        return data
    out = dict(data)
    spec = dict(out.get("spec") or {}) if isinstance(out.get("spec"), dict) else None
    raw_slug = (spec.get("slug") if spec else None) or out.get("slug") or ""
    ver = int(
        out.get("current_version")
        or (spec.get("version") if spec else 0)
        or (out.get("artifacts") or {}).get("version")
        or 0
    )
    if ver <= 0 and path_hint is not None:
        p = Path(path_hint)
        parent = p.parent if p.is_file() or p.suffix else p
        m_v = re.match(r"^v(\d+)$", parent.name, flags=re.IGNORECASE)
        if m_v:
            ver = int(m_v.group(1))
            if not raw_slug:
                raw_slug = parent.parent.name
    base = re.sub(r"(?:/v\d+|_v\d+)$", "", str(raw_slug or ""), flags=re.IGNORECASE).strip("_/")
    if ver > 1 and base:
        v_slug = f"{base}_v{ver}"
        if spec is not None:
            spec["slug"] = v_slug
            out["spec"] = spec
        if "slug" in out or spec is None:
            out["slug"] = v_slug
        if not out.get("parent_slug"):
            out["parent_slug"] = base if ver == 2 else f"{base}_v{ver - 1}"
    return out
