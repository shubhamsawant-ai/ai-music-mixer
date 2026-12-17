"""Helper functions used by studio.services.language_style_registry."""

from __future__ import annotations

import re
from typing import List, Sequence


def slugify_id(raw: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")
    return clean


def dedupe(items: Sequence[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for x in items:
        s = str(x or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out
