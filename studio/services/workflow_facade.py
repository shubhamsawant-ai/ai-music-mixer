from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from studio.models.session import ArrangementSection, SessionCreateRequest
from studio.services.ai_metadata_seo_service import generate_ai_release_package
from studio.services.daw_mixer_engine import DawMixerEngine, process_channel_strip
from studio.services.multi_track_mashup_service import (
    MashupPlanRequest,
    MashupRenderRequest,
    MultiTrackMashupService,
    calculate_mashup_duration_sec,
    compose_ai_mashup_lyrics,
    extract_song_lyric_lines,
)
from studio.services.style_remix_service import StyleRemixService, probe_audio_duration_sec
from studio.services.track_creation_service import (
    TrackCreationService,
    generate_idea_aligned_prompt,
    resolve_language_profile,
    verify_lyrics_with_models,
)

__all__ = [
    "TrackCreationService",
    "StyleRemixService",
    "MultiTrackMashupService",
    "DawMixerEngine",
    "MashupPlanRequest",
    "MashupRenderRequest",
    "calculate_mashup_duration_sec",
    "compose_ai_mashup_lyrics",
    "extract_song_lyric_lines",
    "probe_audio_duration_sec",
    "generate_idea_aligned_prompt",
    "resolve_language_profile",
    "verify_lyrics_with_models",
    "process_channel_strip",
    "generate_ai_release_package",
]
