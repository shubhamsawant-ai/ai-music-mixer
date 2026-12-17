"""Helper functions used by studio.services.trend_research_service."""

from __future__ import annotations

import json
import re
from typing import Dict


def extract_json_block(raw: str) -> Dict:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    return json.loads(text)
