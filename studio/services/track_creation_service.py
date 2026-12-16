from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from studio.models.session import ArrangementSection, CreationMode, SessionCreateRequest
from studio.orchestrator.assist import suggest_lyrics
from studio.services.intake_service import contains_raw_url

logger = logging.getLogger("momentumfx.creation")


class TrackCreationService:
    def __init__(self, llm_fn: Optional[Callable[[str, str], str]] = None) -> None:
        self.llm_fn = llm_fn

    def resolve_creation_mode(self, req: SessionCreateRequest) -> CreationMode:
        if req.creation_mode:
            return req.creation_mode
        if req.skip_lyrics or (req.language or "").strip().lower() == "instrumental" or req.voice_type == "instrumental":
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
    ) -> Tuple[str, str]:
        caller = llm_fn or self.llm_fn
        clean_theme = concept.strip() if concept.strip() and not contains_raw_url(concept) else title
        if callable(caller):
            try:
                res = suggest_lyrics(
                    mood=clean_theme,
                    bpm=int(round(bpm)),
                    style=style,
                    lang=language,
                    voice_type="male" if voice_type == "instrumental" else voice_type,
                    instruction="Write complete section-by-section lyrics aligned to the arrangement.",
                    llm_fn=caller,
                )
                lyr = str(res.get("lyrics_text") or "").strip()
                if lyr:
                    return lyr, str(res.get("voice_suggestion") or "").strip()
            except Exception as exc:
                logger.info("AI lyricist fallback used during creation: %s", exc)

        theme_short = " ".join(clean_theme.split()[:10])
        blocks: List[str] = []
        for sec in sections:
            sid = sec.id.lower()
            if "intro" in sid:
                blocks.append(f"[{sec.name}]\n[Instrumental] ({sec.mood_note})")
            elif "verse" in sid:
                blocks.append(
                    f"[{sec.name}]\n"
                    f"Midnight lights glow slow as we step into {theme_short}\n"
                    f"Every heartbeat locks in rhythm with the story we came to tell\n"
                    f"Clear melody riding warm low end, every word felt close and true\n"
                    f"Rising higher with each bar until the horizon breaks in gold"
                )
            elif "drop_1" in sid:
                blocks.append(f"[{sec.name}]\n{title} — let the bassline hit and open up the floor\nMove together in one flow, {language_label} energy alive tonight")
            elif "breakdown" in sid:
                blocks.append(f"[{sec.name}]\nStrip the drums back to a whisper, let the warm chords breathe\nEven in the quiet space, this melody never lets go")
            elif "drop_2" in sid:
                blocks.append(f"[{sec.name}]\n{title} — wider chords, higher lift, every layer locked in sync\nCarry the echo past the fade, built to replay from the heart")
            else:
                blocks.append(f"[{sec.name}]\n[Instrumental] (Smooth {style_label.lower()} release)")

        return "\n\n".join(blocks), f"Expressive {voice_type} {language_label} vocal, warm chest resonance, natural studio reverb"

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
        if mode == "ai_script" and not existing_lyrics:
            gen_lyrics, gen_voice = self.build_structured_script(
                title=title, concept=concept, style=style, style_label=style_label,
                language=language, language_label=language_label, bpm=bpm,
                voice_type=voice_type, sections=sections, llm_fn=llm_fn,
            )
            existing_lyrics = gen_lyrics
            if not voice_desc:
                voice_desc = gen_voice
        if not voice_desc:
            voice_desc = f"Intimate, expressive {voice_type} {language_label} vocal, warm chest presence, natural studio reverb"
        return {
            "creation_mode": mode,
            "language": "en" if language == "instrumental" else language,
            "voice_type": voice_type,
            "skip_lyrics": False,
            "lyrics_text": existing_lyrics,
            "voice_description": voice_desc,
        }
