"""Constants used by studio.services.session_gate_service."""

from __future__ import annotations

import re

CALM_STYLE_HINTS = ("lofi", "ambient", "bhakti", "mantra", "sleep", "relax", "sufi", "chill")


SECTION_MARKER_RE = re.compile(r"\[[^\]]+\]")
