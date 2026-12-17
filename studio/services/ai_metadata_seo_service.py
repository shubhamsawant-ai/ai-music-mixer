from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from studio.services.music_metadata_service import (
    build_youtube_optimized_metadata,
    embed_metadata_into_file,
    load_metadata_defaults,
    review_music_metadata,
    save_metadata_to_disk,
)
from studio.services.youtube_seo_kit_service import generate_youtube_seo_kit, save_seo_kit_to_disk


def generate_ai_release_package(
    *,
    spec_dict: Dict[str, Any],
    workflow_mode: str,
    output_dir: Path,
    base_slug: str,
    version_dir: Path,
    version: int = 1,
    master_wav: Optional[Path] = None,
    mp3_path: Optional[Path] = None,
    video_path: Optional[Path] = None,
    cover_path: Optional[str] = None,
    search_query: Optional[str] = None,
    trend_service: Any = None,
    llm_fn: Optional[Callable[[str, str], str]] = None,
    metadata_defaults_path: Optional[Path] = None,
    audio_judge_score: Optional[float] = None,
    embed_into_files: bool = True,
) -> Dict[str, Any]:
    out_dir = Path(output_dir)
    ver_dir = Path(version_dir)
    ver_dir.mkdir(parents=True, exist_ok=True)
    has_video = bool(video_path and Path(video_path).is_file())
    has_cover = bool(cover_path or spec_dict.get("cover_path") or spec_dict.get("thumbnail_path"))

    seo_kit = generate_youtube_seo_kit(
        spec_dict,
        trend_service=trend_service,
        llm_fn=llm_fn,
        search_query=search_query or spec_dict.get("search_query") or spec_dict.get("title"),
        category=workflow_mode,
        version=version,
        has_video_mp4=has_video,
        has_thumbnail_or_cover=has_cover,
        audio_judge_score=audio_judge_score,
    )
    save_seo_kit_to_disk(out_dir, base_slug, ver_dir, seo_kit)

    defaults = load_metadata_defaults(metadata_defaults_path)
    meta = build_youtube_optimized_metadata(spec_dict, seo_kit=seo_kit, version=version, defaults=defaults)
    meta.setdefault("custom_tags", {})
    meta["custom_tags"]["workflow_mode"] = workflow_mode

    embed_results: List[Dict[str, Any]] = []
    if embed_into_files:
        for candidate in (mp3_path, master_wav, video_path):
            if candidate and Path(candidate).is_file():
                embed_results.append(embed_metadata_into_file(Path(candidate), meta))

    review = review_music_metadata(
        meta,
        spec=spec_dict,
        seo_kit=seo_kit,
        defaults=defaults,
        has_cover_or_thumb=has_cover,
        has_audio_file=bool(
            (master_wav and Path(master_wav).is_file()) or (mp3_path and Path(mp3_path).is_file())
        ),
        has_video_mp4=has_video,
        llm_fn=llm_fn,
    )
    meta_record = {
        "version": version,
        "base_slug": base_slug,
        "metadata": meta,
        "review": review,
        "embed_results": embed_results,
        "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    save_metadata_to_disk(out_dir, base_slug, ver_dir, meta_record)
    return {"seo_report": seo_kit, "metadata_record": meta_record}
