from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field

from studio.orchestrator.version_utils import strip_version_suffix
from studio.services.music_registry import get_default_registry

LLMCallable = Callable[[str, str], str]

_SECTION_RE = re.compile(
    r"^\[((?:intro\vert{}verse\vert{}pre-?chorus\vert{}chorus\vert{}hook\vert{}build-?up\vert{}drop\vert{}bridge\vert{}breakdown\vert{}outro\vert{}refrain\vert{}interlude)[^\]]*)\]$",
    flags=re.IGNORECASE,
)
_TIMESTAMP_RE = re.compile(r"\b\d{1,2}:\d{2}\b")
_HASHTAG_RE = re.compile(r"#[A-Za-z0-9_]+")
_HOOK_TRIGGERS = (
    "bpm",
    "mix",
    "anthem",
    "remix",
    "bass",
    "workout",
    "gym",
    "phonk",
    "trance",
    "psytrance",
    "club",
    "dj",
    "chill",
    "ambient",
    "official",
    "beats",
    "rap",
    "hardstyle",
    "focus",
    "motivation",
    "|",
    "[",
)
_CTA_WORDS = ("subscribe", "like", "comment", "playlist", "share", "follow", "stream", "save")


class SeoScoreBreakdown(BaseModel):
    title_score: int = Field(0, ge=0, le=25)
    keyword_score: int = Field(0, ge=0, le=20)
    description_score: int = Field(0, ge=0, le=20)
    tags_score: int = Field(0, ge=0, le=15)
    packaging_score: int = Field(0, ge=0, le=20)
    total_score: int = Field(0, ge=0, le=100)
    grade: Literal["A+", "A", "B", "C", "D"] = "D"
    tag_char_count: int = 0
    issues: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)


class YouTubeSeoKit(BaseModel):
    version: int = 1
    base_slug: str = ""
    search_query: str = ""
    keywords_used: List[str] = Field(default_factory=list)
    title: str = ""
    alternate_titles: List[str] = Field(default_factory=list)
    description: str = ""
    tags: List[str] = Field(default_factory=list)
    hashtags: List[str] = Field(default_factory=list)
    chapters: List[str] = Field(default_factory=list)
    thumbnail_hook: str = ""
    thumbnail_badge: str = ""
    source: Literal["llm+search", "template+search"] = "template+search"
    updated_at: str = ""
    seo_score: SeoScoreBreakdown = Field(default_factory=SeoScoreBreakdown)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _dedupe_preserve(items: Sequence[str]) -> List[str]:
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


def _trim_tags_to_budget(tags: Sequence[str], max_chars: int = 490) -> List[str]:
    kept: List[str] = []
    total = 0
    for tag in _dedupe_preserve(tags):
        sep = 2 if kept else 0
        if total + sep + len(tag) > max_chars:
            continue
        kept.append(tag)
        total += sep + len(tag)
    return kept


def _clean_hashtag(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "", str(raw or "").lstrip("#").strip())
    return f"#{cleaned}" if cleaned else ""


def _fmt_mmss(sec: int) -> str:
    s = max(0, int(sec))
    return f"{s // 60}:{s % 60:02d}"


def estimate_chapters_from_lyrics(lyrics_text: str, duration_sec: int = 135) -> List[str]:
    headers: List[str] = []
    for line in str(lyrics_text or "").splitlines():
        m = _SECTION_RE.match(line.strip())
        if m:
            headers.append(m.group(1).strip().title())
    if not headers:
        headers = ["Intro", "Verse 1", "Build-Up", "Main Drop", "Outro"]
    dur = max(30, int(duration_sec or 135))
    count = len(headers)
    chapters: List[str] = []
    for idx, label in enumerate(headers):
        ts = 0 if idx == 0 else int((dur * idx) / count)
        chapters.append(f"{_fmt_mmss(ts)} {label}")
    return chapters


def _extract_spec_dict(spec: Any) -> Dict[str, Any]:
    if spec is None:
        return {}
    if isinstance(spec, dict):
        return dict(spec)
    if hasattr(spec, "model_dump"):
        return dict(spec.model_dump())
    return {}


_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "your", "music",
    "song", "track", "audio", "video", "youtube", "official", "full", "new", "best",
    "mix", "type", "beat", "beats", "2025", "2026",
}


def _extract_query_keywords(query: str) -> List[str]:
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
        if len(w) >= 3 and not w.isdigit() and w not in _STOPWORDS:
            out.append(w)

    return _dedupe_preserve(out)


def _fetch_trend_keywords(
    trend_service: Any,
    query: str,
    spec_dict: Dict[str, Any],
    category: Optional[str] = None,
) -> List[str]:
    keywords: List[str] = []

    # 1. User's explicit search query keywords take highest priority
    keywords.extend(_extract_query_keywords(query))

    # 2. Core TrackSpec metadata
    style_words = str(spec_dict.get("style") or "electronic").replace("_", " ").strip()
    bpm = int(spec_dict.get("bpm") or 140)
    lang = str(spec_dict.get("lang") or "en").lower()

    if style_words:
        keywords.append(style_words)
    if category:
        keywords.append(str(category).replace("_", " "))
    keywords.append(f"{bpm} bpm")
    from studio.services.music_registry import get_default_registry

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

    return _dedupe_preserve(keywords)[:12]



def _grade_from_score(total: int) -> Literal["A+", "A", "B", "C", "D"]:
    if total >= 90:
        return "A+"
    if total >= 80:
        return "A"
    if total >= 70:
        return "B"
    if total >= 60:
        return "C"
    return "D"


def score_youtube_seo(
    seo_kit: Dict[str, Any] | YouTubeSeoKit,
    *,
    trend_keywords: Optional[Sequence[str]] = None,
    has_video_mp4: bool = False,
    has_thumbnail_or_cover: bool = False,
    audio_judge_score: Optional[float] = None,
) -> SeoScoreBreakdown:
    kit = seo_kit.model_dump() if isinstance(seo_kit, YouTubeSeoKit) else dict(seo_kit or {})
    title = str(kit.get("title") or "").strip()
    description = str(kit.get("description") or "").strip()
    tags = _dedupe_preserve([str(t) for t in (kit.get("tags") or []) if str(t).strip()])
    hashtags = [_clean_hashtag(h) for h in (kit.get("hashtags") or [])]
    hashtags = [h for h in _dedupe_preserve(hashtags) if h]

    kw_pool = _dedupe_preserve(
        list(trend_keywords or [])
        or list(kit.get("keywords_used") or [])
        or tags[:6]
    )

    issues: List[str] = []
    recs: List[str] = []

    # --- 1. Title CTR & Length (0-25) ---
    title_score = 0
    t_len = len(title)
    if 45 <= t_len <= 70:
        title_score += 10
    elif 30 <= t_len <= 85:
        title_score += 6
        issues.append(f"Title length is {t_len} chars (ideal YouTube CTR sweet spot is 45–70 chars).")
        recs.append("Tighten or expand the Primary Title to land between 45 and 70 characters.")
    else:
        title_score += 2 if t_len > 0 else 0
        issues.append(f"Title length is {t_len} chars (outside optimal 45–70 char range).")
        recs.append("Rewrite the Primary Title to 45–70 characters with a clear genre/vibe hook.")

    title_lower = title.lower()
    if kw_pool and any(k.lower() in title_lower for k in kw_pool):
        title_score += 8
    elif title:
        title_score += 3
        issues.append("Primary Title does not include a primary genre/trend keyword.")
        recs.append(f"Include a researched keyword such as '{kw_pool[0]}' in the Primary Title." if kw_pool else "Add your main genre keyword to the Title.")

    if any(tok in title_lower for tok in _HOOK_TRIGGERS):
        title_score += 5
    else:
        issues.append("Title lacks a BPM, genre, or click-trigger hook.")
        recs.append("Add BPM or a format hook (e.g. '150 BPM Hardstyle Mix' or '[MFX]').")

    is_spammy = "!!!" in title or (len(title) > 15 and title == title.upper())
    if title and not is_spammy:
        title_score += 2
    elif is_spammy:
        issues.append("Title uses ALL-CAPS or excessive punctuation, which can hurt CTR trust.")
        recs.append("Use clean Title Case instead of all-caps or repeated exclamation marks.")

    # --- 2. Trend & Keyword Match (0-20) ---
    desc_lower = description.lower()
    tags_lower = " ".join(t.lower() for t in tags)
    keyword_score = 0
    if kw_pool:
        in_title = sum(1 for k in kw_pool if k.lower() in title_lower)
        in_desc = sum(1 for k in kw_pool if k.lower() in desc_lower)
        in_tags = sum(1 for k in kw_pool if k.lower() in tags_lower)
        keyword_score += min(8, in_title * 4)
        keyword_score += min(6, in_desc * 2)
        keyword_score += min(6, in_tags * 2)
        if in_desc < 2:
            issues.append("Description uses fewer than 2 researched trend keywords.")
            recs.append("Weave 2–3 researched genre/mood keywords naturally into the first two paragraphs.")
        if in_tags < 2:
            issues.append("Tags do not sufficiently reflect researched trend keywords.")
            recs.append("Include your top trend keywords directly in the YouTube Tags list.")
    else:
        keyword_score = 10 if (title and description and tags) else 4

    # --- 3. Description Quality (0-20) ---
    description_score = 0
    if len(description) >= 300:
        description_score += 6
    elif len(description) >= 150:
        description_score += 3
        issues.append(f"Description is short ({len(description)} chars; target 300+ chars).")
        recs.append("Expand description with track vibe, use-case (gym/focus/club), and production specs.")
    else:
        issues.append("Description is too thin for YouTube search indexing (<150 chars).")
        recs.append("Write at least 300 characters covering hook, mood, chapters, and hashtags.")

    first_block = description[:160].strip()
    if len(first_block) >= 60:
        description_score += 4
    else:
        issues.append("Opening above-the-fold hook is weak or missing.")
        recs.append("Lead with a compelling 1–2 sentence hook in the first 150 characters.")

    if _TIMESTAMP_RE.search(description):
        description_score += 4
    else:
        issues.append("Description is missing chapter timestamps (e.g. 0:00 Intro).")
        recs.append("Add 0:00 section timestamps so YouTube enables chapter scrubbing.")

    desc_hashtags = _HASHTAG_RE.findall(description)
    all_hashtags = _dedupe_preserve(desc_hashtags + hashtags)
    if 3 <= len(all_hashtags) <= 8:
        description_score += 3
    elif len(all_hashtags) > 8:
        description_score += 1
        issues.append(f"Too many hashtags ({len(all_hashtags)}); YouTube recommends 3–5 focused hashtags.")
        recs.append("Trim hashtags to 3–5 high-signal tags.")
    else:
        issues.append("Fewer than 3 hashtags found in description/hashtags.")
        recs.append("Include 3–5 targeted hashtags at the end of the description.")

    if any(w in desc_lower for w in _CTA_WORDS):
        description_score += 3
    else:
        issues.append("Description lacks an engagement CTA (subscribe, playlist, or comment prompt).")
        recs.append("Add a short call-to-action encouraging listeners to save to a playlist or subscribe.")

    # --- 4. Tags Coverage & Limit (0-15) ---
    tags_score = 0
    tag_joined = ", ".join(tags)
    tag_char_count = len(tag_joined)

    if 12 <= len(tags) <= 25:
        tags_score += 8
    elif 6 <= len(tags) < 12:
        tags_score += 4
        issues.append(f"Only {len(tags)} unique tags (recommended 12–25 tags).")
        recs.append("Add more long-tail genre, BPM, mood, and use-case tags.")
    elif len(tags) > 25:
        tags_score += 5
        issues.append(f"{len(tags)} tags is slightly bloated; keep 15–25 sharp tags.")
    else:
        issues.append("Very few YouTube tags provided.")
        recs.append("Add 15–22 relevant tags mixing broad genre and specific mood phrases.")

    if tag_char_count > 500:
        tags_score += 1
        issues.append(f"Tags exceed YouTube's 500-character limit ({tag_char_count}/500 chars).")
        recs.append("Trim tags so total comma-separated length stays under 500 characters.")
    elif 200 <= tag_char_count <= 500:
        tags_score += 7
    elif 100 <= tag_char_count < 200:
        tags_score += 4
        issues.append(f"Tag budget under-utilized ({tag_char_count}/500 chars; target 300–495).")
        recs.append("Fill out remaining tag budget with long-tail search phrases up to ~480 chars.")
    else:
        issues.append(f"Tag budget heavily under-utilized ({tag_char_count}/500 chars).")

    # --- 5. Release Packaging (0-20) ---
    packaging_score = 0
    if has_video_mp4:
        packaging_score += 8
    else:
        issues.append("No rendered visualizer MP4 attached for this version yet.")
        recs.append("Render the Visualizer MP4 (or click Approve & Finalize) before uploading.")

    if has_thumbnail_or_cover:
        packaging_score += 6
    else:
        issues.append("No 16:9 YouTube thumbnail or cover image attached.")
        recs.append("Generate a 16:9 YouTube thumbnail or attach a cover image in the Visualizer card.")

    if audio_judge_score is not None:
        if float(audio_judge_score) >= 7.5:
            packaging_score += 6
        elif float(audio_judge_score) >= 6.0:
            packaging_score += 3
            issues.append(f"Post-Judge audio score is {float(audio_judge_score):.1f}/10 (target >= 7.5).")
            recs.append("Run Sync & Judge or polish the mix to hit 7.5+/10 before publishing.")
        else:
            issues.append(f"Post-Judge audio score is low ({float(audio_judge_score):.1f}/10).")
    else:
        packaging_score += 2
        recs.append("Run Sync & Judge on this version to record a verified audio quality score.")

    total = min(100, title_score + keyword_score + description_score + tags_score + packaging_score)
    return SeoScoreBreakdown(
        title_score=title_score,
        keyword_score=keyword_score,
        description_score=description_score,
        tags_score=tags_score,
        packaging_score=packaging_score,
        total_score=total,
        grade=_grade_from_score(total),
        tag_char_count=tag_char_count,
        issues=issues,
        recommendations=recs,
    )


def _parse_json_response(raw: str) -> Optional[Dict[str, Any]]:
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


def _build_template_seo(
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

    hashtags = _dedupe_preserve(
        [
            "#MFX",
            _clean_hashtag(style_label),
            f"#{bpm}BPM",
            *(get_default_registry().get_language(lang).seo_hashtags[:2] if get_default_registry().get_language(lang) else ["#AIMusic"]),
            *(get_default_registry().get_style(spec_dict.get("style")).seo_hashtags[:2] if get_default_registry().get_style(spec_dict.get("style")) else []),
            _clean_hashtag(primary_kw),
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
    tags = _trim_tags_to_budget(raw_tags, max_chars=485)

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


def generate_youtube_seo_kit(
    spec: Any,
    *,
    trend_service: Any = None,
    llm_fn: Optional[LLMCallable] = None,
    search_query: Optional[str] = None,
    category: Optional[str] = None,
    existing_kit: Optional[Dict[str, Any]] = None,
    improve_issues: Optional[Sequence[str]] = None,
    version: int = 1,
    has_video_mp4: bool = False,
    has_thumbnail_or_cover: bool = False,
    audio_judge_score: Optional[float] = None,
) -> Dict[str, Any]:
    spec_dict = _extract_spec_dict(spec)
    base_slug = strip_version_suffix(spec_dict.get("slug") or spec_dict.get("title") or "mfx_track")
    style_clean = str(spec_dict.get("style") or "electronic").replace("_", " ").strip()
    bpm = int(spec_dict.get("bpm") or 140)
    duration = int(spec_dict.get("duration") or 135)
    lang = str(spec_dict.get("lang") or "en")

    resolved_query = str(search_query or "").strip() or (
        f"{spec_dict.get('title') or base_slug} {style_clean} {bpm} BPM {lang}"
    ).strip()

    trend_keywords = _fetch_trend_keywords(
        trend_service=trend_service,
        query=resolved_query,
        spec_dict=spec_dict,
        category=category,
    )
    chapters = estimate_chapters_from_lyrics(str(spec_dict.get("lyrics_text") or ""), duration_sec=duration)

    draft = _build_template_seo(
        spec_dict,
        base_slug=base_slug,
        version=int(version or 1),
        search_query=resolved_query,
        trend_keywords=trend_keywords,
        chapters=chapters,
    )
    source: Literal["llm+search", "template+search"] = "template+search"

    if callable(llm_fn):
        system_prompt = (
            "You are a YouTube Music SEO strategist for MFX. "
            "Return STRICT JSON only with keys: title, alternate_titles (list of 3), "
            "description, tags (list of 15-22 lowercase strings whose comma-joined length is <= 490 chars), "
            "hashtags (list of 3-5 #tags), chapters (list of 'M:SS Label'), "
            "thumbnail_hook (2-5 uppercase words), thumbnail_badge (short badge). "
            "Primary title MUST be 45-70 characters, Title Case, include genre/BPM/keyword, no spammy all-caps. "
            "Description MUST be >= 320 chars with an above-the-fold hook, researched keywords, timestamps, CTA, and 3-5 hashtags."
        )
        user_payload: Dict[str, Any] = {
            "search_query": resolved_query,
            "category": category or "",
            "trend_keywords": trend_keywords,
            "version": int(version or 1),
            "track_spec": {
                "title": spec_dict.get("title"),
                "style": style_clean,
                "bpm": bpm,
                "key": spec_dict.get("key"),
                "duration": duration,
                "lang": lang,
                "prompt": str(spec_dict.get("prompt") or "")[:400],
            },
            "estimated_chapters": chapters,
        }
        if existing_kit and improve_issues:
            user_payload["mode"] = "improve_existing_seo"
            user_payload["preserve_and_improve_existing"] = {
                "title": existing_kit.get("title"),
                "description": existing_kit.get("description"),
                "tags": existing_kit.get("tags"),
                "hashtags": existing_kit.get("hashtags"),
            }
            user_payload["issues_to_fix"] = list(improve_issues)

        try:
            raw = llm_fn(system_prompt, json.dumps(user_payload, ensure_ascii=False))
            parsed = _parse_json_response(raw)
            if parsed and parsed.get("title") and parsed.get("description"):
                source = "llm+search"
                draft["title"] = str(parsed.get("title") or draft["title"]).strip()
                alts = parsed.get("alternate_titles")
                if isinstance(alts, list) and alts:
                    draft["alternate_titles"] = _dedupe_preserve([str(a) for a in alts])[:3]
                draft["description"] = str(parsed.get("description") or draft["description"]).strip()
                llm_tags = parsed.get("tags")
                if isinstance(llm_tags, list) and llm_tags:
                    draft["tags"] = _trim_tags_to_budget([str(t) for t in llm_tags], max_chars=490)
                llm_hashes = parsed.get("hashtags")
                if isinstance(llm_hashes, list) and llm_hashes:
                    cleaned_h = [_clean_hashtag(str(h)) for h in llm_hashes]
                    draft["hashtags"] = [h for h in _dedupe_preserve(cleaned_h) if h][:5]
                llm_ch = parsed.get("chapters")
                if isinstance(llm_ch, list) and llm_ch:
                    draft["chapters"] = [str(c).strip() for c in llm_ch if str(c).strip()]
                if parsed.get("thumbnail_hook"):
                    draft["thumbnail_hook"] = str(parsed["thumbnail_hook"]).strip()
                if parsed.get("thumbnail_badge"):
                    draft["thumbnail_badge"] = str(parsed["thumbnail_badge"]).strip()
        except Exception:
            source = "template+search"

    # Guarantee hashtags appear at bottom of description if LLM omitted them
    _ms_list = [str(x).strip() for x in (spec_dict.get("mashup_sources") or []) if str(x).strip()]
    if _ms_list:
        _ms_joined = " x ".join(_ms_list)
        _mashup_srcs_line = f"Mashup Vocal Sources: {_ms_joined}"
        if _ms_joined.lower() not in draft["description"].lower():
            _desc_lines = draft["description"].rstrip().splitlines()
            if _desc_lines and _desc_lines[-1].strip().startswith("#"):
                _desc_lines.insert(-1, _mashup_srcs_line)
                draft["description"] = "\n".join(_desc_lines)
            else:
                draft["description"] = f"{draft['description'].rstrip()}\n\n{_mashup_srcs_line}"

    if draft["hashtags"] and not _HASHTAG_RE.search(draft["description"]):
        draft["description"] = f"{draft['description'].rstrip()}\n\n{' '.join(draft['hashtags'])}"
    if draft["chapters"] and not _TIMESTAMP_RE.search(draft["description"]):
        draft["description"] = f"{draft['description'].rstrip()}\n\nChapters:\n" + "\n".join(draft["chapters"])

    kit_data: Dict[str, Any] = {
        "version": int(version or 1),
        "base_slug": base_slug,
        "search_query": resolved_query,
        "keywords_used": trend_keywords,
        "title": draft["title"],
        "alternate_titles": draft["alternate_titles"],
        "description": draft["description"],
        "tags": draft["tags"],
        "hashtags": draft["hashtags"],
        "chapters": draft["chapters"],
        "thumbnail_hook": draft["thumbnail_hook"],
        "thumbnail_badge": draft["thumbnail_badge"],
        "source": source,
        "updated_at": _utc_now_iso(),
    }

    score = score_youtube_seo(
        kit_data,
        trend_keywords=trend_keywords,
        has_video_mp4=has_video_mp4,
        has_thumbnail_or_cover=has_thumbnail_or_cover,
        audio_judge_score=audio_judge_score,
    )
    kit_data["seo_score"] = score.model_dump(mode="json")
    return YouTubeSeoKit(**kit_data).model_dump(mode="json")


def save_seo_kit_to_disk(
    output_dir: Path,
    base_slug: str,
    version_dir: Optional[Path],
    seo_kit: Dict[str, Any],
) -> Path:
    base = strip_version_suffix(base_slug)
    out_root = Path(output_dir).resolve()
    payload = json.dumps(seo_kit, indent=2, ensure_ascii=False)

    track_root = out_root / base
    track_root.mkdir(parents=True, exist_ok=True)
    root_file = track_root / "seo_kit.json"
    root_file.write_text(payload, encoding="utf-8")

    if version_dir is not None:
        vdir = Path(version_dir)
        vdir.mkdir(parents=True, exist_ok=True)
        ver_file = vdir / "seo_kit.json"
        ver_file.write_text(payload, encoding="utf-8")
        return ver_file
    return root_file


def load_seo_kit_from_disk(
    output_dir: Path,
    base_slug: str,
    version_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    base = strip_version_suffix(base_slug)
    candidates: List[Path] = []
    if version_dir is not None:
        candidates.append(Path(version_dir) / "seo_kit.json")
    candidates.append(Path(output_dir) / base / "seo_kit.json")

    for path in candidates:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (OSError, json.JSONDecodeError):
                continue
    return None
