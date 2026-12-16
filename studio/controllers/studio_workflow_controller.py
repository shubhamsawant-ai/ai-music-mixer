from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional

from studio.configs.studio_config import StudioWorkspaceConfig
from studio.services.ai_metadata_seo_service import generate_ai_release_package
from studio.services.daw_mixer_engine import DawMixerEngine
from studio.services.multi_track_mashup_service import MultiTrackMashupService
from studio.services.style_remix_service import StyleRemixService
from studio.services.track_creation_service import TrackCreationService


class StudioWorkflowController:
    """Coordinates creation, remix, mashup, DAW mixing, and release packaging."""

    def __init__(self, config: Optional[StudioWorkspaceConfig] = None) -> None:
        self.config = config or StudioWorkspaceConfig()
        self.creation = TrackCreationService()
        self.remix = StyleRemixService(vocal_root=self.config.vocal_root)
        self.mashup = MultiTrackMashupService(
            vocal_root=self.config.vocal_root,
            output_dir=self.config.output_dir,
            cover_dir=self.config.cover_dir,
        )
        self.mixer = DawMixerEngine()

    def build_release_package(
        self,
        *,
        spec_dict: Dict[str, Any],
        workflow_mode: str,
        base_slug: str,
        version_dir: Path,
        version: int = 1,
        master_wav: Optional[Path] = None,
        mp3_path: Optional[Path] = None,
        llm_fn: Optional[Callable[[str, str], str]] = None,
    ) -> Dict[str, Any]:
        return generate_ai_release_package(
            spec_dict=spec_dict,
            workflow_mode=workflow_mode,
            output_dir=self.config.output_dir,
            base_slug=base_slug,
            version_dir=version_dir,
            version=version,
            master_wav=master_wav,
            mp3_path=mp3_path,
            llm_fn=llm_fn,
        )
