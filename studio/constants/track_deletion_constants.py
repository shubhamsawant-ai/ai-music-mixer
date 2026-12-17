"""Constants used by studio.services.track_deletion_service."""

from __future__ import annotations

import re

VERSION_SUFFIX_RE = re.compile(r"(?:[_\-\s]+v\d+)+$", flags=re.IGNORECASE)
