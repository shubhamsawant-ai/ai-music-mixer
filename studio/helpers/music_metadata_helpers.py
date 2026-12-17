"""Helper functions used by studio.services.music_metadata_service."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Sequence

from studio.constants.music_metadata_constants import STANDARD_TAG_ALIASES


def utc_now_iso() -> str:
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


def dedupe_str(items: Sequence[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for raw in items:
        s = re.sub(r"\s+", " ", str(raw or "").strip())
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def render_template(tpl: str, values: Dict[str, str]) -> str:
    text = str(tpl or "")
    for k, v in values.items():
        text = text.replace(f"{{{k}}}", v)
    return re.sub(r"\s{2,}", " ", text).strip(" —-")


def normalize_tags_dict(raw_tags: Dict[str, Any]) -> tuple[Dict[str, str], Dict[str, str]]:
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
        if lk and sv and lk not in STANDARD_TAG_ALIASES:
            custom[str(orig_k).strip()] = sv

    return standard, custom


def parse_llm_json(raw: str) -> Optional[Dict[str, Any]]:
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
