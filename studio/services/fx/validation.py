"""Validate effect scopes and parameters."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from studio.constants.fx_constants import (
    SCOPE_RANGE_RE,
    SCOPE_SECTION_RE,
)
from studio.models.session import ArrangementSection


class FxValidationMixin:
    """Validate effect scopes and parameters."""

    def validate_scope(
        self,
        scope: str,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Tuple[bool, str]:
        sc = str(scope or "full").strip().lower()
        if sc == "full":
            return True, ""
        m_sec = SCOPE_SECTION_RE.match(sc)
        if m_sec:
            sec_id = m_sec.group(1)
            if sections is not None:
                valid_ids = {s.id.lower() for s in sections}
                if valid_ids and sec_id not in valid_ids:
                    return False, f"Unknown section '{sec_id}'. Available: {sorted(valid_ids)}"
            return True, ""
        m_rng = SCOPE_RANGE_RE.match(sc)
        if m_rng:
            s_sec = float(m_rng.group(1))
            e_sec = float(m_rng.group(2))
            if e_sec <= s_sec + 0.05:
                return False, f"Invalid range '{scope}': end_sec ({e_sec}) must exceed start_sec ({s_sec})."
            return True, ""
        return False, f"Invalid FX scope '{scope}'. Use 'full', 'section:<id>', or 'range:<start>-<end>'."

    def validate_and_normalize_params(
        self,
        plugin_id: str,
        raw_params: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], List[str]]:
        spec = self.get_plugin(plugin_id)
        if spec is None:
            return {}, [f"Unknown FX plugin '{plugin_id}'."]

        provided = dict(raw_params or {})
        schema_by_name = {p.name: p for p in spec.params}
        errors: List[str] = []
        clean: Dict[str, Any] = {}

        for key in provided:
            if key not in schema_by_name:
                errors.append(f"Unknown parameter '{key}' for plugin '{spec.id}'.")

        for p in spec.params:
            val = provided.get(p.name, p.default)
            if p.param_type == "choice":
                s_val = str(val)
                if p.choices and s_val not in p.choices:
                    errors.append(f"Parameter '{p.name}'='{s_val}' must be one of {p.choices}.")
                else:
                    clean[p.name] = s_val
            elif p.param_type == "bool":
                clean[p.name] = bool(val)
            else:
                try:
                    num = int(val) if p.param_type == "int" else float(val)
                except (TypeError, ValueError):
                    errors.append(f"Parameter '{p.name}' must be numeric (got {val!r}).")
                    continue
                if not math.isfinite(num):
                    errors.append(f"Parameter '{p.name}' must be finite.")
                    continue
                if p.min_val is not None and num < p.min_val:
                    errors.append(f"Parameter '{p.name}' ({num}) is below min ({p.min_val}).")
                elif p.max_val is not None and num > p.max_val:
                    errors.append(f"Parameter '{p.name}' ({num}) exceeds max ({p.max_val}).")
                else:
                    clean[p.name] = num

        return clean, errors
