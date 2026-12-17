from __future__ import annotations

import threading
from pathlib import Path
from typing import Dict

from studio.constants.fx_constants import (
    BUILTIN_PLUGINS,
)
from studio.models.services_fx_models import (
    FxPluginSpec,
)
from studio.services.fx.processing import FxProcessingMixin
from studio.services.fx.recipes import FxRecipeMixin
from studio.services.fx.validation import FxValidationMixin
from studio.services.fx.verification import FxVerificationMixin


class FxEngineService(FxRecipeMixin, FxValidationMixin, FxProcessingMixin, FxVerificationMixin):
    """
    Self-describing, pre-attach verified DSP FX engine + composable recipe registry.
    Every FX node or custom recipe is schema-checked AND dry-run DSP verified before
    attaching to a SessionManifest or saving to data/fx_registry.json.
    """

    def __init__(self, registry_path: Path = Path("data/fx_registry.json")) -> None:
        self._lock = threading.RLock()
        self.registry_path = Path(registry_path)
        self._plugins_by_id: Dict[str, FxPluginSpec] = {p.id: p for p in BUILTIN_PLUGINS}


_DEFAULT_FX_ENGINE = FxEngineService()


def get_default_fx_engine() -> FxEngineService:
    return _DEFAULT_FX_ENGINE


def set_default_fx_registry_path(path: Path) -> FxEngineService:
    global _DEFAULT_FX_ENGINE
    _DEFAULT_FX_ENGINE = FxEngineService(registry_path=path)
    return _DEFAULT_FX_ENGINE
