"""Constants used by studio.utils.track_versions."""

from __future__ import annotations

import re

VERSION_SUFFIX_RE = re.compile(r"(?:/v\d+|_v\d+)$", flags=re.IGNORECASE)


VERSION_DIR_RE = re.compile(r"^(?:.+_)?v(\d+)$", flags=re.IGNORECASE)
