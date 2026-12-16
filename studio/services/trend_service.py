from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional

from studio.models.agent_state import TrendBrief
from studio.orchestrator.evaluators import LLMJudgeFn

SearchFn = Callable[[str], List[str]]


def _extract_json_block(raw: str) -> Dict:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    return json.loads(text)


class TrendResearchService:
    """
    Gathers recent/viral track traits and converts them into an abstract TrendBrief
    (BPM bracket, cadence, drop energy) without copying copyrighted lyrics or melodies.
    """

    def __init__(
        self,
        cache_path: Path = Path("data/trend_cache.json"),
        search_fn: Optional[SearchFn] = None,
        llm_fn: Optional[LLMJudgeFn] = None,
    ) -> None:
        self.cache_path = cache_path
        self.search_fn = search_fn
        self.llm_fn = llm_fn

    def _load_cache(self) -> Dict[str, Dict]:
        if not self.cache_path.exists():
            return {}
        try:
            return json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_cache(self, cache: Dict[str, Dict]) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(cache, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _heuristic_brief(self, query: str, snippets: List[str]) -> TrendBrief:
        q = query.lower()
        if any(k in q for k in ("mantra", "sanatani", "shamanic", "om", "konnakol", "shiva")):
            return TrendBrief(
                query=query,
                reference_tracks=snippets[:5],
                target_bpm_range=(144, 150),
                dominant_subgenres=["shamanic_psy_mantra", "drift_phonk_aggressive"],
                vocal_cadence_notes=(
                    "Fast staccato syllabic chant and konnakol-style bursts locked to 16th-note pulse; "
                    "keep lines 4-7 syllables with layered unison background chants."
                ),
                drop_structure_notes=(
                    "Short 8-bar tension riser into heavy kick + rolling 16th-note sub bass; "
                    "keep main drops instrumental or sparse punchy shouts."
                ),
                hook_motifs=["rapid call-and-response chant", "rolling sub bass", "Indian percussion transients"],
            )
        if any(k in q for k in ("phonk", "brazilian", "drift", "gym", "workout")):
            return TrendBrief(
                query=query,
                reference_tracks=snippets[:5],
                target_bpm_range=(128, 145),
                dominant_subgenres=["drift_phonk_aggressive", "brazilian_phonk_slowed"],
                vocal_cadence_notes="Punchy distorted vocal chops or aggressive short rhythmic chants.",
                drop_structure_notes="Hard clipped 808/sub impact with stark pre-drop silence (<=0.5s) and cowbell/synth hook.",
                hook_motifs=["distorted sub bass", "aggressive rhythmic chops", "dark minor lead"],
            )
        if any(k in q for k in ("trance", "uplifting", "garrix", "euphoric")):
            return TrendBrief(
                query=query,
                reference_tracks=snippets[:5],
                target_bpm_range=(130, 140),
                dominant_subgenres=["uplifting_trance", "garrix_trance"],
                vocal_cadence_notes="Soaring emotional hook phrases during breakdown with crisp phrasing.",
                drop_structure_notes="Melodic supersaw build-up into euphoric four-on-the-floor festival drop.",
                hook_motifs=["anthemic synth arp", "wide stereo breakdown", "driving kick-bass lock"],
            )
        return TrendBrief(
            query=query,
            reference_tracks=snippets[:5],
            target_bpm_range=(126, 140),
            dominant_subgenres=["melodic_techno", "psytrance_drive"],
            vocal_cadence_notes="Tight rhythmic phrases synced cleanly to bar boundaries.",
            drop_structure_notes="Progressive rhythmic tension leading into clean club-mastered bass drop.",
            hook_motifs=["driving percussion", "tight low end", "hypnotic lead motif"],
        )

    def research(self, query: str, use_cache: bool = True) -> TrendBrief:
        normalized = query.strip() or "high energy electronic"
        cache_key = f"{dt.date.today().isoformat()}::{normalized.lower()}"
        cache = self._load_cache() if use_cache else {}
        if use_cache and cache_key in cache:
            return TrendBrief(**cache[cache_key])

        snippets = self.search_fn(normalized) if self.search_fn else []

        active_llm = (
            self.llm_fn.active_callable()
            if hasattr(self.llm_fn, "active_callable")
            else self.llm_fn
        )
        brief: Optional[TrendBrief] = None
        if active_llm is not None:
            system_prompt = (
                "You are a music trend analyst for an electronic & Indian fusion studio. "
                "Analyze the query and snippets to extract abstract production traits only "
                "(never copy copyrighted lyrics or melodies). Return strict JSON matching: "
                "query (str), reference_tracks (list[str]), target_bpm_range ([int, int]), "
                "dominant_subgenres (list[str]), vocal_cadence_notes (str), "
                "drop_structure_notes (str), hook_motifs (list[str])."
            )
            user_payload = json.dumps({"query": normalized, "snippets": snippets[:8]}, ensure_ascii=False)
            try:
                raw = active_llm(system_prompt, user_payload)
                parsed = _extract_json_block(raw)
                parsed["query"] = normalized
                brief = TrendBrief(**parsed)
            except Exception:
                brief = None

        if brief is None:
            brief = self._heuristic_brief(normalized, snippets)

        if use_cache:
            cache[cache_key] = brief.model_dump()
            self._save_cache(cache)

        return brief
