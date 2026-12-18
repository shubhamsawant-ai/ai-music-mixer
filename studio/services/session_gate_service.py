from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from studio.models.session import (
    SessionManifest,
    SessionRenderRequest,
)
from studio.services.fx_engine import FxEngineService, get_default_fx_engine
from studio.services.language_style_registry import MusicRegistryService, get_default_registry
from studio.services.multi_track_mashup_service import (
    MultiVocalMashupService,
)
from studio.services.daw_mixer_engine import DawMixerEngine
from studio.services.reference_intake_service import (
    IntakeService,
)
from studio.services.session.editing import SessionEditingMixin
from studio.services.session.fx_rack import SessionFxRackMixin
from studio.services.session.intake import SessionIntakeMixin
from studio.services.session.judging import SessionJudgingMixin
from studio.services.session.rendering import SessionRenderingMixin
from studio.services.session_render_engine import SeamlessFlowEngine
from studio.services.session_store import SessionStore

logger = logging.getLogger("momentumfx.gate")


class StudioGateService(
    SessionIntakeMixin, SessionJudgingMixin, SessionEditingMixin, SessionFxRackMixin, SessionRenderingMixin
):
    """
    Core Studio v2 service implementing the mandatory 5-stage precision loop:
      1. Analyze -> 2. Judge -> 3. AI Update (1-2 bounded tries) -> 4. Human Approval -> 5. Create / Mix.
    Works uniformly for brand-new ideas, YouTube references, local remixes, and multi-song mashups.
    """

    def __init__(
        self,
        *,
        output_dir: Path = Path("output"),
        vocal_root: Path = Path("vocal"),
        cover_dir: Path = Path("cover_image"),
        registry: Optional[MusicRegistryService] = None,
        store: Optional[SessionStore] = None,
        intake_service: Optional[IntakeService] = None,
        mashup_service: Optional[MultiVocalMashupService] = None,
        fx_engine: Optional[FxEngineService] = None,
        flow_engine: Optional[SeamlessFlowEngine] = None,
        base_generator_fn: Optional[Callable[[SessionManifest, SessionRenderRequest], Path]] = None,
        trend_service: Any = None,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        render_fn: Optional[Callable[[SessionManifest, SessionRenderRequest], Dict[str, Any]]] = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.vocal_root = Path(vocal_root)
        self.cover_dir = Path(cover_dir)
        self.registry = registry or get_default_registry()
        self.store = store or SessionStore(output_dir=self.output_dir)
        self.intake_service = intake_service or IntakeService(
            vocal_root=self.vocal_root,
            registry=self.registry,
        )
        self.mashup_service = mashup_service or MultiVocalMashupService(
            vocal_root=self.vocal_root,
            output_dir=self.output_dir,
            cover_dir=self.cover_dir,
            registry=self.registry,
        )
        self.fx_engine = fx_engine or get_default_fx_engine()
        self.daw_engine = DawMixerEngine(fx_engine=self.fx_engine)
        self.flow_engine = flow_engine or SeamlessFlowEngine(
            output_dir=self.output_dir, fx_engine=self.fx_engine
        )
        self.base_generator_fn = base_generator_fn
        self.trend_service = trend_service
        self.llm_fn = llm_fn
        self.render_fn = render_fn
