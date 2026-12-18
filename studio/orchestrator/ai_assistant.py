from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from studio.config.settings import VALID_VIDEO_MODES
from studio.helpers.ai_assistant_helpers import (
    build_deterministic_judge_fixes,
    format_lyrics_value,
    normalize_spec_data,
    parse_float,
    parse_int,
    require_llm,
    sanitize_suggestion_patch,
    slugify,
)
from studio.models.agent_state import AudioMetrics, JudgeVerdict, TrackSpec, TrendBrief
from studio.orchestrator.category_blueprints import (
    build_script_template_from_steps,
    get_category_blueprint,
)
from studio.orchestrator.quality_evaluators import LLMJudgeFn
from studio.orchestrator.style_normalizer import get_valid_styles, normalize_style
from studio.services.trend_research_service import TrendResearchService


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


def prepare_lyric_prompt(
    *,
    title: str,
    concept: str,
    style: str,
    style_label: str,
    bpm: int,
    lang: str,
    language_label: str,
    voice_type: str,
    section_plan: str,
    llm_fn: Optional[LLMJudgeFn] = None,
) -> str:
    """Turns track details into a concise, concept-specific songwriting brief."""
    caller = require_llm(llm_fn)
    system_prompt = (
        "You are a songwriting creative director. Turn the supplied track details into a concise, "
        "specific creative brief for a lyricist. Derive the point of view, emotional movement, imagery, "
        "and hook direction from the user's concept; do not introduce a conflicting story. "
        "Respect the requested language, vocal type, style, tempo, and section plan. "
        "Do not write lyrics, hooks, slogans, or sample lines. Never imitate a named artist or existing song. "
        'Return strict JSON: {"creative_brief": str}.'
    )
    payload = json.dumps(
        {
            "title": title,
            "concept": concept,
            "style": style,
            "style_label": style_label,
            "bpm": bpm,
            "language_code": lang,
            "language_label": language_label,
            "voice_type": voice_type,
            "section_plan": section_plan,
        },
        ensure_ascii=False,
    )

    parsed = _extract_json(caller(system_prompt, payload))
    brief = str(parsed.get("creative_brief") or "").strip()
    if not brief:
        raise RuntimeError("LLM returned an empty creative_brief.")
    return brief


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
    caller = require_llm(llm_fn)

    system_prompt = (
        "You are an elite electronic & Indian fusion lyricist writing original ACE-Step 1.5 lyrics. "
        "Rules:\n"
        "1. Write completely original lyrics tailored to the user's exact title, concept, style, language, and instruction.\n"
        "2. Make the writing feel lived-in: use a few concrete details, natural phrasing, and a clear emotional progression; "
        "avoid generic filler, stock inspirational lines, and forced metaphors.\n"
        "3. Write idiomatically in the requested language. Do not translate word-for-word, switch languages, or "
        "romanize unless the request asks for it.\n"
        "4. Make the hook memorable, easy to sing, and connected to the verses. Keep lines rhythmically natural at "
        "the requested BPM; vary line length instead of forcing a fixed syllable count or rhyme scheme.\n"
        "5. Follow the supplied section plan and put a blank line before every [Section] header. Use [Instrumental] "
        "inside sections explicitly intended to be instrumental.\n"
        "6. Use parentheses (...) only for purposeful backing vocals or crowd responses.\n"
        "7. Never copy copyrighted songs or imitate a specific artist.\n"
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
    caller = require_llm(llm_fn)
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
    blueprint = get_category_blueprint(
        category=category, intent=mood, style=(current_overrides or {}).get("style", "")
    )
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

    normalized = normalize_spec_data(raw_spec, mode=mode, mood=mood, brief=brief)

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
            "target_lufs must be a float between -24.0 and -5.0. style MUST be a single exact preset key from "
            + ", ".join(get_valid_styles())
            + " (NEVER put EQ or mastering notes inside style; put those in prompt). "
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
                patch = sanitize_suggestion_patch(item.get("patch"), spec, label=label, reason=reason)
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
        "slug": slugify(str(spec_dict.get("slug") or spec_dict.get("title") or user_intent or "mfx_track")),
        "title": str(spec_dict.get("title") or user_intent or blueprint["label"]).strip()[:80],
        "style": clean_style,
        "bpm": parse_int(spec_dict.get("bpm"), blueprint["default_bpm"], 60, 220),
        "key": str(spec_dict.get("key") or blueprint["default_key"]).strip() or blueprint["default_key"],
        "duration": parse_int(spec_dict.get("duration"), 135, 30, 300),
        "steps": parse_int(spec_dict.get("steps"), 20, 5, 100),
        "target_lufs": parse_float(spec_dict.get("target_lufs"), -8.0, -24.0, -5.0),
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
                patch = sanitize_suggestion_patch(item.get("patch"), spec, label=label, reason=reason)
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
                        format_lyrics_value(parsed.get("suggested_lyrics"))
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
        "fix_suggestions": build_deterministic_judge_fixes(spec, blueprint, all_issues, audio_metrics),
    }
