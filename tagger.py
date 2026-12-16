from __future__ import annotations

import argparse
from pathlib import Path

from studio.config.settings import DEFAULT_YEAR
from studio.controllers.tag_controller import TagController
from studio.models.requests import TagTrackRequest
from studio.services.tagger_service import tag_audio
from studio.utils.system import configure_logging

__all__ = ["tag_audio"]

if __name__ == "__main__":
    configure_logging()
    p = argparse.ArgumentParser(description="Standalone ID3 metadata & cover art embedder")
    p.add_argument("--file", type=Path, required=True, help="Target .mp3 or .wav file")
    p.add_argument("--cover", type=Path, default=None, help="Cover image path (.jpg or .png)")
    p.add_argument("--title", type=str, default=None)
    p.add_argument("--artist", type=str, default=None)
    p.add_argument("--album", type=str, default=None)
    p.add_argument("--genre", type=str, default=None)
    p.add_argument("--year", type=str, default=DEFAULT_YEAR)
    p.add_argument("--bpm", type=int, default=None)
    p.add_argument("--comment", type=str, default=None)
    args = p.parse_args()

    ok = TagController().execute(TagTrackRequest.from_args(args))
    raise SystemExit(0 if ok else 1)
