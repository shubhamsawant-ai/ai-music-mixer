from __future__ import annotations

import re


def clean_slug(raw: str, fallback: str = "mfx_track") -> str:
    """Converts free-form text into a safe lowercase identifier."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")
    return cleaned[:48] or fallback
