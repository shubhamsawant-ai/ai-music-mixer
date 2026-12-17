"""Data models used by studio.orchestrator.ai_assistant."""

from __future__ import annotations


class LLMNotConfiguredError(RuntimeError):
    """Raised when an AI generation endpoint is called with no active LLM backend."""
