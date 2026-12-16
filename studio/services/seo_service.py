from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Any

from studio.models.track import (
    RetentionSignals,
    SeoAuditFinding,
    SeoCategoryBreakdown,
    SeoInputContext,
    YouTubeSeoPackage,
)

MAX_TITLE_LEN = 100
IDEAL_TITLE_MIN = 25
IDEAL_TITLE_MAX = 65
MAX_TAG_CHARS = 450
MAX_TAGS = 15
DEFAULT_SILENCE_THRESHOLD_SEC = 2.5


def seoSearch(query: str, timeout_sec: float = 2.5) -> list[str]:
    """Fetch YouTube autocomplete keyword suggestions for a search phrase; returns [] on error."""
    cleaned_query = re.sub(r"\s+", " ", query or "").strip()
    if not cleaned_query:
        return []

    encoded = urllib.parse.quote(cleaned_query)
    url = f"https://suggestqueries.google.com/complete/search?client=youtube&ds=yt&q={encoded}"

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")

        start = raw.find("[")
        end = raw.rfind("]")
        if start == -1 or end == -1:
            return []

        parsed = json.loads(raw[start : end + 1])
        suggestions: list[str] = []
        if isinstance(parsed, list) and len(parsed) > 1 and isinstance(parsed[1], list):
            for entry in parsed[1]:
                if isinstance(entry, list) and entry and isinstance(entry[0], str):
                    phrase = re.sub(r"\s+", " ", entry[0]).strip().lower()
                    if phrase and phrase not in suggestions:
                        suggestions.append(phrase)
        return suggestions
    except Exception:
        return []


class SeoService:
    """Generates YouTube SEO metadata, scores retention/metadata alignment, and writes release artifacts."""

    def __init__(
        self,
        enable_live_suggestions: bool = False,
        cache_path: Path | None = None,
        timeout_sec: float = 2.5,
    ) -> None:
        self.enable_live_suggestions = enable_live_suggestions
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self.timeout_sec = timeout_sec

    def evaluate_and_save(
        self,
        ctx: SeoInputContext,
        retention: RetentionSignals | None = None,
        embed_audio_tags: bool = True,
        write_sidecars: bool = True,
    ) -> YouTubeSeoPackage:
        output_dir = Path(ctx.output_dir)
        ret = retention or RetentionSignals()

        title = self._build_title(ctx)
        thumbnail_hook = self._build_thumbnail_hook(ctx)
        description = self._build_description(ctx, ret)
        tags = self._build_tags(ctx)

        breakdown, findings, score, passed = self._score_package(
            ctx=ctx,
            retention=ret,
            title=title,
            thumbnail_hook=thumbnail_hook,
            description=description,
            tags=tags,
        )

        embedded = False
        if embed_audio_tags:
            embedded = self._embed_audio_tags(ctx=ctx, title=title, tags=tags)

        package = YouTubeSeoPackage(
            title=title,
            description=description,
            tags=tags,
            thumbnail_hook=thumbnail_hook,
            chapters=[],
            altered_or_synthetic_content=bool(ctx.is_ai_generated),
            score=score,
            passed=passed,
            breakdown=breakdown,
            findings=findings,
            embedded_audio_tags=embedded,
        )

        if write_sidecars:
            self._write_sidecars(
                output_dir=output_dir,
                track_name=ctx.track_name,
                ctx=ctx,
                retention=ret,
                package=package,
            )

        return package

    # Backward-compatible helper if any caller still uses dict inputs
    def run_for_release(
        self,
        output_dir: Path,
        track_name: str,
        track_meta: dict[str, Any],
        lyrics_text: str = "",
        leading_silence_sec: float = 0.0,
    ) -> dict[str, Any]:
        ctx = SeoInputContext(
            track_name=track_name,
            output_dir=Path(output_dir),
            genre=str(track_meta.get("genre") or "Electronic"),
            mood=str(track_meta.get("mood") or "High Energy"),
            use_case=str(track_meta.get("use_case") or "Workout & Focus"),
            language=str(track_meta.get("language") or "English"),
            is_remix=bool(track_meta.get("is_remix", False)),
            is_ai_generated=bool(track_meta.get("is_ai_generated", True)),
            lyrics_text=lyrics_text,
            extra_meta=dict(track_meta),
        )
        retention = RetentionSignals(leading_silence_sec=float(leading_silence_sec))
        pkg = self.evaluate_and_save(
            ctx=ctx, retention=retention, embed_audio_tags=False, write_sidecars=True
        )
        return asdict(pkg)

    def _suggest_search_keywords(self, ctx: SeoInputContext) -> list[str]:
        if not self.enable_live_suggestions:
            return []

        genre = (ctx.genre or "").strip()
        mood = (ctx.mood or "").strip()
        use_case = (ctx.use_case or "").strip()
        language = (ctx.language or "").strip()

        seed_queries = [
            f"{genre} {use_case}".strip(),
            f"{mood} {genre}".strip(),
            (
                f"{language} {genre}".strip()
                if language.lower() != "english"
                else f"{genre} music".strip()
            ),
        ]

        cache: dict[str, list[str]] = {}
        if self.cache_path and self.cache_path.exists():
            try:
                loaded = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cache = {
                        str(k).lower(): [str(v) for v in vals if isinstance(v, str)]
                        for k, vals in loaded.items()
                        if isinstance(vals, list)
                    }
            except Exception:
                cache = {}

        collected: list[str] = []
        cache_dirty = False

        for q in seed_queries:
            key = re.sub(r"\s+", " ", q).strip().lower()
            if not key:
                continue
            if key in cache:
                suggestions = cache[key]
            else:
                suggestions = seoSearch(key, timeout_sec=self.timeout_sec)
                cache[key] = suggestions
                cache_dirty = True

            for item in suggestions:
                if item and item not in collected:
                    collected.append(item)

        if cache_dirty and self.cache_path is not None:
            try:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                self.cache_path.write_text(
                    json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8"
                )
            except Exception:
                pass

        return collected

    def _build_title(self, ctx: SeoInputContext) -> str:
        role_label = "Remix" if ctx.is_remix else "Track"
        clean_name = re.sub(r"\s+", " ", ctx.track_name).strip() or "Untitled"
        genre = re.sub(r"\s+", " ", ctx.genre).strip() or "Electronic"
        use_case = re.sub(r"\s+", " ", ctx.use_case).strip() or "Workout & Focus"

        candidate = f"{clean_name} — {genre} {role_label} for {use_case}"
        if len(candidate) > IDEAL_TITLE_MAX:
            candidate = f"{clean_name} — {genre} {role_label}"
        return candidate[:MAX_TITLE_LEN].strip()

    def _build_thumbnail_hook(self, ctx: SeoInputContext) -> str:
        if ctx.is_remix:
            return "REMIX CUT"
        mood_clean = re.sub(r"\s+", " ", ctx.mood).strip().upper()
        return (mood_clean or "HIGH ENERGY")[:16]

    def _build_description(
        self, ctx: SeoInputContext, retention: RetentionSignals
    ) -> str:
        role_word = "remix" if ctx.is_remix else "track"
        genre = ctx.genre.strip() or "Electronic"
        mood = ctx.mood.strip() or "High Energy"
        use_case = ctx.use_case.strip() or "Workout & Focus"
        language = ctx.language.strip() or "English"

        hook = (
            f"{genre} {role_word} with {mood.lower()} pacing built for {use_case.lower()} "
            f"and focused listening sessions."
        )
        lines = [
            hook,
            "",
            "Track Details:",
            f"• Track: {ctx.track_name}",
            f"• Genre: {genre}" + (f" ({ctx.subgenre})" if ctx.subgenre else ""),
            f"• Language: {language}",
            f"• Best For: {use_case}",
        ]
        if ctx.bpm:
            lines.append(f"• Tempo: {ctx.bpm:g} BPM")
        if ctx.musical_key:
            lines.append(f"• Key: {ctx.musical_key}")

        if ctx.lyrics_text.strip():
            lines.extend(["", "Lyrics:", ctx.lyrics_text.strip()])

        if retention.notes:
            lines.extend(["", "Pacing Notes:", *(f"• {n}" for n in retention.notes)])

        lines.extend(["", "Production & Disclosure:"])
        if ctx.is_ai_generated:
            lines.append(
                "Created with AI-assisted music generation/mastering and visual tools. "
                "Verify YouTube Studio's altered or synthetic content setting before publishing."
            )
        else:
            lines.append(
                "Verify rights, remix clearances, and YouTube Studio disclosure settings before publishing."
            )

        return "\n".join(lines)

    def _build_tags(self, ctx: SeoInputContext) -> list[str]:
        genre = ctx.genre.strip().lower()
        mood = ctx.mood.strip().lower()
        use_case = ctx.use_case.strip().lower()
        lang = ctx.language.strip().lower()

        raw_candidates = [
            genre,
            f"{genre} music" if genre else "",
            f"{mood} {genre}".strip(),
            f"{use_case} music" if use_case else "",
            (
                f"{lang} {genre}".strip()
                if lang and lang != "english"
                else f"{genre} mix".strip()
            ),
            "ai music" if ctx.is_ai_generated else "music track",
            "remix" if ctx.is_remix else "original track",
            *self._suggest_search_keywords(ctx),
        ]

        tags: list[str] = []
        total_chars = 0
        for item in raw_candidates:
            cleaned = re.sub(r"\s+", " ", item).strip()
            if not cleaned or cleaned in tags:
                continue
            if len(tags) >= MAX_TAGS:
                break
            next_len = total_chars + len(cleaned) + (1 if tags else 0)
            if next_len > MAX_TAG_CHARS:
                break
            tags.append(cleaned)
            total_chars = next_len

        return tags

    def _score_package(
        self,
        ctx: SeoInputContext,
        retention: RetentionSignals,
        title: str,
        thumbnail_hook: str,
        description: str,
        tags: list[str],
    ) -> tuple[SeoCategoryBreakdown, list[SeoAuditFinding], int, bool]:
        findings: list[SeoAuditFinding] = []
        has_error = False

        # 1. Retention & pacing (max 40)
        ret_pts = 0
        if retention.leading_silence_sec <= DEFAULT_SILENCE_THRESHOLD_SEC:
            ret_pts += 20
        else:
            findings.append(
                SeoAuditFinding(
                    code="SLOW_INTRO",
                    severity="warning",
                    message=(
                        f"Leading silence is {retention.leading_silence_sec:.1f}s "
                        f"(> {DEFAULT_SILENCE_THRESHOLD_SEC:.1f}s); early drop-off can hurt retention."
                    ),
                )
            )

        if retention.energy_matches_vibe:
            ret_pts += 12
        else:
            findings.append(
                SeoAuditFinding(
                    code="VIBE_MISMATCH",
                    severity="warning",
                    message="Audio energy profile may not match the selected mood/vibe.",
                )
            )

        if retention.has_clean_outro and (
            ctx.duration_sec <= 0 or ctx.duration_sec >= 20
        ):
            ret_pts += 8
        elif ctx.duration_sec > 0 and ctx.duration_sec < 20:
            findings.append(
                SeoAuditFinding(
                    code="SHORT_DURATION",
                    severity="info",
                    message=f"Track duration is {ctx.duration_sec:.1f}s; consider whether Shorts formatting fits better.",
                )
            )

        # 2. Title & thumbnail synergy (max 30)
        title_pts = 0
        title_len = len(title)
        if title_len == 0:
            has_error = True
            findings.append(
                SeoAuditFinding(
                    code="EMPTY_TITLE",
                    severity="error",
                    message="YouTube title is empty.",
                )
            )
        elif title_len > MAX_TITLE_LEN:
            has_error = True
            findings.append(
                SeoAuditFinding(
                    code="TITLE_TOO_LONG",
                    severity="error",
                    message=f"Title exceeds {MAX_TITLE_LEN} chars ({title_len}).",
                )
            )
        elif IDEAL_TITLE_MIN <= title_len <= IDEAL_TITLE_MAX:
            title_pts += 18
        else:
            title_pts += 10
            findings.append(
                SeoAuditFinding(
                    code="TITLE_LEN",
                    severity="info",
                    message=f"Title length is {title_len} chars; {IDEAL_TITLE_MIN}-{IDEAL_TITLE_MAX} chars fits mobile cleanly.",
                )
            )

        if (
            ctx.genre.lower() in title.lower()
            and thumbnail_hook.lower() not in title.lower()
        ):
            title_pts += 12
        else:
            findings.append(
                SeoAuditFinding(
                    code="THUMBNAIL_SYNERGY",
                    severity="info",
                    message="Ensure title states genre clearly and thumbnail text adds complementary contrast.",
                )
            )

        # 3. Description & intent (max 15)
        desc_pts = 0
        first_line = description.splitlines()[0] if description else ""
        if len(first_line) >= 50:
            desc_pts += 9
        else:
            findings.append(
                SeoAuditFinding(
                    code="SHORT_HOOK",
                    severity="warning",
                    message="Opening description line is short; strengthen above-the-fold context.",
                )
            )

        if not ctx.is_ai_generated or (
            "ai" in description.lower() or "synthetic" in description.lower()
        ):
            desc_pts += 6
        else:
            findings.append(
                SeoAuditFinding(
                    code="AI_DISCLOSURE",
                    severity="warning",
                    message="Include clear AI/synthetic disclosure and verify YouTube Studio settings.",
                )
            )

        # 4. Tags & hygiene (max 15)
        tag_pts = 0
        tag_chars = sum(len(t) for t in tags) + max(0, len(tags) - 1)
        if tag_chars > 500:
            has_error = True
            findings.append(
                SeoAuditFinding(
                    code="TAGS_OVER_LIMIT",
                    severity="error",
                    message=f"Tags exceed 500-char YouTube limit ({tag_chars} chars).",
                )
            )
        elif 3 <= len(tags) <= MAX_TAGS and tag_chars <= MAX_TAG_CHARS:
            tag_pts += 15
        else:
            tag_pts += 8
            findings.append(
                SeoAuditFinding(
                    code="TAG_COUNT",
                    severity="info",
                    message=f"Tag set has {len(tags)} tags ({tag_chars} chars); aim for 5-15 focused tags.",
                )
            )

        breakdown = SeoCategoryBreakdown(
            retention_pacing=ret_pts,
            title_thumbnail=title_pts,
            description_intent=desc_pts,
            tags_hygiene=tag_pts,
        )
        total_score = max(0, min(100, ret_pts + title_pts + desc_pts + tag_pts))
        passed = not has_error and len(title) > 0
        return breakdown, findings, total_score, passed

    def _embed_audio_tags(
        self, ctx: SeoInputContext, title: str, tags: list[str]
    ) -> bool:
        try:
            from mutagen import File as MutagenFile  # type: ignore
        except ImportError:
            return False

        for candidate in (ctx.master_mp3_path, ctx.master_wav_path):
            if candidate is None:
                continue
            path = Path(candidate)
            if not path.exists():
                continue
            try:
                audio = MutagenFile(str(path), easy=True)
                if audio is None or audio.tags is None:
                    continue
                audio["title"] = [title]
                if tags:
                    audio["genre"] = [tags[0].title()]
                audio.save()
                return True
            except Exception:
                continue

        return False

    def _write_sidecars(
        self,
        output_dir: Path,
        track_name: str,
        ctx: SeoInputContext,
        retention: RetentionSignals,
        package: YouTubeSeoPackage,
    ) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        safe_stem = re.sub(r"[^\w\-]+", "_", track_name).strip("_") or "track"

        json_path = output_dir / f"{safe_stem}_youtube_seo.json"
        md_path = output_dir / f"{safe_stem}_youtube_seo.md"

        payload = {
            "track_name": ctx.track_name,
            "retention": asdict(retention),
            "seo": asdict(package),
        }
        json_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        finding_lines = (
            [
                f"- **[{f.severity.upper()}] `{f.code}`:** {f.message}"
                for f in package.findings
            ]
            if package.findings
            else ["- None"]
        )
        md_lines = [
            f"# YouTube SEO Report — {package.title}",
            f"- **Score:** {package.score}/100 | **Passed:** {package.passed} | **Embedded Audio Tags:** {package.embedded_audio_tags}",
            f"- **Thumbnail Hook:** `{package.thumbnail_hook}`",
            f"- **Altered/Synthetic Content Flag:** `{package.altered_or_synthetic_content}`",
            f"- **Tags:** {', '.join(package.tags)}",
            "",
            "## Score Breakdown",
            f"- Retention & Pacing: {package.breakdown.retention_pacing}/40",
            f"- Title & Thumbnail Synergy: {package.breakdown.title_thumbnail}/30",
            f"- Description & Intent: {package.breakdown.description_intent}/15",
            f"- Tags & Hygiene: {package.breakdown.tags_hygiene}/15",
            "",
            "## Description",
            "```text",
            package.description,
            "```",
            "",
            "## Findings",
            *finding_lines,
        ]
        md_path.write_text("\n".join(md_lines), encoding="utf-8")
