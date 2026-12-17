"""Helper functions used by studio.orchestrator.pipeline_adapter."""

from __future__ import annotations


def resolve_acestep_lang(lang_code: str) -> str:
    """Maps rich studio language codes (hinglish, pa, ta, sa, etc.) to ACE-Step CLI language code."""
    try:
        from studio.services.language_style_registry import get_default_registry

        spec = get_default_registry().get_language(lang_code)
        if spec and spec.acestep_lang:
            return spec.acestep_lang
    except Exception:
        pass
    clean = str(lang_code or "en").strip().lower()
    return clean if clean in {"en", "hi", "es", "ar", "ja", "ko"} else "en"
