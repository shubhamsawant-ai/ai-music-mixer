"""Helper functions used by studio.orchestrator.llm_client."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List


def is_transient_llm_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(
        tok in msg
        for tok in (
            "503",
            "UNAVAILABLE",
            "HIGH DEMAND",
            "OVERLOADED",
            "429",
            "RESOURCE_EXHAUSTED",
            "DEADLINE_EXCEEDED",
            "504",
            "INTERNAL",
        )
    )


def clean_json_text(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return "{}"
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    return text or "{}"


def load_dotenv_if_present(dotenv_path: Path = Path(".env")) -> None:
    """Loads key=value pairs from .env into os.environ without overwriting existing vars."""
    if not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def pick_best_ollama_model(installed: List[str]) -> str:
    if not installed:
        return ""
    for pref in ("llama3.1:8b", "qwen2.5-coder:7b", "gemma4:latest", "fingpt-llama3:8b-lora"):
        if pref in installed:
            return pref
    return installed[0]
