from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from studio.config.settings import VALID_VIDEO_MODES
from studio.orchestrator.category_blueprints import (
    build_script_template_from_steps,
    get_category_blueprint,
)
from studio.orchestrator.style_utils import get_valid_styles, normalize_style
from studio.models.agent_state import AudioMetrics, JudgeVerdict, TrackSpec, TrendBrief
from studio.orchestrator.evaluators import LLMJudgeFn
from studio.services.trend_service import TrendResearchService


class LLMNotConfiguredError(RuntimeError):
    """Raised when an AI generation endpoint is called with no active LLM backend."""


def _extract_json(raw: str) -> Dict[str, Any]:
    text = re.sub(r"<think>.*?</think>", "", str(raw or ""), flags=re.DOTALL).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError(f"LLM did not return a JSON object: {text[:240]!r}")
        parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object from LLM, got {type(parsed).__name__}")
    return parsed


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug[:48] or "mfx_track"


def _parse_int(val: Any, default: int, lo: int, hi: int) -> int:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num = int(round(val))
    else:
        m = re.search(r"-?\d+", str(val or ""))
        num = int(m.group(0)) if m else default
    return max(lo, min(hi, num))


def _parse_float(val: Any, default: float, lo: float, hi: float) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num = float(val)
    else:
        m = re.search(r"-?\d+(?:\.\d+)?", str(val or ""))
        num = float(m.group(0)) if m else default
    return max(lo, min(hi, num))


def _normalize_spec_data(
    raw_spec: Dict[str, Any],
    mode: str,
    mood: str,
    brief: TrendBrief,
) -> Dict[str, Any]:
    """Coerces slightly messy LLM JSON fields into valid TrackSpec types without losing creative content."""
    low_bpm, high_bpm = brief.target_bpm_range
    default_bpm = int(round((low_bpm + high_bpm) / 2))

    raw_lang = str(raw_spec.get("lang") or "en").strip().lower()
    lang = "hi" if any(k in raw_lang for k in ("hi", "hindi", "hinglish", "sanskrit", "bhojpuri")) else "en"

    raw_vtype = str(raw_spec.get("voice_type") or "male").strip().lower()
    if any(k in raw_vtype for k in ("duet", "choir", "group", "chorus", "both")):
        voice_type = "duet"
    elif "female" in raw_vtype or "woman" in raw_vtype:
        voice_type = "female"
    else:
        voice_type = "male"

    raw_lyrics = raw_spec.get("lyrics_text") or raw_spec.get("lyrics") or ""
    if isinstance(raw_lyrics, list):
        lyrics_text = "\n".join(str(line) for line in raw_lyrics).strip()
    else:
        lyrics_text = str(raw_lyrics).strip()
    if lyrics_text:
        lyrics_text += "\n"

    raw_video = str(raw_spec.get("video_mode") or "psy_vortex").strip()
    video_mode = raw_video if raw_video in VALID_VIDEO_MODES else "psy_vortex"

    title = str(raw_spec.get("title") or "").strip()
    slug = _slugify(str(raw_spec.get("slug") or title or mood))
    if not title:
        title = " ".join(w.capitalize() for w in slug.split("_")[:5]) or "Momentum Track"

    raw_style = str(raw_spec.get("style") or "").strip() or (
        brief.dominant_subgenres[0] if brief.dominant_subgenres else "shamanic_psy_mantra"
    )
    resolved_mode = "remix" if str(raw_spec.get("mode") or mode).lower() == "remix" else "create"
    style, extra_style_notes = normalize_style(raw_style, mode=resolved_mode)
    key = str(raw_spec.get("key") or "Eb minor").strip() or "Eb minor"

    return {
        "mode": "remix" if str(raw_spec.get("mode") or mode).lower() == "remix" else "create",
        "slug": slug,
        "title": title,
        "artist": str(raw_spec.get("artist") or "Momentum").strip() or "Momentum",
        "album": str(raw_spec.get("album") or "MFX Releases").strip() or "MFX Releases",
        "style": style,
        "bpm": _parse_int(raw_spec.get("bpm"), default_bpm, 60, 220),
        "key": key,
        "duration": _parse_int(raw_spec.get("duration"), 135, 30, 300),
        "steps": _parse_int(raw_spec.get("steps"), 20, 5, 100),
        "target_lufs": _parse_float(raw_spec.get("target_lufs"), -8.0, -24.0, -5.0),
        "bitrate": str(raw_spec.get("bitrate") or "320k").strip() or "320k",
        "lang": lang,
        "voice_type": voice_type,
        "voice": str(raw_spec.get("voice") or "").strip(),
        "prompt": (
            f"{str(raw_spec.get('prompt') or '').strip()}, {extra_style_notes}".strip(" ,")
            if extra_style_notes and extra_style_notes.lower() not in str(raw_spec.get("prompt") or "").lower()
            else str(raw_spec.get("prompt") or "").strip()
        ),
        "lyrics_text": lyrics_text,
        "input_audio_path": raw_spec.get("input_audio_path"),
        "cover_path": raw_spec.get("cover_path"),
        "video_mode": video_mode,
        "vertical": bool(raw_spec.get("vertical", False)),
        "fps": _parse_int(raw_spec.get("fps"), 30, 15, 60),
    }


def _require_llm(llm_fn: Optional[LLMJudgeFn]) -> LLMJudgeFn:
    if llm_fn is None:
        raise LLMNotConfiguredError(
            "No AI model is connected. Either set GEMINI_API_KEY in your shell/.env "
            "(uses gemini-3.8-flash) or start local Ollama (`ollama serve` + `ollama pull qwen3.5:4b`)."
        )
    return llm_fn


def suggest_lyrics(
    mood: str,
    bpm: int = 148,
    style: str = "shamanic_psy_mantra",
    lang: str = "en",
    voice_type: str = "male",
    instruction: str = "",
    current_lyrics: str = "",
    llm_fn: Optional[LLMJudgeFn] = None,
) -> Dict[str, Any]:
    """Generates fresh, original ACE-Step 1.5 structured lyrics via the configured LLM."""
    caller = _require_llm(llm_fn)

    system_prompt = (
        "You are an elite electronic & Indian fusion lyricist writing original ACE-Step 1.5 lyrics. "
        "Rules:\n"
        "1. Write completely original lyrics tailored to the user's exact mood, style, language, and instruction.\n"
        "2. Put a blank line before every [Section] header ([Intro], [Verse 1], [Pre-Chorus], [Build-up 1], [Drop 1], [Breakdown], [Drop 2], [Outro]).\n"
        "3. Put [Instrumental] inside pure instrumental intro/drop/outro blocks.\n"
        "4. Use parentheses (...) for layered backing vocals or crowd chants.\n"
        "5. Match syllable pacing to BPM: for BPM >= 140, keep lines punchy (4-8 syllables) for tight rhythmic lock.\n"
        "6. Never copy copyrighted songs.\n"
        "Return strict JSON with keys: lyrics_text (str), voice_suggestion (str), "
        "hook_options (list[str] of 3 original hook/chant lines)."
    )
    payload = json.dumps(
        {
            "mood": mood,
            "bpm": bpm,
            "style": style,
            "lang": lang,
            "voice_type": voice_type,
            "instruction": instruction,
            "current_lyrics": current_lyrics,
        },
        ensure_ascii=False,
    )

    raw = caller(system_prompt, payload)
    parsed = _extract_json(raw)
    raw_lyrics = parsed.get("lyrics_text") or parsed.get("lyrics") or ""
    if isinstance(raw_lyrics, list):
        lyrics_text = "\n".join(str(x) for x in raw_lyrics).strip()
    else:
        lyrics_text = str(raw_lyrics).strip()
    if not lyrics_text:
        raise RuntimeError("LLM returned empty lyrics_text.")

    return {
        "source": "llm",
        "lyrics_text": lyrics_text + "\n",
        "voice_suggestion": str(parsed.get("voice_suggestion", "")).strip(),
        "hook_options": [str(h).strip() for h in parsed.get("hook_options", []) if str(h).strip()][:3],
    }


def suggest_spec_from_mood(
    mood: str,
    mode: str = "create",
    reference_query: Optional[str] = None,
    current_overrides: Optional[Dict[str, Any]] = None,
    category: Optional[str] = None,
    trend_service: Optional[TrendResearchService] = None,
    llm_fn: Optional[LLMJudgeFn] = None,
) -> Dict[str, Any]:
    """Uses the LLM + TrendBrief to generate all TrackSpec fields and original lyrics from scratch."""
    caller = _require_llm(llm_fn)
    svc = trend_service or TrendResearchService(llm_fn=caller)
    brief: TrendBrief = svc.research(reference_query or mood)

    system_prompt = (
        "You are an ACE-Step 1.5 music producer and songwriter. From the user's mood, TrendBrief, "
        "and any explicit user overrides, produce a cohesive, original TrackSpec + lyrics.\n"
        "Rules:\n"
        "1. Separate musical arrangement/mix (--prompt) from vocal delivery (--voice); never duplicate voice inside prompt.\n"
        "2. Use positive production descriptors only (avoid negative phrases like 'no slow' or 'no ambient').\n"
        "3. Keep BPM inside prompt aligned with numeric bpm.\n"
        "4. lang MUST be 'en' or 'hi'; voice_type MUST be 'male', 'female', or 'duet'.\n"
        "5. Write original ACE-Step lyrics in lyrics_text with blank lines before every [Section] header "
        "and [Instrumental] in pure drop/intro/outro sections.\n"
        "Return strict JSON with keys:\n"
        "  spec: {mode, slug, title, style, bpm, key, duration, steps, target_lufs, bitrate, lang, voice_type, voice, prompt, lyrics_text, video_mode, vertical, fps}\n"
        "  hook_options: list of 3 original short hook/chant variations."
    )
    blueprint = get_category_blueprint(category=category, intent=mood, style=(current_overrides or {}).get("style", ""))
    payload = json.dumps(
        {
            "mood": mood,
            "mode": mode,
            "category_blueprint": {
                "id": blueprint["id"],
                "label": blueprint["label"],
                "default_style": blueprint["default_style"],
                "bpm_range": blueprint["bpm_range"],
                "target_lufs": blueprint["target_lufs"],
                "sound_palette": blueprint["sound_palette"],
                "voice_cue": blueprint["voice_cue"],
                "avoid_cues": blueprint["avoid_cues"],
            },
            "valid_styles": list(get_valid_styles(mode=mode)),
            "trend_brief": brief.model_dump(),
            "user_overrides": current_overrides or {},
        },
        ensure_ascii=False,
    )

    raw = caller(system_prompt, payload)
    parsed = _extract_json(raw)
    raw_spec = dict(parsed.get("spec") if isinstance(parsed.get("spec"), dict) else parsed)

    normalized = _normalize_spec_data(raw_spec, mode=mode, mood=mood, brief=brief)

    if current_overrides:
        clean_overrides = {
            k: v
            for k, v in current_overrides.items()
            if v is not None and (not isinstance(v, str) or v.strip() != "")
        }
        normalized.update(clean_overrides)

    validated = TrackSpec(**normalized).model_dump()
    hooks = [str(h).strip() for h in parsed.get("hook_options", []) if str(h).strip()][:3]

    return {
        "source": "llm",
        "spec": validated,
        "trend_brief": brief.model_dump(),
        "hook_options": hooks,
    }


ALLOWED_SPEC_PATCH_KEYS = {
    "title",
    "style",
    "bpm",
    "key",
    "duration",
    "steps",
    "target_lufs",
    "lang",
    "voice_type",
    "video_mode",
    "voice",
    "prompt",
    "lyrics_text",
}


_PAUSE_PHRASE_RE = re.compile(
    r",?\s*\b(?:abrupt\s+pre-drop\s+pause|pre-drop\s+pause|dramatic\s+pause|silent\s+pause|long\s+pause|extended\s+silence)\b",
    flags=re.IGNORECASE,
)

_BPM_CLAUSE_RE = re.compile(r"^\d{2,3}\s*bpm$", flags=re.IGNORECASE)
_KEY_CLAUSE_RE = re.compile(r"^[A-G](?:#|b)?\s+(?:major|minor)$", flags=re.IGNORECASE)
_META_ACTION_RE = re.compile(
    r"^(?:eliminate|fix|correct|update|remove|reduce|increase|adjust|push|tune|make)\s+",
    flags=re.IGNORECASE,
)
_RELAX_CONFLICT_RE = re.compile(
    r"\b(?:hardstyle|distorted|reverse bass|gated kick|aggressive|phonk|rave|stadium festival|snare rolls?|club master|gym|workout)\b",
    flags=re.IGNORECASE,
)


def _rewrite_prompt_no_dead_air(prompt: str) -> str:
    cleaned = _PAUSE_PHRASE_RE.sub("", prompt or "")
    cleaned = re.sub(r"\s*,\s*,+", ", ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,")
    addition = "continuous non-stop energy, tight gapless transitions"
    if addition not in cleaned.lower():
        cleaned = f"{cleaned}, {addition}" if cleaned else addition
    return cleaned


def _split_prompt_clauses(prompt: str) -> List[str]:
    return [c.strip(" .") for c in re.split(r"[,;|]+", str(prompt or "")) if c.strip(" .")]


def _format_lyrics_value(val: Any) -> str:
    """Coerces string, list, or {section: text} dict lyrics into clean ACE-Step text."""
    if isinstance(val, dict):
        blocks: List[str] = []
        for sec, body in val.items():
            sec_str = str(sec).strip()
            if not sec_str.startswith("["):
                sec_str = f"[{sec_str}]"
            body_str = "\n".join(str(x) for x in body) if isinstance(body, list) else str(body or "")
            blocks.append(f"{sec_str}\n{body_str.strip()}".strip())
        return "\n\n".join(b for b in blocks if b).strip() + "\n"
    if isinstance(val, list):
        return "\n".join(str(x) for x in val).strip() + "\n"
    cleaned = str(val or "").strip()
    return (cleaned + "\n") if cleaned else ""


def _merge_prompt_amendment(
    base_prompt: str,
    incoming_prompt: str,
    *,
    remove_phrases: Optional[List[str]] = None,
    strip_pauses: bool = False,
    target_bpm: Optional[int] = None,
    target_key: Optional[str] = None,
    relax_mode: bool = False,
) -> str:
    """
    Amends base_prompt with incoming_prompt clauses instead of wiping existing details:
    - Removes pause/corrupt/explicitly removed clauses
    - Updates BPM and Key clauses in-place if changed
    - Filters out meta-instruction labels (e.g. 'Eliminate silence gaps...')
    - Deduplicates and appends new musical descriptors cleanly
    """
    base_clauses = _split_prompt_clauses(base_prompt)
    inc_clauses = _split_prompt_clauses(incoming_prompt)
    remove_lower = [r.strip().lower() for r in (remove_phrases or []) if str(r).strip()]

    # Extract BPM / Key overrides from incoming_prompt if present
    inc_bpm = next((c for c in inc_clauses if _BPM_CLAUSE_RE.match(c)), None)
    inc_key = next((c for c in inc_clauses if _KEY_CLAUSE_RE.match(c)), None)
    effective_bpm = f"{target_bpm} BPM" if target_bpm else inc_bpm
    effective_key = target_key or inc_key

    merged: List[str] = []
    seen: set[str] = set()

    def _is_blocked(clause: str) -> bool:
        low = clause.lower()
        if strip_pauses and _PAUSE_PHRASE_RE.search(clause):
            return True
        if relax_mode and _RELAX_CONFLICT_RE.search(clause):
            return True
        if any(rem in low for rem in remove_lower):
            return True
        return False

    for clause in base_clauses:
        if _is_blocked(clause):
            continue
        if effective_bpm and _BPM_CLAUSE_RE.match(clause):
            clause = effective_bpm
        elif effective_key and _KEY_CLAUSE_RE.match(clause):
            clause = effective_key
        key_norm = re.sub(r"\s+", " ", clause.lower())
        if key_norm not in seen:
            seen.add(key_norm)
            merged.append(clause)

    for clause in inc_clauses:
        # Ignore meta-command sentences accidentally emitted as prompt text
        if _META_ACTION_RE.match(clause) and len(clause.split()) >= 3:
            continue
        if _is_blocked(clause):
            continue
        if _BPM_CLAUSE_RE.match(clause) and any(_BPM_CLAUSE_RE.match(m) for m in merged):
            continue
        if _KEY_CLAUSE_RE.match(clause) and any(_KEY_CLAUSE_RE.match(m) for m in merged):
            continue
        key_norm = re.sub(r"\s+", " ", clause.lower())
        if key_norm not in seen:
            seen.add(key_norm)
            merged.append(clause)

    if effective_bpm and not any(_BPM_CLAUSE_RE.match(m) for m in merged):
        merged.insert(min(1, len(merged)), effective_bpm)
    if effective_key and not any(_KEY_CLAUSE_RE.match(m) for m in merged):
        merged.insert(min(2, len(merged)), effective_key)

    return ", ".join(merged).strip(" ,")


def _sanitize_suggestion_patch(raw_patch: Any, spec: TrackSpec, label: str = "", reason: str = "") -> Dict[str, Any]:
    """Filters LLM suggestion patches to valid TrackSpec edits and amends prompt instead of wiping it."""
    alias_map = {
        "lufs": "target_lufs",
        "loudness": "target_lufs",
        "target_loudness": "target_lufs",
        "lyrics": "lyrics_text",
        "script": "lyrics_text",
        "script_text": "lyrics_text",
        "script_template": "lyrics_text",
        "lyrics_script": "lyrics_text",
        "vocal_lyrics": "lyrics_text",
        "music_prompt": "prompt",
        "prompt_update": "prompt",
        "voice_prompt": "voice",
        "tempo": "bpm",
    }
    patch: Dict[str, Any] = {}
    pending_style_notes: List[str] = []
    prompt_additions: List[str] = []
    prompt_removals: List[str] = []
    raw_incoming_prompt: Optional[str] = None

    if isinstance(raw_patch, dict):
        for raw_k, v in raw_patch.items():
            if v is None:
                continue
            raw_k_low = str(raw_k).strip().lower()
            if raw_k_low in {"prompt_add", "prompt_append", "add_prompt"}:
                if isinstance(v, list):
                    prompt_additions.extend(str(x).strip() for x in v if str(x).strip())
                elif str(v).strip():
                    prompt_additions.append(str(v).strip())
                continue
            if raw_k_low in {"prompt_remove", "remove_prompt"}:
                if isinstance(v, list):
                    prompt_removals.extend(str(x).strip() for x in v if str(x).strip())
                elif str(v).strip():
                    prompt_removals.append(str(v).strip())
                continue

            k = alias_map.get(raw_k_low, str(raw_k).strip())
            if k not in ALLOWED_SPEC_PATCH_KEYS:
                continue

            if k == "bpm":
                val = _parse_int(v, spec.bpm, 60, 220)
                if val != spec.bpm:
                    patch["bpm"] = val
            elif k == "duration":
                val = _parse_int(v, spec.duration, 30, 300)
                if val != spec.duration:
                    patch["duration"] = val
            elif k == "steps":
                val = _parse_int(v, spec.steps, 5, 100)
                if val != spec.steps:
                    patch["steps"] = val
            elif k == "target_lufs":
                val = round(_parse_float(v, spec.target_lufs, -24.0, -5.0), 2)
                if abs(val - spec.target_lufs) >= 0.1:
                    patch["target_lufs"] = val
            elif k == "video_mode":
                sv = str(v).strip()
                if sv in VALID_VIDEO_MODES and sv != spec.video_mode:
                    patch["video_mode"] = sv
            elif k == "lang":
                sv = str(v).strip().lower()
                if sv in {"en", "hi"} and sv != spec.lang:
                    patch["lang"] = sv
            elif k == "voice_type":
                sv = str(v).strip().lower()
                if sv in {"male", "female", "duet"} and sv != spec.voice_type:
                    patch["voice_type"] = sv
            elif k == "style":
                clean_style, extra_notes = normalize_style(str(v), mode=spec.mode, default=spec.style)
                if clean_style != spec.style:
                    patch["style"] = clean_style
                if extra_notes:
                    pending_style_notes.append(extra_notes)
            elif k == "prompt":
                sv = str(v).strip()
                if sv:
                    raw_incoming_prompt = sv
            elif k == "lyrics_text":
                sv = _format_lyrics_value(v)
                if sv.strip() and sv.strip() != (spec.lyrics_text or "").strip():
                    patch["lyrics_text"] = sv
            else:
                sv = str(v).strip()
                if sv and sv != str(getattr(spec, k, "") or "").strip():
                    patch[k] = sv

    combined_text = f"{label} {reason}".lower()
    strip_pauses = any(tok in combined_text for tok in ("dead-air", "dead air", "silence", "gap", "transition"))
    is_relax_pivot = patch.get("style") == "relaxing_ambient" or (
        "relax" in combined_text and spec.style != "relaxing_ambient"
    )

    # Combine incoming prompt + explicit additions + stripped style EQ notes as an AMENDMENT
    all_prompt_additions = [
        *( [raw_incoming_prompt] if raw_incoming_prompt else [] ),
        *prompt_additions,
        *pending_style_notes,
    ]
    if strip_pauses:
        all_prompt_additions.append("continuous non-stop energy, tight gapless transitions")

    if all_prompt_additions or prompt_removals or strip_pauses or "bpm" in patch or "key" in patch:
        amended = _merge_prompt_amendment(
            spec.prompt or "",
            ", ".join(all_prompt_additions),
            remove_phrases=prompt_removals,
            strip_pauses=strip_pauses,
            target_bpm=patch.get("bpm"),
            target_key=patch.get("key"),
            relax_mode=is_relax_pivot,
        )
        if amended and amended != (spec.prompt or "").strip():
            patch["prompt"] = amended

    # Ensure loudness / LUFS / RMS suggestions always produce a concrete target_lufs + prompt amendment
    if any(tok in combined_text for tok in ("lufs", "loudness", "rms")) and "target_lufs" not in patch:
        matches = [float(m) for m in re.findall(r"-\d+(?:\.\d+)?", combined_text)]
        hotter = [val for val in matches if -10.5 <= val <= -6.0]
        target = hotter[0] if hotter else max(-7.0, round(spec.target_lufs + 1.0, 1))
        target = round(max(-24.0, min(-5.0, target)), 2)
        if abs(target - spec.target_lufs) < 0.1:
            target = round(min(-6.5, spec.target_lufs + 0.5), 2)
        patch["target_lufs"] = target
        amended_loud = _merge_prompt_amendment(
            patch.get("prompt", spec.prompt or ""),
            "dense high-energy drops, tight club limiting",
            strip_pauses=strip_pauses,
            relax_mode=is_relax_pivot,
        )
        if amended_loud and amended_loud != (spec.prompt or "").strip():
            patch["prompt"] = amended_loud

    return patch


def build_post_render_suggestions(
    spec: TrackSpec,
    metrics: Optional[AudioMetrics],
    verdict: JudgeVerdict,
    llm_fn: Optional[LLMJudgeFn] = None,
) -> List[Dict[str, Any]]:
    """
    Produces 3-4 clickable Post-Approval suggestions with strictly filtered TrackSpec patches.
    """
    if llm_fn is not None and metrics is not None:
        system_prompt = (
            "You are a mastering and arrangement producer giving 3-4 actionable post-render suggestions "
            "for a human producer auditioning a freshly rendered track. "
            "Each item's 'patch' MUST only use valid TrackSpec keys from: "
            "title, style, bpm, key, duration, steps, target_lufs, lang, voice_type, video_mode, voice, prompt, lyrics_text. "
            "target_lufs must be a float between -24.0 and -5.0. style MUST be a single exact preset key from " + ", ".join(get_valid_styles()) + " (NEVER put EQ or mastering notes inside style; put those in prompt). "
            "Return strict JSON:\n"
            '{"suggestions": [{"id": str, "label": str, "reason": str, '
            '"recommended_action": "approve" | "rerender", "patch": {valid TrackSpec fields}}]}.'
        )
        raw = llm_fn(
            system_prompt,
            json.dumps(
                {
                    "spec": spec.model_dump(),
                    "metrics": metrics.model_dump(),
                    "verdict": verdict.model_dump(),
                },
                ensure_ascii=False,
            ),
        )
        parsed = _extract_json(raw)
        items = parsed.get("suggestions") or []
        if isinstance(items, list) and items:
            sanitized: List[Dict[str, Any]] = []
            for idx, item in enumerate(items[:4]):
                if not isinstance(item, dict):
                    continue
                label = str(item.get("label") or f"Suggestion {idx + 1}").strip()
                reason = str(item.get("reason") or "").strip()
                action = str(item.get("recommended_action") or "rerender").strip().lower()
                if action not in {"approve", "rerender"}:
                    action = "rerender"
                patch = _sanitize_suggestion_patch(item.get("patch"), spec, label=label, reason=reason)
                sanitized.append(
                    {
                        "id": str(item.get("id") or f"sugg_{idx + 1}"),
                        "label": label,
                        "reason": reason,
                        "recommended_action": action,
                        "patch": patch,
                    }
                )
            if sanitized:
                return sanitized

    suggestions: List[Dict[str, Any]] = []
    if verdict.passed:
        suggestions.append(
            {
                "id": "finalize_master",
                "label": "Approve Master & Render Video + SEO",
                "reason": f"Post-Judge passed ({verdict.score}/10). Lock this take and render {spec.video_mode} video + SEO.",
                "recommended_action": "approve",
                "patch": {},
            }
        )
    if metrics and metrics.sub_bass_ratio < 0.22:
        suggestions.append(
            {
                "id": "boost_sub_kick",
                "label": "Boost Sub-Bass & Kick Punch (Re-Render)",
                "reason": f"Measured sub_bass_ratio={metrics.sub_bass_ratio:.2f}. Reinforce low-end weight and hit -7.5 LUFS.",
                "recommended_action": "rerender",
                "patch": {
                    "target_lufs": -7.5,
                    "prompt": f"{spec.prompt}, heavier rolling sub bass, aggressive punchy kick transient",
                },
            }
        )
    if metrics and (metrics.onset_density_per_sec < 2.6 or metrics.bpm_delta > 4.0):
        suggestions.append(
            {
                "id": "tighten_pace",
                "label": "Tighten Rhythmic Cadence & Speed (Re-Render)",
                "reason": f"Measured {metrics.detected_bpm} BPM (target {spec.bpm}) and {metrics.onset_density_per_sec}/s onsets.",
                "recommended_action": "rerender",
                "patch": {
                    "prompt": f"{spec.prompt}, crisp rapid 16th-note percussion transients",
                },
            }
        )
    if not verdict.passed:
        suggestions.append(
            {
                "id": "override_finalize",
                "label": "Keep This Take Anyway & Finalize",
                "reason": "Human ear overrides judge score—proceed to visualizer MP4 & SEO kit.",
                "recommended_action": "approve",
                "patch": {},
            }
        )
    return suggestions[:4]


def _build_deterministic_judge_fixes(
    spec: TrackSpec,
    blueprint: Dict[str, Any],
    all_issues: List[str],
    metrics: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Synthesizes concrete TrackSpec fix cards from category blueprint + judge issues."""
    fixes: List[Dict[str, Any]] = []
    cat_label = blueprint["label"]
    lo_bpm, hi_bpm = blueprint["bpm_range"]

    # 1. Category Sound Alignment Patch (always makes the sound relatable to requested category)
    align_patch: Dict[str, Any] = {}
    allowed_styles = {blueprint["default_style"], *blueprint["alt_styles"]}
    if spec.style not in allowed_styles:
        align_patch["style"] = blueprint["default_style"]
    if not (lo_bpm <= spec.bpm <= hi_bpm):
        align_patch["bpm"] = blueprint["default_bpm"]
    if abs(spec.target_lufs - blueprint["target_lufs"]) >= 1.5:
        align_patch["target_lufs"] = blueprint["target_lufs"]
    if spec.video_mode != blueprint["recommended_video_mode"]:
        align_patch["video_mode"] = blueprint["recommended_video_mode"]

    cleaned_prompt = _rewrite_prompt_no_dead_air(spec.prompt) if blueprint["id"] == "gym" else (spec.prompt or "").strip()
    target_bpm = align_patch.get("bpm", spec.bpm)
    align_patch["prompt"] = (
        f"{blueprint['sound_palette']}, {target_bpm} BPM, {spec.key}"
        if not cleaned_prompt
        else f"{cleaned_prompt}, {blueprint['sound_palette']}"
    )
    align_patch["voice"] = blueprint["voice_cue"]
    fixes.append(
        {
            "id": f"align_{blueprint['id']}",
            "label": f"Align Sound & Mix to {cat_label}",
            "reason": (
                f"Tunes style ({align_patch.get('style', spec.style)}), tempo ({target_bpm} BPM), "
                f"loudness ({align_patch.get('target_lufs', spec.target_lufs)} LUFS), and sound palette to match {cat_label}."
            ),
            "recommended_action": "rerender",
            "patch": _sanitize_suggestion_patch(align_patch, spec),
        }
    )

    # 2. Issue-driven fix card (dead air, silence, sub-bass, negative phrases, onset density)
    issue_text = " ".join(all_issues).lower()
    if any(tok in issue_text for tok in ("dead-air", "dead air", "silence", "gap")):
        fixes.append(
            {
                "id": "fix_dead_air",
                "label": "Remove Dead-Air Gaps & Tighten Transitions",
                "reason": "Strips pause cues from prompt and enforces continuous gapless energy between sections.",
                "recommended_action": "rerender",
                "patch": {"prompt": _rewrite_prompt_no_dead_air(spec.prompt)},
            }
        )

    if any(tok in issue_text for tok in ("sub_bass", "low-end", "loudness", "lufs")):
        fixes.append(
            {
                "id": "fix_low_end_loudness",
                "label": f"Calibrate Loudness ({blueprint['target_lufs']} LUFS) & Low-End Weight",
                "reason": "Adjusts mastering target and reinforces clean sub-bass foundation.",
                "recommended_action": "rerender",
                "patch": _sanitize_suggestion_patch(
                    {
                        "target_lufs": blueprint["target_lufs"],
                        "prompt": f"{spec.prompt}, warm controlled sub bass, balanced loud master".strip(" ,"),
                    },
                    spec,
                ),
            }
        )

    # 3. Script & Section Structure Patch
    script_scaffold = build_script_template_from_steps(blueprint, title=spec.title)
    fixes.append(
        {
            "id": f"script_{blueprint['id']}",
            "label": f"Apply {cat_label} Arrangement & Script Blueprint",
            "reason": "Structures lyrics/sections cleanly for ACE-Step 1.5 with proper pacing and section transitions.",
            "recommended_action": "apply_editor",
            "patch": {"lyrics_text": script_scaffold},
        }
    )

    return fixes[:4]


def suggest_judge_fixes_and_build_plan(
    spec_dict: Dict[str, Any],
    user_intent: str = "",
    category: Optional[str] = None,
    pre_verdict: Optional[Dict[str, Any]] = None,
    post_verdict: Optional[Dict[str, Any]] = None,
    audio_metrics: Optional[Dict[str, Any]] = None,
    llm_fn: Optional[LLMJudgeFn] = None,
) -> Dict[str, Any]:
    """
    Generates category-relatable AI fixes for Pre-Render & Post-Render Judge issues plus
    a concrete step-by-step script & music build roadmap (e.g., gym, relax, focus, spiritual_mantra).
    """
    mode = "remix" if str(spec_dict.get("mode") or "create").lower() == "remix" else "create"
    blueprint = get_category_blueprint(
        category=category,
        intent=user_intent or str(spec_dict.get("title") or ""),
        style=str(spec_dict.get("style") or ""),
    )

    # Ensure we have a valid TrackSpec even on partially drafted runs
    clean_style, extra_notes = normalize_style(
        spec_dict.get("style") or blueprint["default_style"],
        mode=mode,
        default=blueprint["default_style"],
    )
    prompt_text = str(spec_dict.get("prompt") or "").strip()
    if extra_notes and extra_notes.lower() not in prompt_text.lower():
        prompt_text = f"{prompt_text}, {extra_notes}".strip(" ,")

    safe_spec_data = {
        "mode": mode,
        "slug": _slugify(str(spec_dict.get("slug") or spec_dict.get("title") or user_intent or "mfx_track")),
        "title": str(spec_dict.get("title") or user_intent or blueprint["label"]).strip()[:80],
        "style": clean_style,
        "bpm": _parse_int(spec_dict.get("bpm"), blueprint["default_bpm"], 60, 220),
        "key": str(spec_dict.get("key") or blueprint["default_key"]).strip() or blueprint["default_key"],
        "duration": _parse_int(spec_dict.get("duration"), 135, 30, 300),
        "steps": _parse_int(spec_dict.get("steps"), 20, 5, 100),
        "target_lufs": _parse_float(spec_dict.get("target_lufs"), -8.0, -24.0, -5.0),
        "lang": "hi" if str(spec_dict.get("lang") or "en").lower() == "hi" else "en",
        "voice_type": (
            str(spec_dict.get("voice_type")).lower()
            if str(spec_dict.get("voice_type") or "").lower() in {"male", "female", "duet"}
            else blueprint["voice_type"]
        ),
        "voice": str(spec_dict.get("voice") or "").strip(),
        "prompt": prompt_text,
        "lyrics_text": str(spec_dict.get("lyrics_text") or ""),
        "video_mode": (
            str(spec_dict.get("video_mode"))
            if str(spec_dict.get("video_mode") or "") in VALID_VIDEO_MODES
            else blueprint["recommended_video_mode"]
        ),
    }
    spec = TrackSpec(**safe_spec_data)
    all_issues = [
        *(pre_verdict.get("issues") or [] if isinstance(pre_verdict, dict) else []),
        *(post_verdict.get("issues") or [] if isinstance(post_verdict, dict) else []),
    ]

    if llm_fn is not None:
        valid_styles_str = ", ".join(get_valid_styles(mode=mode))
        system_prompt = (
            "You are a senior music producer and sound designer fixing Pre-Render & Post-Render Judge issues "
            "and making a track deeply relatable to the requested category (e.g., gym, relax, focus, spiritual_mantra).\n"
            "Rules:\n"
            f"1. Every fix_suggestions[i].patch MUST ONLY contain valid TrackSpec keys from: "
            "title, style, bpm, key, duration, target_lufs, lang, voice_type, video_mode, voice, prompt, lyrics_text.\n"
            f"2. style MUST be one exact key from: {valid_styles_str} (NEVER put EQ notes in style; put them in prompt).\n"
            "3. Keep voice description in 'voice' and musical mix/instruments in 'prompt'. Use positive cues only.\n"
            "4. For prompt fixes, ALWAYS AMEND current_spec.prompt (preserve existing genre/instruments/BPM/key and only fix or append missing descriptors; NEVER replace prompt with an instruction sentence).\n"
            "5. Provide 5-6 ordered build_steps AND a complete ACE-Step 1.5 ready-to-sing suggested_lyrics string matching this category.\n"
            "Return strict JSON with keys:\n"
            "  relatability_summary (str),\n"
            "  suggested_lyrics (str - full structured [Intro]/[Verse]/[Drop] lyrics for this category),\n"
            "  build_steps (list of {step: int, section: str, goal: str, music_cue: str, script_cue: str}),\n"
            "  fix_suggestions (list of 2-4 {id: str, label: str, reason: str, recommended_action: 'apply_editor'|'rerender', patch: dict})."
        )
        user_payload = json.dumps(
            {
                "user_intent": user_intent,
                "category_blueprint": blueprint,
                "current_spec": spec.model_dump(),
                "pre_verdict": pre_verdict or {},
                "post_verdict": post_verdict or {},
                "audio_metrics": audio_metrics or {},
            },
            ensure_ascii=False,
        )
        try:
            parsed = _extract_json(llm_fn(system_prompt, user_payload))
            raw_fixes = parsed.get("fix_suggestions") or []
            sanitized_fixes: List[Dict[str, Any]] = []
            for idx, item in enumerate(raw_fixes[:4]):
                if not isinstance(item, dict):
                    continue
                label = str(item.get("label") or f"Fix {idx + 1}").strip()
                reason = str(item.get("reason") or "").strip()
                action = str(item.get("recommended_action") or "rerender").strip().lower()
                if action not in {"apply_editor", "rerender"}:
                    action = "rerender"
                patch = _sanitize_suggestion_patch(item.get("patch"), spec, label=label, reason=reason)
                if patch:
                    sanitized_fixes.append(
                        {
                            "id": str(item.get("id") or f"ai_fix_{idx + 1}"),
                            "label": label,
                            "reason": reason,
                            "recommended_action": action,
                            "patch": patch,
                        }
                    )

            raw_steps = parsed.get("build_steps") or []
            clean_steps: List[Dict[str, Any]] = []
            for idx, st in enumerate(raw_steps[:6]):
                if isinstance(st, dict) and st.get("section"):
                    clean_steps.append(
                        {
                            "step": int(st.get("step") or (idx + 1)),
                            "section": str(st.get("section")).strip(),
                            "goal": str(st.get("goal") or "").strip(),
                            "music_cue": str(st.get("music_cue") or "").strip(),
                            "script_cue": str(st.get("script_cue") or "").strip(),
                        }
                    )

            if sanitized_fixes:
                return {
                    "source": "llm",
                    "category": blueprint["id"],
                    "category_label": blueprint["label"],
                    "relatability_summary": str(parsed.get("relatability_summary") or "").strip()
                    or f"Tailored fixes and arrangement steps for {blueprint['label']}.",
                    "build_steps": clean_steps or blueprint["build_steps"],
                    "script_template": (
                        _format_lyrics_value(parsed.get("suggested_lyrics"))
                        if parsed.get("suggested_lyrics")
                        else build_script_template_from_steps(
                            blueprint, title=spec.title, custom_steps=clean_steps or None
                        )
                    ),
                    "fix_suggestions": sanitized_fixes,
                }
        except Exception:
            # Fall through to deterministic category blueprint so Judge fixes remain resilient
            pass

    return {
        "source": "category_blueprint",
        "category": blueprint["id"],
        "category_label": blueprint["label"],
        "relatability_summary": (
            f"Built from the {blueprint['label']} blueprint "
            f"({blueprint['default_style']}, {blueprint['bpm_range'][0]}–{blueprint['bpm_range'][1]} BPM, "
            f"{blueprint['target_lufs']} LUFS)."
        ),
        "build_steps": blueprint["build_steps"],
        "script_template": build_script_template_from_steps(blueprint, title=spec.title),
        "fix_suggestions": _build_deterministic_judge_fixes(spec, blueprint, all_issues, audio_metrics),
    }
