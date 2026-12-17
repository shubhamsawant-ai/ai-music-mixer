"""Helper functions used by studio.orchestrator.quality_evaluators."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List


def estimate_syllables(line: str) -> int:
    """Approximates spoken/chanted syllable count for English & Romanized Sanskrit/Hindi."""
    cleaned = re.sub(r"\([^)]*\)", "", line)
    cleaned = re.sub(r"[^A-Za-z\s-]", " ", cleaned).strip()
    if not cleaned:
        return 0
    tokens = [t for t in re.split(r"[\s-]+", cleaned) if t]
    count = 0
    for tok in tokens:
        groups = re.findall(r"[aeiouyAEIOUY]+", tok)
        count += max(1, len(groups))
    return count


def parse_judge_json(raw: str) -> Dict[str, Any]:
    """Strips reasoning tags / markdown fences and parses a JSON object from an LLM judge."""
    cleaned = re.sub(r"<think>.*?</think>", "", str(raw or ""), flags=re.DOTALL).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        s, e = cleaned.find("{"), cleaned.rfind("}")
        if s == -1 or e <= s:
            return {}
        parsed = json.loads(cleaned[s : e + 1])
    return parsed if isinstance(parsed, dict) else {}


def dedupe_issues(heuristic_issues: List[str], llm_issues: List[Any]) -> List[str]:
    """Merges deterministic and LLM issues while removing exact and dead-air/metric duplicates."""
    merged: List[str] = []
    seen_norm = set()
    has_dead_air = any("dead-air" in i.lower() or "dead air" in i.lower() for i in heuristic_issues)

    for item in [*heuristic_issues, *[str(x).strip() for x in llm_issues if str(x).strip()]]:
        norm = re.sub(r"\s+", " ", item.strip().lower()).rstrip(".")
        if not norm or norm in seen_norm:
            continue
        # Avoid LLM echoing the deterministic dead-air warning with slightly different wording
        if (
            item not in heuristic_issues
            and has_dead_air
            and ("dead-air" in norm or "dead air" in norm or "silence gap" in norm)
        ):
            continue
        seen_norm.add(norm)
        merged.append(item.strip())
    return merged
