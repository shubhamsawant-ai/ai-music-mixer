"""Helper functions used by studio.services.youtube_seo_kit_service."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Literal, Optional, Sequence

from studio.constants.youtube_seo_kit_constants import STOPWORDS
from studio.services.language_style_registry import get_default_registry


def dedupe_preserve(items: Sequence[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for raw in items:
        clean = re.sub(r"\s+", " ", str(raw or "").strip())
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def trim_tags_to_budget(tags: Sequence[str], max_chars: int = 490) -> List[str]:
    kept: List[str] = []
    total = 0
    for tag in dedupe_preserve(tags):
        sep = 2 if kept else 0
        if total + sep + len(tag) > max_chars:
            continue
        kept.append(tag)
        total += sep + len(tag)
    return kept


def clean_hashtag(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "", str(raw or "").lstrip("#").strip())
    return f"#{cleaned}" if cleaned else ""


def fmt_mmss(sec: int) -> str:
    s = max(0, int(sec))
    return f"{s // 60}:{s % 60:02d}"


def extract_spec_dict(spec: Any) -> Dict[str, Any]:
    if spec is None:
        return {}
    if isinstance(spec, dict):
        return dict(spec)
    if hasattr(spec, "model_dump"):
        return dict(spec.model_dump())
    return {}


def extract_query_keywords(query: str) -> List[str]:
    text = str(query or "").strip()
    if not text:
        return []
    out: List[str] = []

    # 1. Capture explicit BPM phrases like "132 bpm"
    for bpm_m in re.findall(r"\d{2,3}\s*bpm", text, flags=re.IGNORECASE):
        out.append(re.sub(r"\s+", " ", bpm_m.strip().lower()))

    # 2. Capture short comma/pipe/slash-delimited phrases
    for chunk in re.split(r"[,|/-]+", text):
        c = chunk.strip()
        if 2 <= len(c) <= 36 and len(c.split()) <= 4:
            out.append(c.lower())

    # 3. Extract meaningful individual tokens from space-separated search queries
    words = re.findall(r"[A-Za-z0-9]+", text.lower())
    for w in words:
        if len(w) >= 3 and not w.isdigit() and w not in STOPWORDS:
            out.append(w)

    return dedupe_preserve(out)


def fetch_trend_keywords(
    trend_service: Any,
    query: str,
    spec_dict: Dict[str, Any],
    category: Optional[str] = None,
) -> List[str]:
    keywords: List[str] = []

    # 1. User's explicit search query keywords take highest priority
    keywords.extend(extract_query_keywords(query))

    # 2. Core TrackSpec metadata
    style_words = str(spec_dict.get("style") or "electronic").replace("_", " ").strip()
    bpm = int(spec_dict.get("bpm") or 140)
    lang = str(spec_dict.get("lang") or "en").lower()

    if style_words:
        keywords.append(style_words)
    if category:
        keywords.append(str(category).replace("_", " "))
    keywords.append(f"{bpm} bpm")
    from studio.services.language_style_registry import get_default_registry

    _reg = get_default_registry()
    _lang_spec = _reg.get_language(lang)
    _style_spec = _reg.get_style(spec_dict.get("style"))
    if _lang_spec:
        keywords.extend(_lang_spec.seo_keywords[:4])
    elif lang == "hi":
        keywords.extend(["hinglish", "desi", "hindi"])
    if _style_spec:
        keywords.extend(_style_spec.seo_keywords[:4])
    _mashup_srcs = spec_dict.get("mashup_sources")
    if isinstance(_mashup_srcs, list) and _mashup_srcs:
        keywords.append("vocal mashup")
        for _ms in _mashup_srcs[:3]:
            keywords.append(str(_ms).strip())

    # 3. Researched trend subgenres/tags from TrendResearchService
    if trend_service is not None:
        brief: Any = None
        for meth_name in ("research", "get_trend_brief", "get_brief", "search"):
            fn = getattr(trend_service, meth_name, None)
            if callable(fn):
                try:
                    brief = fn(query)
                    break
                except TypeError:
                    try:
                        brief = fn(query=query)
                        break
                    except Exception:
                        continue
                except Exception:
                    continue

        brief_dict: Dict[str, Any] = {}
        if isinstance(brief, dict):
            brief_dict = brief
        elif brief is not None and hasattr(brief, "model_dump"):
            brief_dict = brief.model_dump()

        for key in ("dominant_subgenres", "keywords", "tags", "trending_tags"):
            vals = brief_dict.get(key)
            if isinstance(vals, list):
                keywords.extend(str(v) for v in vals if v)

    return dedupe_preserve(keywords)[:12]


def grade_from_score(total: int) -> Literal["A+", "A", "B", "C", "D"]:
    if total >= 90:
        return "A+"
    if total >= 80:
        return "A"
    if total >= 70:
        return "B"
    if total >= 60:
        return "C"
    return "D"


def parse_json_response(raw: str) -> Optional[Dict[str, Any]]:
    text = str(raw or "").strip()
    if not text:
        return None
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def build_template_seo(
    spec_dict: Dict[str, Any],
    *,
    base_slug: str,
    version: int,
    search_query: str,
    trend_keywords: List[str],
    chapters: List[str],
) -> Dict[str, Any]:
    raw_title = str(spec_dict.get("title") or base_slug.replace("_", " ").title()).strip()
    style_label = str(spec_dict.get("style") or "electronic").replace("_", " ").title()
    bpm = int(spec_dict.get("bpm") or 140)
    key = str(spec_dict.get("key") or "G minor")
    lang = str(spec_dict.get("lang") or "en").lower()
    primary_kw = trend_keywords[0] if trend_keywords else style_label

    # Target 45-70 chars for Primary Title
    title = f"{raw_title} | {bpm} BPM {style_label} Mix [MFX]"
    if len(title) > 70:
        title = f"{raw_title} | {bpm} BPM {style_label}"
    if len(title) > 70:
        title = title[:67].rstrip(" |-") + " Mix"
    if len(title) < 45:
        title = f"{raw_title} — {bpm} BPM {primary_kw.title()} Anthem [MFX]"
        if len(title) > 70:
            title = title[:70].rstrip(" |-")

    alt_titles = [
        f"{raw_title} ({bpm} BPM {style_label}) — High Energy Bass Mix",
        f"{primary_kw.title()} Anthem: {raw_title} | {bpm} BPM [MFX]",
        f"{raw_title} | Non-Stop {style_label} ({key} · {bpm} BPM)",
    ]

    hashtags = dedupe_preserve(
        [
            "#MFX",
            clean_hashtag(style_label),
            f"#{bpm}BPM",
            *(
                get_default_registry().get_language(lang).seo_hashtags[:2]
                if get_default_registry().get_language(lang)
                else ["#AIMusic"]
            ),
            *(
                get_default_registry().get_style(spec_dict.get("style")).seo_hashtags[:2]
                if get_default_registry().get_style(spec_dict.get("style"))
                else []
            ),
            clean_hashtag(primary_kw),
        ]
    )[:5]

    kw_line = ", ".join(trend_keywords[:5]) if trend_keywords else style_label
    chapters_block = "\n".join(chapters)
    description = (
        f"Turn up {raw_title} — a high-impact {bpm} BPM {style_label} release in {key}, "
        f"engineered by MFX for heavy playback, gym PRs, late-night drives, and focused sessions.\n\n"
        f"Sound Profile & Keywords: {kw_line}. Mastered for punchy sub-bass, clean stereo width, and gapless transitions.\n\n"
        f"Track Chapters:\n{chapters_block}\n\n"
        f"Enjoyed this v{version} master? Subscribe to MFX, drop a like, add it to your playlist, "
        f"and comment what BPM or genre you want next!\n\n"
        f"Production: MFX Studio (AI-Assisted Music · Category: Music)\n"
        f"{' '.join(hashtags)}"
    )

    raw_tags = [
        raw_title.lower(),
        f"{raw_title.lower()} {bpm} bpm",
        style_label.lower(),
        f"{style_label.lower()} mix",
        f"{bpm} bpm music",
        f"{bpm} bpm {style_label.lower()}",
        key.lower(),
        "MFX",
        "bass boosted mix",
        "workout music",
        "high energy electronic",
        "ai music studio",
        "new electronic music 2026",
        "club bass mix",
        "night drive music",
        "focus energy mix",
    ] + [k.lower() for k in trend_keywords]
    if lang == "hi":
        raw_tags.extend(["hinglish song", "desi bass", "indian edm", "desi club mix"])
    tags = trim_tags_to_budget(raw_tags, max_chars=485)

    hook_words = raw_title.upper().split()[:4]
    thumb_hook = " ".join(hook_words) if hook_words else f"{bpm} BPM ANTHEM"
    thumb_badge = f"{bpm} BPM · {style_label.upper()}"

    return {
        "title": title,
        "alternate_titles": alt_titles,
        "description": description,
        "tags": tags,
        "hashtags": hashtags,
        "chapters": chapters,
        "thumbnail_hook": thumb_hook,
        "thumbnail_badge": thumb_badge,
    }
