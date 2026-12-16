from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field

from studio.orchestrator.version_utils import strip_version_suffix
from studio.services.music_registry import get_default_registry

LLMCallable = Callable[[str, str], str]

_STANDARD_TAG_ALIASES = {
    "title", "inam",
    "artist", "iart", "author",
    "album", "iprd",
    "album_artist", "tpe2",
    "genre", "ignr", "tcon",
    "date", "year", "tyer", "tdrc", "icrd",
    "tbpm", "bpm", "tmpo",
    "tkey", "initial_key", "initialkey", "key",
    "composer", "tcom",
    "publisher", "tpub",
    "copyright", "tcop", "icop",
    "comment", "description", "icmt", "synopsis",
    "keywords", "tags", "grouping", "tit1",
    "lyrics", "lyrics-eng", "uslt",
    "encoder", "encoded_by", "tsse", "major_brand", "minor_version", "compatible_brands",
}


class MetadataDefaults(BaseModel):
    artist: str = ""
    album_template: str = "{title} (v{version})"
    album_artist: str = ""
    composer: str = ""
    publisher: str = ""
    copyright_template: str = "© {year} {artist}"
    default_hashtag: str = ""
    custom_tags: Dict[str, str] = Field(default_factory=dict)


class MusicMetadata(BaseModel):
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    genre: str = ""
    date: str = ""
    bpm: str = ""
    initial_key: str = ""
    composer: str = ""
    publisher: str = ""
    copyright: str = ""
    comment: str = ""
    keywords: List[str] = Field(default_factory=list)
    hashtags: List[str] = Field(default_factory=list)
    lyrics: str = ""
    youtube_url: str = ""
    embed_cover: bool = True
    custom_tags: Dict[str, str] = Field(default_factory=dict)


class MetadataCheckItem(BaseModel):
    field: str
    status: Literal["pass", "warn", "fail"]
    message: str


class MetadataReviewReport(BaseModel):
    score: int = Field(0, ge=0, le=100)
    grade: Literal["A+", "A", "B", "C", "D"] = "D"
    verdict: Literal["ready", "needs_polish", "missing_critical"] = "needs_polish"
    identity_score: int = Field(0, ge=0, le=25)
    youtube_alignment_score: int = Field(0, ge=0, le=25)
    dj_streaming_score: int = Field(0, ge=0, le=20)
    packaging_score: int = Field(0, ge=0, le=15)
    formatting_score: int = Field(0, ge=0, le=15)
    checks: List[MetadataCheckItem] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)
    suggested_patch: Dict[str, Any] = Field(default_factory=dict)
    llm_notes: str = ""
    source: Literal["llm+rules", "rules"] = "rules"
    reviewed_at: str = ""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _grade(score: int) -> Literal["A+", "A", "B", "C", "D"]:
    if score >= 90:
        return "A+"
    if score >= 80:
        return "A"
    if score >= 70:
        return "B"
    if score >= 60:
        return "C"
    return "D"


def _dedupe_str(items: Sequence[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for raw in items:
        s = re.sub(r"\s+", " ", str(raw or "").strip())
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def sanitize_custom_tags(raw: Any) -> Dict[str, str]:
    """Accepts dict or [{key, value}] and returns clean key->value map safe for FFmpeg."""
    out: Dict[str, str] = {}
    pairs: List[tuple[str, str]] = []
    if isinstance(raw, dict):
        pairs = [(str(k), str(v)) for k, v in raw.items()]
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("key") is not None:
                pairs.append((str(item.get("key", "")), str(item.get("value", ""))))
    for k, v in pairs:
        clean_k = re.sub(r"[^A-Za-z0-9_\- ]", "", k).strip()
        clean_v = str(v or "").strip()
        if clean_k and clean_v:
            out[clean_k] = clean_v
    return out


def load_metadata_defaults(defaults_path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Resolves dynamic studio metadata defaults in priority order:
      1. Saved defaults JSON (defaults_path)
      2. Environment variables (STUDIO_DEFAULT_ARTIST, STUDIO_DEFAULT_PUBLISHER, etc.)
      3. Initial fallback when unconfigured
    """
    artist_env = os.getenv("STUDIO_DEFAULT_ARTIST", "MFX").strip()
    base: Dict[str, Any] = {
        "artist": artist_env,
        "album_template": os.getenv("STUDIO_DEFAULT_ALBUM_TEMPLATE", "{title} (v{version}) — {artist}"),
        "album_artist": os.getenv("STUDIO_DEFAULT_ALBUM_ARTIST", artist_env),
        "composer": os.getenv("STUDIO_DEFAULT_COMPOSER", f"{artist_env} Studio" if artist_env else ""),
        "publisher": os.getenv("STUDIO_DEFAULT_PUBLISHER", artist_env),
        "copyright_template": os.getenv("STUDIO_DEFAULT_COPYRIGHT_TEMPLATE", "© {year} {artist}"),
        "default_hashtag": os.getenv(
            "STUDIO_DEFAULT_HASHTAG",
            f"#{re.sub(r'[^A-Za-z0-9_]', '', artist_env)}" if artist_env else "",
        ),
        "custom_tags": {},
    }

    if defaults_path is not None and Path(defaults_path).is_file():
        try:
            saved = json.loads(Path(defaults_path).read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for k in (
                    "artist",
                    "album_template",
                    "album_artist",
                    "composer",
                    "publisher",
                    "copyright_template",
                    "default_hashtag",
                ):
                    if k in saved and saved[k] is not None:
                        base[k] = str(saved[k]).strip()
                if "custom_tags" in saved:
                    base["custom_tags"] = sanitize_custom_tags(saved["custom_tags"])
        except (OSError, json.JSONDecodeError):
            pass

    return MetadataDefaults(**base).model_dump(mode="json")


def save_metadata_defaults(defaults: Dict[str, Any], defaults_path: Path) -> Dict[str, Any]:
    current = load_metadata_defaults(defaults_path)
    merged = dict(current)
    for k in (
        "artist",
        "album_template",
        "album_artist",
        "composer",
        "publisher",
        "copyright_template",
        "default_hashtag",
    ):
        if k in defaults and defaults[k] is not None:
            merged[k] = str(defaults[k]).strip()
    if "custom_tags" in defaults:
        merged["custom_tags"] = sanitize_custom_tags(defaults["custom_tags"])

    validated = MetadataDefaults(**merged).model_dump(mode="json")
    p = Path(defaults_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(validated, indent=2, ensure_ascii=False), encoding="utf-8")
    return validated


def _render_template(tpl: str, values: Dict[str, str]) -> str:
    text = str(tpl or "")
    for k, v in values.items():
        text = text.replace(f"{{{k}}}", v)
    return re.sub(r"\s{2,}", " ", text).strip(" —-")


def _normalize_tags_dict(raw_tags: Dict[str, Any]) -> tuple[Dict[str, str], Dict[str, str]]:
    """Splits FFprobe tags into normalized standard tags and dynamic custom_tags."""
    lower = {str(k).strip().lower(): str(v).strip() for k, v in (raw_tags or {}).items() if v is not None}

    def pick(*keys: str) -> str:
        for k in keys:
            if lower.get(k):
                return lower[k]
        return ""

    standard = {
        "title": pick("title", "inam"),
        "artist": pick("artist", "iart", "author"),
        "album": pick("album", "iprd"),
        "album_artist": pick("album_artist", "tpe2"),
        "genre": pick("genre", "ignr", "tcon"),
        "date": pick("date", "year", "tyer", "tdrc", "icrd"),
        "bpm": pick("tbpm", "bpm", "tmpo"),
        "initial_key": pick("tkey", "initial_key", "initialkey", "key"),
        "composer": pick("composer", "tcom"),
        "publisher": pick("publisher", "tpub"),
        "copyright": pick("copyright", "tcop", "icop"),
        "comment": pick("comment", "description", "icmt", "synopsis"),
        "keywords": pick("keywords", "tags", "grouping", "tit1"),
        "lyrics": pick("lyrics", "lyrics-eng", "uslt"),
    }

    custom: Dict[str, str] = {}
    for orig_k, orig_v in (raw_tags or {}).items():
        lk = str(orig_k).strip().lower()
        sv = str(orig_v or "").strip()
        if lk and sv and lk not in _STANDARD_TAG_ALIASES:
            custom[str(orig_k).strip()] = sv

    return standard, custom


def probe_media_metadata(file_path: Path) -> Dict[str, Any]:
    """Reads technical audio/video stats, standard tags, and dynamic custom_tags via ffprobe."""
    p = Path(file_path)
    if not p.is_file():
        return {"exists": False, "path": str(p), "tags": {}, "custom_tags": {}, "technical": {}}

    info: Dict[str, Any] = {
        "exists": True,
        "path": str(p),
        "filename": p.name,
        "ext": p.suffix.lower().lstrip("."),
        "size_bytes": p.stat().st_size,
        "has_embedded_cover": False,
        "technical": {},
        "raw_tags": {},
        "tags": {},
        "custom_tags": {},
    }

    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "quiet",
                    "-print_format",
                    "json",
                    "-show_format",
                    "-show_streams",
                    str(p),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                fmt = data.get("format") or {}
                streams = data.get("streams") or []
                audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
                has_pic = any(
                    (s.get("disposition") or {}).get("attached_pic") == 1
                    or (s.get("codec_type") == "video" and s.get("codec_name") in {"mjpeg", "png", "webp"})
                    for s in streams
                )
                merged_tags: Dict[str, Any] = {}
                if isinstance(fmt.get("tags"), dict):
                    merged_tags.update(fmt["tags"])
                if audio_stream and isinstance(audio_stream.get("tags"), dict):
                    merged_tags.update(audio_stream["tags"])

                std_tags, custom_tags = _normalize_tags_dict(merged_tags)
                info["has_embedded_cover"] = bool(has_pic)
                info["raw_tags"] = merged_tags
                info["tags"] = std_tags
                info["custom_tags"] = custom_tags
                info["technical"] = {
                    "format": fmt.get("format_name") or info["ext"],
                    "duration_sec": round(float(fmt.get("duration") or 0.0), 2),
                    "bit_rate_kbps": round(int(fmt.get("bit_rate") or 0) / 1000.0, 1)
                    if fmt.get("bit_rate")
                    else None,
                    "codec": (audio_stream or {}).get("codec_name") or "",
                    "sample_rate_hz": int(audio_stream["sample_rate"])
                    if audio_stream and audio_stream.get("sample_rate")
                    else None,
                    "channels": (audio_stream or {}).get("channels"),
                }
                return info
        except Exception:
            pass

    if p.suffix.lower() == ".wav":
        try:
            with wave.open(str(p), "rb") as wf:
                sr = wf.getframerate()
                frames = wf.getnframes()
                info["technical"] = {
                    "format": "wav",
                    "duration_sec": round(frames / float(sr), 2) if sr else 0.0,
                    "sample_rate_hz": sr,
                    "channels": wf.getnchannels(),
                    "codec": f"pcm_s{wf.getsampwidth() * 8}le",
                }
        except Exception:
            pass

    return info


def build_youtube_optimized_metadata(
    spec: Dict[str, Any],
    seo_kit: Optional[Dict[str, Any]] = None,
    existing_meta: Optional[Dict[str, Any]] = None,
    version: int = 1,
    defaults: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Builds a dynamic YouTube-aligned MusicMetadata dictionary from TrackSpec + SEO Kit + dynamic defaults."""
    base = dict(existing_meta or {})
    seo = dict(seo_kit or {})
    d = dict(defaults or load_metadata_defaults())
    year = str(datetime.now(timezone.utc).year)

    raw_title = str(spec.get("title") or spec.get("slug") or "Untitled Track").replace("_", " ").strip()
    yt_title = str(seo.get("title") or "").strip()
    title = yt_title or raw_title

    _reg = get_default_registry()
    _st_spec = _reg.get_style(spec.get("style"))
    _lg_spec = _reg.get_language(spec.get("lang"))
    style_raw = str(spec.get("style") or "Electronic").replace("_", " ").strip()
    genre = _st_spec.label if _st_spec else (style_raw.title() if style_raw else "Electronic")
    bpm = str(spec.get("bpm") or base.get("bpm") or "").strip()
    key = str(spec.get("key") or base.get("initial_key") or "").strip()
    lang = str(spec.get("lang") or "").strip()

    artist = str(base.get("artist") or d.get("artist") or "").strip()
    tpl_vars = {
        "title": raw_title,
        "version": str(version),
        "artist": artist,
        "year": year,
        "genre": genre,
        "bpm": bpm,
    }

    album = str(base.get("album") or _render_template(d.get("album_template", ""), tpl_vars) or raw_title).strip()
    album_artist = str(base.get("album_artist") or d.get("album_artist") or artist).strip()
    composer = str(base.get("composer") or d.get("composer") or artist).strip()
    publisher = str(base.get("publisher") or d.get("publisher") or artist).strip()
    copyright_str = str(
        base.get("copyright") or _render_template(d.get("copyright_template", "© {year} {artist}"), tpl_vars)
    ).strip()

    default_tag_word = artist.lower() if artist else ""
    tags = _dedupe_str(
        list(seo.get("tags") or [])
        + list(seo.get("keywords_used") or [])
        + [x for x in (genre.lower(), f"{bpm} bpm" if bpm else "", default_tag_word) if x]
    )[:20]

    hashtags = _dedupe_str(list(seo.get("hashtags") or []))[:5]
    if not hashtags:
        style_tag = re.sub(r"[^A-Za-z0-9_]", "", genre)
        def_hash = str(d.get("default_hashtag") or "").strip()
        if def_hash and not def_hash.startswith("#"):
            def_hash = f"#{def_hash}"
        hashtags = _dedupe_str(
            [h for h in (def_hash, f"#{style_tag}" if style_tag else "", f"#{bpm}BPM" if bpm else "") if h]
        )[:5]

    desc = str(seo.get("description") or "").strip()
    if desc:
        comment_lines = [ln.strip() for ln in desc.splitlines() if ln.strip()]
        comment = "\n".join(comment_lines[:4])[:600]
    else:
        kw_str = ", ".join(tags[:6])
        by_clause = f" by {artist}" if artist else ""
        comment = (
            f"{title} — {bpm} BPM {genre} ({key}) produced{by_clause} (v{version}). "
            f"Keywords: {kw_str}. {' '.join(hashtags)}"
        ).strip()

    merged_custom = dict(sanitize_custom_tags(d.get("custom_tags")))
    if lang and "language" not in merged_custom:
        merged_custom["language"] = _lg_spec.label if _lg_spec else lang
    if spec.get("mashup_sources") and "mashup_sources" not in merged_custom:
        merged_custom["mashup_sources"] = " x ".join(str(x) for x in spec.get("mashup_sources") or [])
    merged_custom.update(sanitize_custom_tags(base.get("custom_tags")))

    meta = MusicMetadata(
        title=title,
        artist=artist,
        album=album,
        album_artist=album_artist,
        genre=genre,
        date=str(base.get("date") or year),
        bpm=bpm,
        initial_key=key,
        composer=composer,
        publisher=publisher,
        copyright=copyright_str,
        comment=comment,
        keywords=tags,
        hashtags=hashtags,
        lyrics=str(spec.get("lyrics_text") or base.get("lyrics") or "").strip(),
        youtube_url=str(base.get("youtube_url") or ""),
        embed_cover=bool(base.get("embed_cover", True)),
        custom_tags=merged_custom,
    )
    return meta.model_dump(mode="json")


def _parse_llm_json(raw: str) -> Optional[Dict[str, Any]]:
    text = re.sub(r"<think>[\s\S]*?</think>", "", str(raw or ""), flags=re.IGNORECASE).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def review_music_metadata(
    metadata: Dict[str, Any] | MusicMetadata,
    *,
    spec: Optional[Dict[str, Any]] = None,
    seo_kit: Optional[Dict[str, Any]] = None,
    defaults: Optional[Dict[str, Any]] = None,
    has_cover_or_thumb: bool = False,
    has_audio_file: bool = True,
    has_video_mp4: bool = False,
    llm_fn: Optional[LLMCallable] = None,
) -> Dict[str, Any]:
    """
    Verifies manual/YouTube music metadata (including dynamic custom_tags) against
    YouTube SEO + music distribution standards.
    """
    meta = metadata.model_dump() if isinstance(metadata, MusicMetadata) else dict(metadata or {})
    spec_d = dict(spec or {})
    seo_d = dict(seo_kit or {})
    opt = build_youtube_optimized_metadata(spec_d, seo_kit=seo_d, existing_meta=meta, defaults=defaults)

    title = str(meta.get("title") or "").strip()
    artist = str(meta.get("artist") or "").strip()
    album = str(meta.get("album") or "").strip()
    genre = str(meta.get("genre") or "").strip()
    date_val = str(meta.get("date") or "").strip()
    bpm = str(meta.get("bpm") or "").strip()
    key = str(meta.get("initial_key") or "").strip()
    publisher = str(meta.get("publisher") or "").strip()
    copyright_val = str(meta.get("copyright") or "").strip()
    comment = str(meta.get("comment") or "").strip()
    custom_tags = sanitize_custom_tags(meta.get("custom_tags"))

    raw_kw = meta.get("keywords") or []
    if isinstance(raw_kw, str):
        keywords = _dedupe_str([k.strip() for k in raw_kw.split(",") if k.strip()])
    else:
        keywords = _dedupe_str([str(k) for k in raw_kw])

    raw_hash = meta.get("hashtags") or []
    if isinstance(raw_hash, str):
        hashtags = _dedupe_str([h.strip() for h in re.split(r"[\s,]+", raw_hash) if h.strip()])
    else:
        hashtags = _dedupe_str([str(h) for h in raw_hash])

    checks: List[MetadataCheckItem] = []
    issues: List[str] = []
    recs: List[str] = []
    patch: Dict[str, Any] = {}

    # --- 1. Core Identity (0-25) ---
    identity_score = 0
    if title and len(title) >= 4:
        identity_score += 9
        checks.append(MetadataCheckItem(field="title", status="pass", message=f"Title present ({len(title)} chars)."))
    else:
        checks.append(MetadataCheckItem(field="title", status="fail", message="Track title is missing or too short."))
        issues.append("Track title is missing or too short.")
        recs.append("Set a clean, YouTube-friendly Track Title.")
        patch["title"] = opt["title"]

    if artist:
        identity_score += 7
        checks.append(MetadataCheckItem(field="artist", status="pass", message=f"Artist set to '{artist}'."))
    else:
        checks.append(MetadataCheckItem(field="artist", status="fail", message="Artist tag is empty."))
        issues.append("Artist tag is empty.")
        recs.append("Set Artist to your active channel or artist name.")
        patch["artist"] = opt["artist"]

    if album:
        identity_score += 5
        checks.append(MetadataCheckItem(field="album", status="pass", message=f"Album set to '{album}'."))
    else:
        checks.append(MetadataCheckItem(field="album", status="warn", message="Album tag is blank."))
        issues.append("Album tag is blank.")
        patch["album"] = opt["album"]

    if re.match(r"^(19|20)\d{2}", date_val):
        identity_score += 4
        checks.append(MetadataCheckItem(field="date", status="pass", message=f"Release year valid ({date_val})."))
    else:
        checks.append(MetadataCheckItem(field="date", status="warn", message="Release year should be YYYY (e.g. 2026)."))
        issues.append("Release year is missing or invalid.")
        patch["date"] = opt["date"]

    # --- 2. YouTube Keyword & SEO Alignment (0-25) ---
    yt_score = 0
    seo_kw_pool = _dedupe_str(
        list(seo_d.get("keywords_used") or [])
        + list(seo_d.get("tags") or [])[:6]
        + ([str(spec_d.get("style") or "").replace("_", " ").strip()] if spec_d.get("style") else [])
        + ([f"{spec_d.get('bpm')} bpm"] if spec_d.get("bpm") else [])
    )
    custom_blob = " ".join(f"{k} {v}" for k, v in custom_tags.items())
    meta_blob = f"{title} {genre} {comment} {' '.join(keywords)} {custom_blob}".lower()

    if seo_kw_pool:
        matched = [k for k in seo_kw_pool if k.lower() in meta_blob]
        if len(matched) >= 3:
            yt_score += 10
            checks.append(
                MetadataCheckItem(
                    field="keywords",
                    status="pass",
                    message=f"Aligned with {len(matched)} YouTube SEO keywords.",
                )
            )
        elif len(matched) >= 1:
            yt_score += 5
            checks.append(
                MetadataCheckItem(
                    field="keywords",
                    status="warn",
                    message=f"Only {len(matched)} YouTube keyword(s) reflected in file metadata.",
                )
            )
            issues.append("File metadata only partially overlaps with YouTube SEO keywords.")
            recs.append("Sync keywords & comment from the YouTube SEO Kit for stronger cross-platform discovery.")
            patch["keywords"] = opt["keywords"]
        else:
            checks.append(
                MetadataCheckItem(
                    field="keywords",
                    status="fail",
                    message="No YouTube SEO / genre keywords found in embedded metadata.",
                )
            )
            issues.append("Metadata lacks YouTube SEO keywords.")
            patch["keywords"] = opt["keywords"]
    else:
        yt_score += 6 if keywords else 2

    if len(keywords) >= 8 and len(", ".join(keywords)) <= 500:
        yt_score += 7
    elif len(keywords) > 0:
        yt_score += 3
        issues.append(
            f"Metadata keywords list has {len(keywords)} items ({len(', '.join(keywords))} chars; target 8–20 items <= 500 chars)."
        )
        patch["keywords"] = opt["keywords"]
    else:
        issues.append("No embedded search keywords/tags set.")
        patch["keywords"] = opt["keywords"]

    if len(comment) >= 60:
        yt_score += 8
        checks.append(MetadataCheckItem(field="comment", status="pass", message="Description/Comment hook is rich."))
    else:
        yt_score += 2 if comment else 0
        checks.append(
            MetadataCheckItem(
                field="comment",
                status="warn",
                message="Comment/Description tag is short (<60 chars); add YouTube hook & credits.",
            )
        )
        issues.append("Embedded Comment/Description tag is too short.")
        recs.append("Copy the above-the-fold YouTube description hook + hashtags into Comment/Description.")
        patch["comment"] = opt["comment"]

    # --- 3. DJ & Streaming Technical Tags (0-20) ---
    dj_score = 0
    if genre and "_" not in genre:
        dj_score += 6
        checks.append(MetadataCheckItem(field="genre", status="pass", message=f"Genre clean: '{genre}'."))
    else:
        dj_score += 2 if genre else 0
        checks.append(
            MetadataCheckItem(
                field="genre",
                status="warn",
                message="Genre is missing or uses raw preset underscores (e.g. 'desi_dj_club').",
            )
        )
        issues.append("Genre tag should be human-readable Title Case without underscores.")
        patch["genre"] = opt["genre"]

    if re.match(r"^\d{2,3}(\.\d+)?$", bpm):
        dj_score += 5
        checks.append(MetadataCheckItem(field="bpm", status="pass", message=f"BPM tagged ({bpm})."))
    else:
        checks.append(MetadataCheckItem(field="bpm", status="warn", message="Numeric BPM tag (TBPM) is missing."))
        issues.append("BPM tag is missing.")
        if opt["bpm"]:
            patch["bpm"] = opt["bpm"]

    if key:
        dj_score += 4
        checks.append(MetadataCheckItem(field="initial_key", status="pass", message=f"Musical key tagged ({key})."))
    else:
        checks.append(MetadataCheckItem(field="initial_key", status="warn", message="Musical key (TKEY) is blank."))
        if opt["initial_key"]:
            patch["initial_key"] = opt["initial_key"]

    if copyright_val and publisher:
        dj_score += 5
        checks.append(MetadataCheckItem(field="copyright", status="pass", message="Copyright & Publisher set."))
    else:
        dj_score += 2 if (copyright_val or publisher) else 0
        issues.append("Copyright or Publisher tag is missing for rights protection.")
        if not copyright_val:
            patch["copyright"] = opt["copyright"]
        if not publisher:
            patch["publisher"] = opt["publisher"]

    if custom_tags:
        checks.append(
            MetadataCheckItem(
                field="custom_tags",
                status="pass",
                message=f"{len(custom_tags)} custom tag(s) ready to embed ({', '.join(list(custom_tags.keys())[:4])}).",
            )
        )

    # --- 4. Packaging & Embed Readiness (0-15) ---
    pkg_score = 0
    if has_audio_file:
        pkg_score += 6
    else:
        issues.append("No rendered audio file (.mp3/.wav) found on disk for this version yet.")

    if has_cover_or_thumb and bool(meta.get("embed_cover", True)):
        pkg_score += 5
        checks.append(MetadataCheckItem(field="embed_cover", status="pass", message="Cover/Thumbnail ready to embed."))
    elif has_cover_or_thumb:
        pkg_score += 2
        checks.append(MetadataCheckItem(field="embed_cover", status="warn", message="Cover exists, but 'Embed Cover Art' is unchecked."))
        recs.append("Enable 'Embed Cover Art' so players and YouTube uploads show artwork.")
    else:
        checks.append(MetadataCheckItem(field="embed_cover", status="warn", message="No cover image or thumbnail attached."))

    if has_video_mp4:
        pkg_score += 4
    else:
        recs.append("Render the Visualizer MP4 so YouTube video container tags are also embedded.")

    # --- 5. Clean Formatting & YouTube Compliance (0-15) ---
    fmt_score = 0
    if title and "_" not in title and not title.lower().endswith((".wav", ".mp3", ".mp4")):
        fmt_score += 6
    elif title:
        issues.append("Title looks like a raw filename/slug (contains underscores or file extension).")
        patch["title"] = opt["title"]

    if 15 <= len(title) <= 100:
        fmt_score += 5
    elif title:
        issues.append(f"Title length ({len(title)} chars) is outside YouTube's clean 15–100 char window.")
        patch["title"] = opt["title"]

    if len(hashtags) <= 5 and all(h.startswith("#") for h in hashtags):
        fmt_score += 4
    else:
        issues.append("Keep hashtags clean (#Tag format, max 5) to avoid YouTube spam filters.")
        patch["hashtags"] = opt["hashtags"]

    total = min(100, identity_score + yt_score + dj_score + pkg_score + fmt_score)
    verdict: Literal["ready", "needs_polish", "missing_critical"] = (
        "ready"
        if total >= 82 and not any(c.status == "fail" for c in checks)
        else ("missing_critical" if total < 55 or any(c.status == "fail" for c in checks) else "needs_polish")
    )

    llm_notes = ""
    source: Literal["llm+rules", "rules"] = "rules"
    if callable(llm_fn):
        sys_prompt = (
            "You are a YouTube Music SEO & Audio Metadata Optimizer. "
            "Review the user's manual music metadata (including custom_tags) alongside the YouTube SEO kit and return STRICT JSON: "
            '{"llm_notes": "1-2 concise sentences of review advice", '
            '"suggested_patch": {optional improved title/genre/comment/keywords/hashtags/custom_tags only for fields that need work}}.'
        )
        user_payload = {
            "current_metadata": meta,
            "youtube_seo_kit": {
                "title": seo_d.get("title"),
                "keywords_used": seo_d.get("keywords_used"),
                "tags": (seo_d.get("tags") or [])[:12],
                "hashtags": seo_d.get("hashtags"),
            },
            "rule_issues": issues,
            "current_score": total,
        }
        try:
            raw = llm_fn(sys_prompt, json.dumps(user_payload, ensure_ascii=False))
            parsed = _parse_llm_json(raw)
            if parsed:
                source = "llm+rules"
                llm_notes = str(parsed.get("llm_notes") or "").strip()
                llm_patch = parsed.get("suggested_patch")
                if isinstance(llm_patch, dict):
                    allowed = {
                        "title", "artist", "album", "genre", "date", "bpm",
                        "initial_key", "composer", "publisher", "copyright",
                        "comment", "keywords", "hashtags", "custom_tags",
                    }
                    for k, v in llm_patch.items():
                        if k in allowed and v not in (None, "", [], {}):
                            patch[k] = sanitize_custom_tags(v) if k == "custom_tags" else v
        except Exception:
            pass

    report = MetadataReviewReport(
        score=total,
        grade=_grade(total),
        verdict=verdict,
        identity_score=identity_score,
        youtube_alignment_score=yt_score,
        dj_streaming_score=dj_score,
        packaging_score=pkg_score,
        formatting_score=fmt_score,
        checks=checks,
        issues=_dedupe_str(issues),
        recommendations=_dedupe_str(recs),
        suggested_patch=patch,
        llm_notes=llm_notes,
        source=source,
        reviewed_at=_utc_now_iso(),
    )
    return report.model_dump(mode="json")


def embed_metadata_into_file(
    file_path: Path,
    metadata: Dict[str, Any],
    *,
    cover_image_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Losslessly embeds standard + dynamic custom_tags into .mp3, .wav, or .mp4 via `ffmpeg -c copy`."""
    src = Path(file_path)
    if not src.is_file():
        return {"path": str(src), "embedded": False, "error": "File does not exist"}

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"path": str(src), "embedded": False, "error": "ffmpeg binary not found in PATH"}

    ext = src.suffix.lower()
    if ext not in {".mp3", ".wav", ".mp4", ".m4a"}:
        return {"path": str(src), "embedded": False, "error": f"Unsupported media format '{ext}'"}

    kw_str = ", ".join(_dedupe_str(metadata.get("keywords") or []))
    hash_str = " ".join(_dedupe_str(metadata.get("hashtags") or []))
    comment_full = str(metadata.get("comment") or "").strip()
    if hash_str and hash_str not in comment_full:
        comment_full = f"{comment_full}\n{hash_str}".strip()

    tag_pairs = [
        ("title", str(metadata.get("title") or "").strip()),
        ("artist", str(metadata.get("artist") or "").strip()),
        ("album", str(metadata.get("album") or "").strip()),
        ("album_artist", str(metadata.get("album_artist") or "").strip()),
        ("genre", str(metadata.get("genre") or "").strip()),
        ("date", str(metadata.get("date") or "").strip()),
        ("TBPM" if ext == ".mp3" else "bpm", str(metadata.get("bpm") or "").strip()),
        ("TKEY" if ext == ".mp3" else "initial_key", str(metadata.get("initial_key") or "").strip()),
        ("composer", str(metadata.get("composer") or "").strip()),
        ("publisher", str(metadata.get("publisher") or "").strip()),
        ("copyright", str(metadata.get("copyright") or "").strip()),
        ("comment", comment_full),
        ("description", comment_full),
        ("keywords", kw_str),
        ("lyrics", str(metadata.get("lyrics") or "").strip()),
    ]

    # Append dynamic user-defined custom tags
    for ck, cv in sanitize_custom_tags(metadata.get("custom_tags")).items():
        tag_pairs.append((ck, cv))

    tmp = src.with_name(f"{src.stem}.meta_tmp{src.suffix}")
    use_cover = (
        ext == ".mp3"
        and bool(metadata.get("embed_cover", True))
        and cover_image_path is not None
        and Path(cover_image_path).is_file()
    )

    cmd: List[str] = [ffmpeg, "-y", "-v", "error", "-i", str(src)]
    if use_cover:
        cmd += [
            "-i", str(cover_image_path),
            "-map", "0:a",
            "-map", "1:v",
            "-c:a", "copy",
            "-c:v", "mjpeg",
            "-id3v2_version", "3",
            "-metadata:s:v", "title=Album cover",
            "-metadata:s:v", "comment=Cover (front)",
        ]
    else:
        cmd += ["-map", "0", "-c", "copy"]
        if ext == ".mp3":
            cmd += ["-id3v2_version", "3"]
        elif ext == ".mp4":
            cmd += ["-movflags", "use_metadata_tags"]

    for k, v in tag_pairs:
        if v:
            cmd += ["-metadata", f"{k}={v}"]

    cmd.append(str(tmp))

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
            return {
                "path": str(src),
                "embedded": False,
                "error": (proc.stderr or "ffmpeg metadata copy failed").strip()[:240],
            }
        os.replace(tmp, src)
        return {"path": str(src), "embedded": True, "cover_embedded": use_cover}
    except Exception as exc:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        return {"path": str(src), "embedded": False, "error": str(exc)}


def save_metadata_to_disk(
    output_dir: Path,
    base_slug: str,
    version_dir: Optional[Path],
    record: Dict[str, Any],
) -> Path:
    base = strip_version_suffix(base_slug)
    out_root = Path(output_dir).resolve()
    payload = json.dumps(record, indent=2, ensure_ascii=False)

    track_root = out_root / base
    track_root.mkdir(parents=True, exist_ok=True)
    root_file = track_root / "metadata.json"
    root_file.write_text(payload, encoding="utf-8")

    if version_dir is not None:
        vdir = Path(version_dir)
        vdir.mkdir(parents=True, exist_ok=True)
        ver_file = vdir / "metadata.json"
        ver_file.write_text(payload, encoding="utf-8")
        return ver_file
    return root_file


def load_metadata_from_disk(
    output_dir: Path,
    base_slug: str,
    version_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    base = strip_version_suffix(base_slug)
    candidates: List[Path] = []
    if version_dir is not None:
        candidates.append(Path(version_dir) / "metadata.json")
    candidates.append(Path(output_dir) / base / "metadata.json")

    for p in candidates:
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (OSError, json.JSONDecodeError):
                continue
    return None
