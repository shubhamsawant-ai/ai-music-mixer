"""Constants used by studio.orchestrator.llm_client."""

from __future__ import annotations

from typing import Dict, List

GEMINI_MODELS: List[Dict[str, str]] = [
    {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen (Fast default, free & paid)"},
    {"id": "gemini-3.8-flash", "label": "Gemini 3.8 Flash (Low-cost agentic)"},
    {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash-Lite (Fastest / high-volume)"},
    {"id": "gemini-4-carbon", "label": "Gemini 4 Carbon (Deep reasoning)"},
    {"id": "gemini-4-neon", "label": "Gemini 4 Neon (Frontier, paid tier)"},
]


GEMINI_FALLBACK_ORDER: List[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]


OLLAMA_RECOMMENDED: List[str] = [
    "llama3.1:8b",
    "qwen2.5-coder:7b",
    "gemma4:latest",
    "fingpt-llama3:8b-lora",
    "qwen3.5:4b",
]
