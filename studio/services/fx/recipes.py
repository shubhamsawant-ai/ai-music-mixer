"""Plugin and recipe catalogue, including saved custom recipes."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from studio.constants.fx_constants import (
    BUILTIN_PLUGINS,
    BUILTIN_RECIPES,
)
from studio.helpers.fx_helpers import (
    slugify,
)
from studio.models.services_fx_models import (
    FxPluginSpec,
    FxRecipeSpec,
    FxRecipeStep,
    FxRegistryFile,
    FxVerificationResult,
)


class FxRecipeMixin:
    """Plugin and recipe catalogue, including saved custom recipes."""

    def _read_custom_recipes(self) -> FxRegistryFile:
        if not self.registry_path.is_file():
            return FxRegistryFile()
        try:
            raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return FxRegistryFile(**raw)
        except Exception:
            pass
        return FxRegistryFile()

    def _write_custom_recipes(self, data: FxRegistryFile) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.registry_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(data.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, self.registry_path)

    def list_plugins(self) -> List[FxPluginSpec]:
        return list(BUILTIN_PLUGINS)

    def get_plugin(self, plugin_id: str) -> Optional[FxPluginSpec]:
        return self._plugins_by_id.get(slugify(plugin_id))

    def list_recipes(self) -> List[FxRecipeSpec]:
        with self._lock:
            merged: Dict[str, FxRecipeSpec] = {r.id: r for r in BUILTIN_RECIPES}
            for r in self._read_custom_recipes().recipes:
                merged[r.id] = r
            return list(merged.values())

    def get_recipe(self, recipe_id: str) -> Optional[FxRecipeSpec]:
        key = slugify(recipe_id)
        for r in self.list_recipes():
            if r.id == key:
                return r
        return None

    def export_catalog(self) -> Dict[str, Any]:
        plugins = self.list_plugins()
        recipes = self.list_recipes()
        return {
            "plugins": [p.model_dump(mode="json") for p in plugins],
            "recipes": [r.model_dump(mode="json") for r in recipes],
            "scope_syntax": [
                "full",
                "section:<section_id> (e.g. section:intro, section:pre_drop, section:breakdown, section:drop_1)",
                "range:<start_sec>-<end_sec> (e.g. range:48.0-56.0)",
            ],
        }

    def upsert_verified_recipe(self, payload: Dict[str, Any]) -> Tuple[FxRecipeSpec, FxVerificationResult]:
        """Verifies a multi-step custom FX recipe via DSP dry-run and persists it to data/fx_registry.json."""
        rid = slugify(payload.get("id") or payload.get("label") or "")
        if not rid:
            raise ValueError("Recipe id or label is required.")
        label = str(payload.get("label") or rid.replace("_", " ").title()).strip()
        raw_steps = payload.get("steps") or []
        if not isinstance(raw_steps, list) or not raw_steps:
            raise ValueError("Recipe requires at least 1 atomic plugin step.")

        parsed_steps: List[Tuple[str, Dict[str, Any]]] = []
        for item in raw_steps:
            if not isinstance(item, dict) or not item.get("plugin_id"):
                raise ValueError("Each recipe step must include 'plugin_id'.")
            parsed_steps.append((str(item["plugin_id"]), dict(item.get("params") or {})))

        default_scope = str(payload.get("default_scope") or "full").strip().lower()
        ver, norm_steps = self.verify_steps(parsed_steps, scope=default_scope)
        if not ver.verified:
            raise ValueError(ver.summary)

        raw_kw = payload.get("keywords") or []
        if isinstance(raw_kw, str):
            kws = [k.strip().lower() for k in raw_kw.split(",") if k.strip()]
        else:
            kws = [str(k).strip().lower() for k in raw_kw if str(k).strip()]
        if not kws:
            kws = [label.lower()]

        recipe = FxRecipeSpec(
            id=rid,
            label=label,
            description=str(payload.get("description") or f"Verified custom FX recipe: {label}").strip(),
            keywords=kws,
            default_scope=default_scope,
            steps=[FxRecipeStep(plugin_id=pid, params=p) for pid, p in norm_steps],
            verified=True,
            verification_notes=ver.summary,
            is_custom=True,
        )

        with self._lock:
            reg = self._read_custom_recipes()
            remaining = [r for r in reg.recipes if r.id != rid]
            remaining.append(recipe)
            reg.recipes = remaining
            self._write_custom_recipes(reg)

        return recipe, ver
