from __future__ import annotations

from studio.models.requests import TagTrackRequest
from studio.services.tagger_service import tag_with_metadata


class TagController:
    """Standalone controller for embedding ID3 metadata and cover art."""

    def execute(self, req: TagTrackRequest) -> bool:
        return tag_with_metadata(req.filepath, req.metadata)
