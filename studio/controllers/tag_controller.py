from __future__ import annotations

from studio.models.requests import TagTrackRequest
from studio.services.audio_tagging_service import embed_track_metadata


class TagController:
    """Standalone controller for embedding ID3 metadata and cover art."""

    def execute(self, req: TagTrackRequest) -> bool:
        return embed_track_metadata(req.filepath, req.metadata)
