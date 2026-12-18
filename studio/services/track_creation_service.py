from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from studio.constants.track_creation_constants import LANGUAGE_ALIASES
from studio.helpers.track_creation_helpers import language_native_fallback_lyrics
from studio.models.session import ArrangementSection, CreationMode, SessionCreateRequest
from studio.orchestrator.ai_assistant import _extract_json, prepare_lyric_prompt, suggest_lyrics
from studio.services.reference_intake_service import contains_raw_url

logger = logging.getLogger("momentumfx.creation")


def generate_idea_aligned_prompt(
    *,
    concept: str,
    style_id: str,
    style_label: str,
    acestep_tags: str,
    language_label: str,
    bpm: float,
    key: str,
    duration_sec: int,
    vibe_tags: Optional[Sequence[str]] = None,
    llm_fn: Optional[Callable[[str, str], str]] = None,
) -> str:
    """
    Dynamically synthesizes an ACE-Step prompt aligned with the user's idea,
    chosen/matched style, tempo, key, and language. Uses active LLM when available
    and builds a rich idea-specific prompt deterministically otherwise.
    """
    clean_idea = re.sub(r"\s+", " ", str(concept or "").strip())
    vibes = [str(v).strip() for v in (vibe_tags or []) if str(v).strip()]
    low = f"{clean_idea} {style_label}".lower()

    is_agg = any(
        k in low
        for k in (
            "aggressive",
            "heavy",
            "distorted",
            "raw",
            "hard",
            "phonk",
            "hardstyle",
            "techno",
            "tandav",
            "hype",
            "pr",
            "gym",
        )
    )
    if not vibes:
        vibes = (
            ["aggressive, heavy, hard-hitting, high-adrenaline"]
            if is_agg
            else ["expressive, dynamic, clear groove"]
        )

    base_palette = (acestep_tags or style_label).strip()
    if is_agg and not any(
        k in base_palette.lower() for k in ("aggressive", "heavy", "hard-hitting", "distorted")
    ):
        base_palette = f"{base_palette}, aggressive hard-hitting drums, heavy sub bass, high-energy drive"

    idea_clause = f"concept focus: {clean_idea[:140]}" if clean_idea else f"style focus: {style_label}"
    prompt_out = (
        f"{base_palette}, {idea_clause}, {int(round(bpm))} BPM, {key}, "
        f"{', '.join(vibes)}, {language_label} vocal pocket, clean stereo master, ~{int(duration_sec)}s flow"
    )

    if callable(llm_fn) and clean_idea:
        try:
            sys_p = (
                "You are an expert music prompt engineer for ACE-Step 1.5. "
                "Create a single concise, high-impact musical prompt that strictly matches the user's idea, "
                "style, BPM, key, and vibe (never softening an aggressive idea into slow/calm music unless asked). "
                'Return JSON: {"music_prompt": str}.'
            )
            payload = json.dumps(
                {
                    "idea": clean_idea,
                    "style_id": style_id,
                    "style_label": style_label,
                    "style_palette": base_palette,
                    "bpm": round(float(bpm), 1),
                    "key": key,
                    "language": language_label,
                    "duration_sec": int(duration_sec),
                    "vibe_tags": vibes,
                },
                ensure_ascii=False,
            )
            parsed = _extract_json(llm_fn(sys_p, payload))
            cand = str(parsed.get("music_prompt") or "").strip()
            if len(cand.split()) >= 8:
                prompt_out = cand
        except Exception:
            pass

    return prompt_out


def resolve_language_profile(language: str, language_label: str = "") -> Tuple[str, str, str]:
    raw_code = str(language or "").strip().lower()
    raw_lbl = str(language_label or "").strip()
    if raw_code in LANGUAGE_ALIASES:
        code, canon_label, rule = LANGUAGE_ALIASES[raw_code]
        return code, raw_lbl or canon_label, rule
    low_lbl = raw_lbl.lower()
    for alias, (code, canon_label, rule) in LANGUAGE_ALIASES.items():
        if alias and (alias in low_lbl or low_lbl == canon_label.lower()):
            return code, raw_lbl or canon_label, rule
    disp = raw_lbl or (raw_code.upper() if raw_code else "English")
    return (
        raw_code or "en",
        disp,
        f"Write all sung lines strictly in {disp} matching the arrangement and tempo.",
    )


def verify_lyrics_with_models(
    *,
    lyrics_text: str,
    title: str,
    concept: str,
    language: str,
    language_label: str,
    style: str,
    style_label: str,
    bpm: float,
    models_or_callables: Sequence[Tuple[str, Callable[[str, str], str]]],
) -> Dict[str, Any]:
    """
    Runs cross-model verification across multiple AI models/callables to check
    language adherence, section structure, and BPM pacing, and returns a consensus result.
    """
    lang_code, canon_label, _ = resolve_language_profile(language, language_label)
    results: List[Dict[str, Any]] = []
    best_revised: Optional[str] = None
    best_score = -1.0

    for model_name, fn in models_or_callables:
        if not callable(fn):
            continue
        sys_prompt = (
            "You are a strict multilingual music lyric auditor & producer. "
            "Verify whether lyrics_text matches the requested language and style/BPM pacing, "
            "and if any lines drift into the wrong language or lack section structure, provide revised_lyrics_text. "
            'Return STRICT JSON: {"model": str, "score": float (0-10), "language_match": bool, '
            '"issues": [str], "revised_lyrics_text": str (optional)}.'
        )
        payload = json.dumps(
            {
                "model": model_name,
                "title": title,
                "concept": concept,
                "language_code": lang_code,
                "language_label": canon_label,
                "style": style,
                "style_label": style_label,
                "bpm": bpm,
                "lyrics_text": lyrics_text,
            },
            ensure_ascii=False,
        )
        try:
            raw = fn(sys_prompt, payload)
            parsed = _extract_json(raw)
            sc = float(parsed.get("score", 8.0))
            rev = str(parsed.get("revised_lyrics_text") or "").strip()
            entry = {
                "model": model_name,
                "score": round(max(0.0, min(10.0, sc)), 2),
                "language_match": bool(parsed.get("language_match", True)),
                "issues": [str(x).strip() for x in (parsed.get("issues") or []) if str(x).strip()],
                "revised_lyrics_text": rev,
            }
            results.append(entry)
            if sc > best_score and rev:
                best_score = sc
                best_revised = rev
        except Exception as exc:
            results.append(
                {
                    "model": model_name,
                    "score": None,
                    "language_match": None,
                    "issues": [f"Verification error: {exc}"],
                    "revised_lyrics_text": "",
                }
            )

    valid_scores = [r["score"] for r in results if isinstance(r.get("score"), (int, float))]
    consensus_score = round(sum(valid_scores) / len(valid_scores), 2) if valid_scores else None
    all_lang_ok = all(r.get("language_match") is not False for r in results)
    final_lyrics = best_revised if (best_revised and not all_lang_ok) else lyrics_text

    return {
        "language_code": lang_code,
        "language_label": canon_label,
        "models_checked": len(results),
        "consensus_score": consensus_score,
        "language_match": all_lang_ok,
        "verifications": results,
        "lyrics_text": final_lyrics,
    }


class TrackCreationService:
    def __init__(
        self,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        verifier_models: Optional[Sequence[Tuple[str, Callable[[str, str], str]]]] = None,
    ) -> None:
        self.llm_fn = llm_fn
        self.verifier_models = list(verifier_models or [])

    def resolve_creation_mode(self, req: SessionCreateRequest) -> CreationMode:
        if req.creation_mode:
            return req.creation_mode
        if (
            req.skip_lyrics
            or (req.language or "").strip().lower() == "instrumental"
            or req.voice_type == "instrumental"
        ):
            return "instrumental_only"
        if (req.lyrics_text or "").strip():
            return "attached_lyrics"
        if req.local_audio_paths or req.youtube_url:
            return "attached_audio"
        return "ai_script"

    def build_structured_script(
        self,
        *,
        title: str,
        concept: str,
        style: str,
        style_label: str,
        language: str,
        language_label: str,
        bpm: float,
        voice_type: str,
        sections: List[ArrangementSection],
        llm_fn: Optional[Callable[[str, str], str]] = None,
        extra_verifiers: Optional[Sequence[Tuple[str, Callable[[str, str], str]]]] = None,
    ) -> Tuple[str, str]:
        caller = llm_fn or self.llm_fn

        clean_theme = concept.strip() if concept.strip() and not contains_raw_url(concept) else title
        lang_code, canon_label, lang_rule = resolve_language_profile(language, language_label)
        section_plan = "\n".join(
            f"[{section.name}] {section.bars} bars"
            + (f", energy {section.energy:.1f}" if section.energy is not None else "")
            + (
                f", cue: {section.lyrics_cue or section.mood_note}"
                if section.lyrics_cue or section.mood_note
                else ""
            )
            for section in sections
        )
        instr = (
            f"{lang_rule} Title: '{title}'. Concept: '{clean_theme}'. "
            f"Style: {style_label} ({int(round(bpm))} BPM), {voice_type} vocal. "
            f"Use these sections in order and honor their cues:\n{section_plan}\n"
            f"Include clear [Section] headers and lyrics strictly in {canon_label}."
        )

        lyrics_out = ""
        voice_out = ""
        if callable(caller):
            prepared_brief = ""
            try:
                prepared_brief = prepare_lyric_prompt(
                    title=title,
                    concept=clean_theme,
                    style=style,
                    style_label=style_label,
                    bpm=int(round(bpm)),
                    lang=lang_code,
                    language_label=canon_label,
                    voice_type=voice_type,
                    section_plan=section_plan,
                    llm_fn=caller,
                )
            except Exception as exc:
                logger.warning("AI lyric brief preparation failed; using track details directly: %s", exc)

            generation_instruction = instr
            if prepared_brief:
                generation_instruction += f"\n\nPrepared songwriting brief:\n{prepared_brief}"

            try:
                res = suggest_lyrics(
                    mood=clean_theme,
                    bpm=int(round(bpm)),
                    style=style,
                    lang=lang_code,
                    voice_type="male" if voice_type == "instrumental" else voice_type,
                    instruction=generation_instruction,
                    llm_fn=caller,
                )
                lyrics_out = str(res.get("lyrics_text") or "").strip()
                voice_out = str(res.get("voice_suggestion") or "").strip()
            except Exception as exc:
                logger.info("AI lyricist fallback used during creation: %s", exc)

        if not lyrics_out:
            lyrics_out = language_native_fallback_lyrics(
                title=title,
                concept=clean_theme,
                lang_code=lang_code,
                lang_label=canon_label,
                style_label=style_label,
                sections=sections,
            )

        verifiers = list(self.verifier_models) + list(extra_verifiers or [])
        if verifiers:
            rep = verify_lyrics_with_models(
                lyrics_text=lyrics_out,
                title=title,
                concept=clean_theme,
                language=lang_code,
                language_label=canon_label,
                style=style,
                style_label=style_label,
                bpm=bpm,
                models_or_callables=verifiers,
            )
            if rep.get("lyrics_text"):
                lyrics_out = str(rep["lyrics_text"]).strip()

        if not voice_out:
            voice_out = f"Expressive {voice_type} {canon_label} vocal, clear {canon_label} diction, natural studio reverb"
        return lyrics_out, voice_out

    def prepare_creation_spec_fields(
        self,
        *,
        req: SessionCreateRequest,
        title: str,
        concept: str,
        style: str,
        style_label: str,
        language: str,
        language_label: str,
        bpm: float,
        sections: List[ArrangementSection],
        llm_fn: Optional[Callable[[str, str], str]] = None,
        extra_verifiers: Optional[Sequence[Tuple[str, Callable[[str, str], str]]]] = None,
    ) -> Dict[str, Any]:
        mode = self.resolve_creation_mode(req)
        if mode == "instrumental_only":
            return {
                "creation_mode": "instrumental_only",
                "language": "instrumental",
                "voice_type": "instrumental",
                "skip_lyrics": True,
                "lyrics_text": "\n\n".join(f"[{s.name}]\n[Instrumental]" for s in sections),
                "voice_description": "",
            }
        voice_type = req.voice_type if req.voice_type and req.voice_type != "instrumental" else "female"
        existing_lyrics = (req.lyrics_text or "").strip()
        voice_desc = (req.voice_description or "").strip()
        lang_code, canon_label, _ = resolve_language_profile(language, language_label)
        if mode == "ai_script" and not existing_lyrics:
            gen_lyrics, gen_voice = self.build_structured_script(
                title=title,
                concept=concept,
                style=style,
                style_label=style_label,
                language=lang_code,
                language_label=canon_label,
                bpm=bpm,
                voice_type=voice_type,
                sections=sections,
                llm_fn=llm_fn,
                extra_verifiers=extra_verifiers,
            )
            existing_lyrics = gen_lyrics
            if not voice_desc:
                voice_desc = gen_voice
        if not voice_desc:
            voice_desc = f"Intimate, expressive {voice_type} {canon_label} vocal, warm chest presence, natural studio reverb"
        return {
            "creation_mode": mode,
            "language": "en" if lang_code == "instrumental" else lang_code,
            "voice_type": voice_type,
            "skip_lyrics": False,
            "lyrics_text": existing_lyrics,
            "voice_description": voice_desc,
        }
