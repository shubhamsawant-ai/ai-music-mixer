from __future__ import annotations

from studio.services.multi_track_mashup_service import (  # noqa: F401
    AUDIO_EXTS,
    MashupPlanRequest,
    MashupRenderRequest,
    MultiTrackMashupService,
    MultiVocalMashupService,
    VocalSourceSlot,
    calculate_mashup_duration_sec,
    compose_ai_mashup_lyrics,
    compute_pitch_shift_semitones,
    extract_song_lyric_lines,
)
