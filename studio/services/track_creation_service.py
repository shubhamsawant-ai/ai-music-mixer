from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from studio.models.session import ArrangementSection, CreationMode, SessionCreateRequest
from studio.orchestrator.assist import _extract_json, suggest_lyrics
from studio.services.intake_service import contains_raw_url

logger = logging.getLogger("momentumfx.creation")

_LANGUAGE_ALIASES: Dict[str, Tuple[str, str, str]] = {
    "sa": ("sa", "Sanskrit", "Write authentic Sanskrit mantras/shlokas/chants (using Romanized Sanskrit or Devanagari) with clear syllabic rhythm; do NOT write English sentences."),
    "sanskrit": ("sa", "Sanskrit", "Write authentic Sanskrit mantras/shlokas/chants (using Romanized Sanskrit or Devanagari) with clear syllabic rhythm; do NOT write English sentences."),
    "sankirt": ("sa", "Sanskrit", "Write authentic Sanskrit mantras/shlokas/chants (using Romanized Sanskrit or Devanagari) with clear syllabic rhythm; do NOT write English sentences."),
    "sanskirt": ("sa", "Sanskrit", "Write authentic Sanskrit mantras/shlokas/chants (using Romanized Sanskrit or Devanagari) with clear syllabic rhythm; do NOT write English sentences."),
    "hi": ("hi", "Hindi", "Write lyrics in Hindi (Devanagari or Romanized Hindi) matching the mood and beat."),
    "hinglish": ("hinglish", "Hinglish (Hindi + English)", "Write lyrics naturally blended in Hinglish (Hindi + English) matching the groove."),
    "pa": ("pa", "Punjabi", "Write lyrics in Punjabi matching the rhythm and hook energy."),
    "punglish": ("punglish", "Punglish (Punjabi + English)", "Write lyrics in Punglish (Punjabi + English) with strong rhythmic hooks."),
    "ta": ("ta", "Tamil", "Write lyrics in Tamil matching the rhythm and hook cadence."),
    "te": ("te", "Telugu", "Write lyrics in Telugu matching the rhythm and hook cadence."),
    "mr": ("mr", "Marathi", "Write lyrics in Marathi matching the rhythm and hook cadence."),
    "bn": ("bn", "Bengali", "Write lyrics in Bengali matching the rhythm and hook cadence."),
    "gu": ("gu", "Gujarati", "Write lyrics in Gujarati matching the rhythm and hook cadence."),
    "bho": ("bho", "Bhojpuri", "Write lyrics in Bhojpuri matching the rhythm and hook cadence."),
    "hr": ("hr", "Haryanvi", "Write lyrics in Haryanvi matching the rhythm and hook cadence."),
    "es": ("es", "Spanish", "Write lyrics in Spanish matching the rhythm and phrasing."),
    "ar": ("ar", "Arabic", "Write lyrics in Arabic matching the rhythm and phrasing."),
    "ja": ("ja", "Japanese", "Write lyrics in Japanese matching the rhythm and phrasing."),
    "ko": ("ko", "Korean", "Write lyrics in Korean matching the rhythm and phrasing."),
    "en": ("en", "English", "Write lyrics in English matching the mood, tempo, and arrangement."),
}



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

    is_agg = any(k in low for k in ("aggressive", "heavy", "distorted", "raw", "hard", "phonk", "hardstyle", "techno", "tandav", "hype", "pr", "gym"))
    if not vibes:
        vibes = ["aggressive, heavy, hard-hitting, high-adrenaline"] if is_agg else ["expressive, dynamic, clear groove"]

    base_palette = (acestep_tags or style_label).strip()
    if is_agg and not any(k in base_palette.lower() for k in ("aggressive", "heavy", "hard-hitting", "distorted")):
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
                "Return JSON: {\"music_prompt\": str}."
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
    if raw_code in _LANGUAGE_ALIASES:
        code, canon_label, rule = _LANGUAGE_ALIASES[raw_code]
        return code, raw_lbl or canon_label, rule
    low_lbl = raw_lbl.lower()
    for alias, (code, canon_label, rule) in _LANGUAGE_ALIASES.items():
        if alias and (alias in low_lbl or low_lbl == canon_label.lower()):
            return code, raw_lbl or canon_label, rule
    disp = raw_lbl or (raw_code.upper() if raw_code else "English")
    return (
        raw_code or "en",
        disp,
        f"Write all sung lines strictly in {disp} matching the arrangement and tempo.",
    )


def _language_native_fallback_lyrics(
    *,
    title: str,
    concept: str,
    lang_code: str,
    lang_label: str,
    style_label: str,
    sections: List[ArrangementSection],
) -> str:
    clean_c = (concept or title or "").strip().lower()
    if lang_code == "sa":
        if any(k in clean_c for k in ("shiva", "rudra", "tandav", "mahakal", "shambho")):
            verse_lines = [
                "Om Namah Shivaya Shambho Shankara",
                "Jatajuta Samyukta Ardha Nari Ishwara",
                "Damru Nadena Garjate Ghora Tandavam",
                "Kala Bhairava Rupa Raksha Mam Sadashiva",
            ]
            hook_lines = [
                "Har Har Mahadev Shambho Shivaya",
                "Rudra Tandava Nadena Prachanda Shaktih",
            ]
        elif any(k in clean_c for k in ("durga", "kali", "shakti", "devi", "mata")):
            verse_lines = [
                "Om Aim Hreem Kleem Chamundayai Vichche",
                "Sarva Mangala Mangalye Shive Sarvartha Sadhike",
                "Sharanye Tryambake Gauri Narayani Namostute",
                "Shakti Rupa Mahadevi Deva Rakshini Sada",
            ]
            hook_lines = [
                "Jai Mata Di Shakti Rupa Jagadamba",
                "Om Kleem Kalikayai Namah Prachanda Tejah",
            ]
        else:
            verse_lines = [
                "Om Bhur Bhuvah Swah Tat Savitur Varenyam",
                "Bhargo Devasya Dhimahi Dhiyo Yo Nah Prachodayat",
                "Asato Ma Sadgamaya Tamaso Ma Jyotirgamaya",
                "Om Shanti Shanti Shantih Sarva Bhuta Hite Ratah",
            ]
            hook_lines = [
                "Om Namah Shivaya Satyam Shivam Sundaram",
                "Purna Madah Purnam Idam Purnat Purnam Udachyate",
            ]
        breakdown_lines = ["Om Shanti Om Shanti", "Tat Tvam Asi Brahma Satyam"]
    else:
        topic = " ".join(clean_c.split()[:8]) or title
        verse_lines = [
            f"[{lang_label}] {topic} — deep pulse rising through the night",
            f"[{lang_label}] Every beat locks in with steady breath and fire",
            f"[{lang_label}] Clear rhythm driving forward bar after bar",
            f"[{lang_label}] Unbroken energy carrying the groove to the peak",
        ]
        hook_lines = [
            f"[{lang_label}] {title} — {lang_label} hook rising on the drop",
            f"[{lang_label}] Full motion forward, locked into the beat",
        ]
        breakdown_lines = [
            f"[{lang_label}] Calm mid-break breathing space",
            f"[{lang_label}] Returning to the main {lang_label} chorus",
        ]

    blocks: List[str] = []
    for sec in sections:
        sid = sec.id.lower()
        if "intro" in sid:
            blocks.append(f"[{sec.name}]\n[Instrumental] ({sec.mood_note})")
        elif "verse" in sid:
            blocks.append(f"[{sec.name}]\n" + "\n".join(verse_lines))
        elif "drop_1" in sid:
            blocks.append(f"[{sec.name}]\n" + "\n".join(hook_lines))
        elif "breakdown" in sid:
            blocks.append(f"[{sec.name}]\n" + "\n".join(breakdown_lines))
        elif "drop_2" in sid:
            blocks.append(f"[{sec.name}]\n" + "\n".join(hook_lines))
        else:
            blocks.append(f"[{sec.name}]\n[Instrumental] ({style_label} release)")
    return "\n\n".join(blocks)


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
            "Return STRICT JSON: {\"model\": str, \"score\": float (0-10), \"language_match\": bool, "
            "\"issues\": [str], \"revised_lyrics_text\": str (optional)}."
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
            results.append({
                "model": model_name,
                "score": None,
                "language_match": None,
                "issues": [f"Verification error: {exc}"],
                "revised_lyrics_text": "",
            })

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
        instr = (
            f"{lang_rule} Concept: '{clean_theme}'. Style: {style_label} ({int(round(bpm))} BPM). "
            f"Include clear [Section] headers and lyrics strictly in {canon_label}."
        )

        lyrics_out = ""
        voice_out = ""
        if callable(caller):
            try:
                res = suggest_lyrics(
                    mood=clean_theme,
                    bpm=int(round(bpm)),
                    style=style,
                    lang=lang_code,
                    voice_type="male" if voice_type == "instrumental" else voice_type,
                    instruction=instr,
                    llm_fn=caller,
                )
                lyrics_out = str(res.get("lyrics_text") or "").strip()
                voice_out = str(res.get("voice_suggestion") or "").strip()
            except Exception as exc:
                logger.info("AI lyricist fallback used during creation: %s", exc)

        if not lyrics_out:
            lyrics_out = _language_native_fallback_lyrics(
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
            voice_out = (
                f"Expressive {voice_type} {canon_label} vocal, clear {canon_label} diction, natural studio reverb"
            )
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
            voice_desc = (
                f"Intimate, expressive {voice_type} {canon_label} vocal, warm chest presence, natural studio reverb"
            )
        return {
            "creation_mode": mode,
            "language": "en" if lang_code == "instrumental" else lang_code,
            "voice_type": voice_type,
            "skip_lyrics": False,
            "lyrics_text": existing_lyrics,
            "voice_description": voice_desc,
        }
