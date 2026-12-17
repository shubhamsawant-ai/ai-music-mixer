"""Verify effect steps and match director requests."""

from __future__ import annotations

import math
import re
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from studio.helpers.fx_helpers import (
    make_verification_signal,
    slugify,
)
from studio.models.services_fx_models import (
    FxVerificationResult,
)
from studio.models.session import ArrangementSection, FxNode


class FxVerificationMixin:
    """Verify effect steps and match director requests."""

    def verify_steps(
        self,
        steps: Sequence[Tuple[str, Dict[str, Any]]],
        *,
        scope: str = "full",
        bpm: float = 124.0,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Tuple[FxVerificationResult, List[Tuple[str, Dict[str, Any]]]]:
        """
        Mandatory pre-attach verification gate:
        1) Validates scope & every plugin parameter against strict schemas.
        2) Runs a real stereo DSP dry-run checking finite values, RMS integrity, DC offset, and peak safety.
        """
        errors: List[str] = []
        warnings: List[str] = []
        normalized_steps: List[Tuple[str, Dict[str, Any]]] = []

        scope_ok, scope_err = self.validate_scope(scope, sections=sections)
        if not scope_ok:
            errors.append(scope_err)

        if not steps:
            errors.append("At least one FX step is required.")

        for idx, (pid, raw_params) in enumerate(steps):
            clean_p, p_errs = self.validate_and_normalize_params(pid, raw_params)
            if p_errs:
                errors.extend(f"Step {idx + 1}: {e}" for e in p_errs)
            else:
                normalized_steps.append((slugify(pid), clean_p))

        if errors:
            return (
                FxVerificationResult(
                    verified=False,
                    errors=errors,
                    warnings=warnings,
                    summary="Verification failed schema validation: " + "; ".join(errors),
                ),
                normalized_steps,
            )

        # Dry-run stereo DSP safety test
        sr = 44100
        dry = make_verification_signal(sr=sr, duration_sec=0.6)
        try:
            test_nodes = [
                FxNode(
                    id=f"verify_{i}",
                    plugin_id=pid,
                    label=pid,
                    params=params,
                    scope="full",
                    enabled=True,
                    verified=False,
                )
                for i, (pid, params) in enumerate(normalized_steps)
            ]
            wet = self.apply_fx_chain(dry, sr, test_nodes, bpm=bpm)
        except Exception as exc:
            return (
                FxVerificationResult(
                    verified=False,
                    errors=[f"DSP dry-run crashed: {exc}"],
                    summary=f"DSP dry-run crashed: {exc}",
                ),
                normalized_steps,
            )

        if not np.all(np.isfinite(wet)):
            errors.append("DSP output contains NaN or Infinite samples.")
        if wet.ndim != 2 or wet.shape[1] != 2 or len(wet) < 100:
            errors.append(f"Unexpected stereo shape returned: {wet.shape}.")

        if errors:
            return (
                FxVerificationResult(
                    verified=False,
                    errors=errors,
                    summary="; ".join(errors),
                ),
                normalized_steps,
            )

        peak = float(np.max(np.abs(wet)))
        rms = float(np.sqrt(np.mean(np.square(wet))))
        dc = float(np.max(np.abs(np.mean(wet, axis=0))))

        peak_db = round(20.0 * math.log10(max(peak, 1e-7)), 2)
        rms_db = round(20.0 * math.log10(max(rms, 1e-7)), 2)

        if peak > 2.0:
            errors.append(
                f"Runaway gain detected ({peak_db} dBFS > +6.0 dBFS limit); reduce drive or EQ boost."
            )
        elif peak > 0.98:
            warnings.append(
                f"Hot dry-run peak ({peak_db} dBFS); master limiter will catch peaks during mixdown."
            )

        if rms < 1e-4:
            errors.append("Signal collapsed to near silence during DSP verification.")

        if dc > 0.08:
            errors.append(f"Excessive DC offset detected ({dc:.4f}).")

        verified = len(errors) == 0
        summary = (
            f"Verified OK (peak {peak_db} dBFS · RMS {rms_db} dBFS · DC {dc:.4f})"
            if verified
            else "Verification rejected: " + "; ".join(errors)
        )
        return (
            FxVerificationResult(
                verified=verified,
                peak_db=peak_db,
                rms_db=rms_db,
                dc_offset=round(dc, 5),
                errors=errors,
                warnings=warnings,
                summary=summary,
            ),
            normalized_steps,
        )

    def build_verified_nodes(
        self,
        *,
        plugin_id: Optional[str] = None,
        recipe_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None,
        scope: str = "full",
        label: Optional[str] = None,
        bpm: float = 124.0,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Tuple[List[FxNode], FxVerificationResult]:
        """Builds & verifies 1 atomic FxNode or expands a verified FxRecipe into FxNodes."""
        if recipe_id:
            rec = self.get_recipe(recipe_id)
            if rec is None:
                res = FxVerificationResult(
                    verified=False,
                    errors=[f"Unknown FX recipe '{recipe_id}'."],
                    summary=f"Unknown FX recipe '{recipe_id}'.",
                )
                return [], res
            steps = [(st.plugin_id, dict(st.params)) for st in rec.steps]
            ver, norm_steps = self.verify_steps(steps, scope=scope, bpm=bpm, sections=sections)
            if not ver.verified:
                return [], ver
            nodes = [
                FxNode(
                    id=f"fx_{uuid.uuid4().hex[:8]}",
                    plugin_id=pid,
                    label=f"{label or rec.label} · {self.get_plugin(pid).label if self.get_plugin(pid) else pid}",
                    params=p,
                    scope=scope.strip().lower() or rec.default_scope,
                    enabled=True,
                    verified=True,
                    verification_notes=ver.summary,
                )
                for pid, p in norm_steps
            ]
            return nodes, ver

        if not plugin_id:
            res = FxVerificationResult(
                verified=False,
                errors=["Provide either 'plugin_id' or 'recipe_id'."],
                summary="Provide either 'plugin_id' or 'recipe_id'.",
            )
            return [], res

        ver, norm_steps = self.verify_steps(
            [(plugin_id, dict(params or {}))],
            scope=scope,
            bpm=bpm,
            sections=sections,
        )
        if not ver.verified:
            return [], ver

        pid, clean_p = norm_steps[0]
        pspec = self.get_plugin(pid)
        node = FxNode(
            id=f"fx_{uuid.uuid4().hex[:8]}",
            plugin_id=pid,
            label=label or (pspec.label if pspec else pid),
            params=clean_p,
            scope=scope.strip().lower() or "full",
            enabled=True,
            verified=True,
            verification_notes=ver.summary,
        )
        return [node], ver

    def match_director_fx_requests(
        self,
        instruction: str,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> List[Dict[str, Any]]:
        """Matches plain-language Director Bar instructions to verified recipes or atomic plugins."""
        low = str(instruction or "").lower()
        if not low.strip():
            return []

        # Detect target scope from instruction (range or named section or full)
        scope = "full"
        m_rng = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec)?\s*(?:to|\-)\s*(\d+(?:\.\d+)?)\s*(?:s|sec)?", low)
        if m_rng:
            a, b = float(m_rng.group(1)), float(m_rng.group(2))
            if b > a + 0.2:
                scope = f"range:{a}-{b}"
        elif sections:
            for s in sections:
                if s.id.replace("_", " ") in low or s.name.lower() in low:
                    scope = f"section:{s.id}"
                    break

        target = "master"
        if any(w in low for w in ("vocal", "voice", "singing", "lyrics")):
            target = "vocal"

        matches: List[Dict[str, Any]] = []
        # Check creative recipes first (more expressive compound intent)
        for rec in self.list_recipes():
            if rec.id.replace("_", " ") in low or any(kw in low for kw in rec.keywords if len(kw) >= 4):
                matches.append(
                    {
                        "kind": "recipe",
                        "recipe_id": rec.id,
                        "scope": scope if scope != "full" else rec.default_scope,
                        "target": target,
                    }
                )
                if len(matches) >= 2:
                    return matches

        # Fall back to matching atomic plugins
        if not matches:
            for plug in self.list_plugins():
                if plug.id.replace("_", " ") in low or any(kw in low for kw in plug.keywords if len(kw) >= 4):
                    matches.append(
                        {
                            "kind": "plugin",
                            "plugin_id": plug.id,
                            "scope": scope,
                            "target": target,
                        }
                    )
                    if len(matches) >= 2:
                        break

        return matches
