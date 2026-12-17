from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from studio.models.track import TrackMetadata

logger = logging.getLogger("studio.services.tagger")


def embed_audio_tags(
    filepath: Path,
    cover_path: Optional[Path] = None,
    title: Optional[str] = None,
    artist: Optional[str] = None,
    album: Optional[str] = None,
    genre: Optional[str] = None,
    year: Optional[str] = None,
    bpm: Optional[int] = None,
    comment: Optional[str] = None,
) -> bool:
    """Embeds ID3 metadata (TIT2, TPE1, TALB, etc.) and cover artwork (APIC) via mutagen."""
    filepath = Path(filepath)
    if not filepath.exists():
        logger.warning("Tagging skipped: audio file not found -> '%s'", filepath)
        return False

    try:
        from mutagen.id3 import APIC, COMM, ID3, TALB, TBPM, TCON, TDRC, TIT2, TPE1, error
        from mutagen.mp3 import MP3
        from mutagen.wave import WAVE
    except ImportError:
        logger.warning("Mutagen is not installed. Run `pip install mutagen` inside .venv.")
        return False

    suffix = filepath.suffix.lower()
    if suffix == ".mp3":
        try:
            audio = MP3(filepath, ID3=ID3)
            try:
                audio.add_tags() if audio.tags is None else audio.tags.clear()
            except error:
                pass
        except Exception as exc:
            logger.error("Failed to load MP3 for tagging: %s", exc)
            return False
    elif suffix == ".wav":
        try:
            audio = WAVE(filepath)
            try:
                audio.add_tags() if audio.tags is None else audio.tags.clear()
            except error:
                pass
        except Exception as exc:
            logger.error("Failed to load WAV for tagging: %s", exc)
            return False
    else:
        logger.warning("Unsupported metadata format: %s", suffix)
        return False

    if title:
        audio.tags.add(TIT2(encoding=3, text=title))
    if artist:
        audio.tags.add(TPE1(encoding=3, text=artist))
    if album:
        audio.tags.add(TALB(encoding=3, text=album))
    if year:
        audio.tags.add(TDRC(encoding=3, text=str(year)))
    if genre:
        audio.tags.add(TCON(encoding=3, text=genre))
    if bpm:
        audio.tags.add(TBPM(encoding=3, text=str(bpm)))
    if comment:
        audio.tags.add(COMM(encoding=3, lang="eng", desc="Comment", text=comment))

    if cover_path:
        cover_path = Path(cover_path)
        if cover_path.exists() and cover_path.stat().st_size > 0:
            try:
                mime_type = "image/png" if cover_path.suffix.lower() == ".png" else "image/jpeg"
                image_data = cover_path.read_bytes()
                audio.tags.delall("APIC")
                audio.tags.add(
                    APIC(
                        encoding=3,
                        mime=mime_type,
                        type=3,
                        desc="Cover",
                        data=image_data,
                    )
                )
                logger.info("Embedded cover art -> '%s' (%s)", cover_path.name, mime_type)
            except Exception as exc:
                logger.error("Error embedding cover art: %s", exc)
        else:
            logger.warning("Cover image missing or empty -> '%s'", cover_path)

    try:
        audio.save()
        logger.info(
            "Applied metadata to '%s' | Title='%s' | Artist='%s' | Album='%s'",
            filepath.name,
            title or "-",
            artist or "-",
            album or "-",
        )
        return True
    except Exception as exc:
        logger.error("Failed to write metadata: %s", exc)
        return False


def embed_track_metadata(filepath: Path, metadata: TrackMetadata) -> bool:
    return embed_audio_tags(
        filepath=filepath,
        cover_path=metadata.cover_path,
        title=metadata.title,
        artist=metadata.artist,
        album=metadata.album,
        genre=metadata.genre,
        year=metadata.year,
        bpm=metadata.bpm,
        comment=metadata.comment,
    )
