"""Helper functions used by studio.orchestrator.style_normalizer."""

from __future__ import annotations

import importlib
from typing import List, Tuple


def extract_attr_keys(attrs: Tuple[str, ...]) -> List[str]:
    found: List[str] = []
    for mod_name in ("studio.config.presets", "studio.config.settings"):
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            continue
        for attr in attrs:
            val = getattr(mod, attr, None)
            if isinstance(val, dict):
                found.extend(str(k).strip() for k in val.keys() if str(k).strip())
            elif isinstance(val, (list, tuple, set)):
                found.extend(str(k).strip() for k in val if str(k).strip())
    return list(dict.fromkeys(found))
