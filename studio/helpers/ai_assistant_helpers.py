"""Helper functions used by studio.orchestrator.ai_assistant."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from studio.config.settings import VALID_VIDEO_MODES
from studio.constants.ai_assistant_constants import (
    ALLOWED_SPEC_PATCH_KEYS,
    BPM_CLAUSE_RE,
    KEY_CLAUSE_RE,
    META_ACTION_RE,
    PAUSE_PHRASE_RE,
    RELAX_CONFLICT_RE,
)
from studio.models.agent_state import TrackSpec, TrendBrief
from studio.models.ai_assistant_models import LLMNotConfiguredError
from studio.orchestrator.category_blueprints import build_script_template_from_steps
from studio.orchestrator.quality_evaluators import LLMJudgeFn
from studio.orchestrator.style_normalizer import normalize_style


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug[:48] or "mfx_track"


def parse_int(val: Any, default: int, lo: int, hi: int) -> int:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num = int(round(val))
    else:
        m = re.search(r"-?\d+", str(val or ""))
        num = int(m.group(0)) if m else default
    return max(lo, min(hi, num))


def parse_float(val: Any, default: float, lo: float, hi: float) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num = float(val)
    else:
        m = re.search(r"-?\d+(?:\.\d+)?", str(val or ""))
        num = float(m.group(0)) if m else default
    return max(lo, min(hi, num))


def normalize_spec_data(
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
    slug = slugify(str(raw_spec.get("slug") or title or mood))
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
        "bpm": parse_int(raw_spec.get("bpm"), default_bpm, 60, 220),
        "key": key,
        "duration": parse_int(raw_spec.get("duration"), 135, 30, 300),
        "steps": parse_int(raw_spec.get("steps"), 20, 5, 100),
        "target_lufs": parse_float(raw_spec.get("target_lufs"), -8.0, -24.0, -5.0),
        "bitrate": str(raw_spec.get("bitrate") or "320k").strip() or "320k",
        "lang": lang,
        "voice_type": voice_type,
        "voice": str(raw_spec.get("voice") or "").strip(),
        "prompt": (
            f"{str(raw_spec.get('prompt') or '').strip()}, {extra_style_notes}".strip(" ,")
            if extra_style_notes
            and extra_style_notes.lower() not in str(raw_spec.get("prompt") or "").lower()
            else str(raw_spec.get("prompt") or "").strip()
        ),
        "lyrics_text": lyrics_text,
        "input_audio_path": raw_spec.get("input_audio_path"),
        "cover_path": raw_spec.get("cover_path"),
        "video_mode": video_mode,
        "vertical": bool(raw_spec.get("vertical", False)),
        "fps": parse_int(raw_spec.get("fps"), 30, 15, 60),
    }


def require_llm(llm_fn: Optional[LLMJudgeFn]) -> LLMJudgeFn:
    if llm_fn is None:
        raise LLMNotConfiguredError(
            "No AI model is connected. Either set GEMINI_API_KEY in your shell/.env "
            "(uses gemini-3.8-flash) or start local Ollama (`ollama serve` + `ollama pull qwen3.5:4b`)."
        )
    return llm_fn


def rewrite_prompt_no_dead_air(prompt: str) -> str:
    cleaned = PAUSE_PHRASE_RE.sub("", prompt or "")
    cleaned = re.sub(r"\s*,\s*,+", ", ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,")
    addition = "continuous non-stop energy, tight gapless transitions"
    if addition not in cleaned.lower():
        cleaned = f"{cleaned}, {addition}" if cleaned else addition
    return cleaned


def split_prompt_clauses(prompt: str) -> List[str]:
    return [c.strip(" .") for c in re.split(r"[,;|]+", str(prompt or "")) if c.strip(" .")]


def format_lyrics_value(val: Any) -> str:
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


def merge_prompt_amendment(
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
    base_clauses = split_prompt_clauses(base_prompt)
    inc_clauses = split_prompt_clauses(incoming_prompt)
    remove_lower = [r.strip().lower() for r in (remove_phrases or []) if str(r).strip()]

    # Extract BPM / Key overrides from incoming_prompt if present
    inc_bpm = next((c for c in inc_clauses if BPM_CLAUSE_RE.match(c)), None)
    inc_key = next((c for c in inc_clauses if KEY_CLAUSE_RE.match(c)), None)
    effective_bpm = f"{target_bpm} BPM" if target_bpm else inc_bpm
    effective_key = target_key or inc_key

    merged: List[str] = []
    seen: set[str] = set()

    def _is_blocked(clause: str) -> bool:
        low = clause.lower()
        if strip_pauses and PAUSE_PHRASE_RE.search(clause):
            return True
        if relax_mode and RELAX_CONFLICT_RE.search(clause):
            return True
        if any(rem in low for rem in remove_lower):
            return True
        return False

    for clause in base_clauses:
        if _is_blocked(clause):
            continue
        if effective_bpm and BPM_CLAUSE_RE.match(clause):
            clause = effective_bpm
        elif effective_key and KEY_CLAUSE_RE.match(clause):
            clause = effective_key
        key_norm = re.sub(r"\s+", " ", clause.lower())
        if key_norm not in seen:
            seen.add(key_norm)
            merged.append(clause)

    for clause in inc_clauses:
        # Ignore meta-command sentences accidentally emitted as prompt text
        if META_ACTION_RE.match(clause) and len(clause.split()) >= 3:
            continue
        if _is_blocked(clause):
            continue
        if BPM_CLAUSE_RE.match(clause) and any(BPM_CLAUSE_RE.match(m) for m in merged):
            continue
        if KEY_CLAUSE_RE.match(clause) and any(KEY_CLAUSE_RE.match(m) for m in merged):
            continue
        key_norm = re.sub(r"\s+", " ", clause.lower())
        if key_norm not in seen:
            seen.add(key_norm)
            merged.append(clause)

    if effective_bpm and not any(BPM_CLAUSE_RE.match(m) for m in merged):
        merged.insert(min(1, len(merged)), effective_bpm)
    if effective_key and not any(KEY_CLAUSE_RE.match(m) for m in merged):
        merged.insert(min(2, len(merged)), effective_key)

    return ", ".join(merged).strip(" ,")


def sanitize_suggestion_patch(
    raw_patch: Any, spec: TrackSpec, label: str = "", reason: str = ""
) -> Dict[str, Any]:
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
                val = parse_int(v, spec.bpm, 60, 220)
                if val != spec.bpm:
                    patch["bpm"] = val
            elif k == "duration":
                val = parse_int(v, spec.duration, 30, 300)
                if val != spec.duration:
                    patch["duration"] = val
            elif k == "steps":
                val = parse_int(v, spec.steps, 5, 100)
                if val != spec.steps:
                    patch["steps"] = val
            elif k == "target_lufs":
                val = round(parse_float(v, spec.target_lufs, -24.0, -5.0), 2)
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
                sv = format_lyrics_value(v)
                if sv.strip() and sv.strip() != (spec.lyrics_text or "").strip():
                    patch["lyrics_text"] = sv
            else:
                sv = str(v).strip()
                if sv and sv != str(getattr(spec, k, "") or "").strip():
                    patch[k] = sv

    combined_text = f"{label} {reason}".lower()
    strip_pauses = any(
        tok in combined_text for tok in ("dead-air", "dead air", "silence", "gap", "transition")
    )
    is_relax_pivot = patch.get("style") == "relaxing_ambient" or (
        "relax" in combined_text and spec.style != "relaxing_ambient"
    )

    # Combine incoming prompt + explicit additions + stripped style EQ notes as an AMENDMENT
    all_prompt_additions = [
        *([raw_incoming_prompt] if raw_incoming_prompt else []),
        *prompt_additions,
        *pending_style_notes,
    ]
    if strip_pauses:
        all_prompt_additions.append("continuous non-stop energy, tight gapless transitions")

    if all_prompt_additions or prompt_removals or strip_pauses or "bpm" in patch or "key" in patch:
        amended = merge_prompt_amendment(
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
        amended_loud = merge_prompt_amendment(
            patch.get("prompt", spec.prompt or ""),
            "dense high-energy drops, tight club limiting",
            strip_pauses=strip_pauses,
            relax_mode=is_relax_pivot,
        )
        if amended_loud and amended_loud != (spec.prompt or "").strip():
            patch["prompt"] = amended_loud

    return patch


def build_deterministic_judge_fixes(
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

    cleaned_prompt = (
        rewrite_prompt_no_dead_air(spec.prompt) if blueprint["id"] == "gym" else (spec.prompt or "").strip()
    )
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
            "patch": sanitize_suggestion_patch(align_patch, spec),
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
                "patch": {"prompt": rewrite_prompt_no_dead_air(spec.prompt)},
            }
        )

    if any(tok in issue_text for tok in ("sub_bass", "low-end", "loudness", "lufs")):
        fixes.append(
            {
                "id": "fix_low_end_loudness",
                "label": f"Calibrate Loudness ({blueprint['target_lufs']} LUFS) & Low-End Weight",
                "reason": "Adjusts mastering target and reinforces clean sub-bass foundation.",
                "recommended_action": "rerender",
                "patch": sanitize_suggestion_patch(
                    {
                        "target_lufs": blueprint["target_lufs"],
                        "prompt": f"{spec.prompt}, warm controlled sub bass, balanced loud master".strip(
                            " ,"
                        ),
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
