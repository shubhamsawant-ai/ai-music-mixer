from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple

import numpy as np


class ScriptGenerator(Protocol):
    """Contract for generating structured lyrics/scripts and verifying language alignment."""

    def build_structured_script(
        self,
        *,
        title: str,
        concept: str,
        style: str,
        style_label: str,
        language: str,
        language_label: str,
        bpm: float,
        voice_type: str,
        sections: List[Any],
        llm_fn: Optional[Callable[[str, str], str]] = None,
        extra_verifiers: Optional[Sequence[Tuple[str, Callable[[str, str], str]]]] = None,
    ) -> Tuple[str, str]: ...


class RemixInspector(Protocol):
    """Contract for resolving and inspecting source audio for style remixing."""

    def resolve_source_track(self, path_str: str) -> Path: ...

    def inspect_remix_source(self, path_str: str, style_id: Optional[str] = None) -> Dict[str, Any]: ...


class MashupPlanner(Protocol):
    """Contract for planning and rendering multi-track vocal/lyric mashups."""

    def plan_mashup(
        self,
        req: Any,
        *,
        llm_fn: Optional[Callable[[str, str], str]] = None,
    ) -> Dict[str, Any]: ...

    def render_mashup(
        self,
        req: Any,
        *,
        trend_service: Any = None,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        metadata_defaults_path: Optional[Path] = None,
    ) -> Dict[str, Any]: ...


class ChannelStripProcessor(Protocol):
    """Contract for processing individual DAW channel strips and mixing buses."""

    def mix_session(
        self,
        *,
        layer_buffers: Dict[str, np.ndarray],
        sr: int,
        layers: Sequence[Any],
        buses: Optional[Sequence[Any]] = None,
        master_fx: Optional[Sequence[Any]] = None,
        target_lufs: float = -10.0,
        bpm: float = 124.0,
        sections: Optional[Sequence[Any]] = None,
    ) -> Dict[str, Any]: ...


class ReleasePackager(Protocol):
    """Contract for building SEO packages and embedding media metadata."""

    def package_release(self, **kwargs: Any) -> Dict[str, Any]: ...
