from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from studio.orchestrator.evaluators import LLMJudgeFn

logger = logging.getLogger(__name__)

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


def _is_transient_llm_error(exc: Exception) -> bool:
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


def _clean_json_text(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return "{}"
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text).strip()
    return text or "{}"


def _load_dotenv_if_present(dotenv_path: Path = Path(".env")) -> None:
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


def probe_ollama_models(base_url: str = "[http://127.0.0.1:11434](http://127.0.0.1:11434)", timeout: float = 1.0) -> Tuple[bool, List[str]]:
    """Returns (is_reachable, installed_model_names) from local Ollama /api/tags."""
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = [m["name"] for m in data.get("models", []) if isinstance(m, dict) and m.get("name")]
        return True, models
    except Exception:
        return False, []


def _pick_best_ollama_model(installed: List[str]) -> str:
    if not installed:
        return ""
    for pref in ("llama3.1:8b", "qwen2.5-coder:7b", "gemma4:latest", "fingpt-llama3:8b-lora"):
        if pref in installed:
            return pref
    return installed[0]


def unload_ollama_model(model: str, base_url: str = "[http://127.0.0.1:11434](http://127.0.0.1:11434)", timeout: float = 2.0) -> None:
    """Requests immediate VRAM/unified-memory release (keep_alive=0) before ACE-Step renders."""
    if not model:
        return
    try:
        body = json.dumps({"model": model, "messages": [], "keep_alive": 0, "stream": False}).encode("utf-8")
        req = urllib.request.Request(
            f"{base_url.rstrip('/')}/api/chat",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout):
            pass
    except Exception:
        pass


def build_ollama_callable(
    model: str = "llama3.1:8b",
    base_url: str = "[http://127.0.0.1:11434](http://127.0.0.1:11434)",
    timeout_sec: int = 120,
    keep_alive: str = "2m",
) -> LLMJudgeFn:
    """Calls a local Ollama server via /api/chat with JSON mode enabled."""
    endpoint = f"{base_url.rstrip('/')}/api/chat"

    def _post(include_think: bool, system_prompt: str, user_payload: str) -> str:
        payload: Dict[str, Any] = {
            "model": model,
            "format": "json",
            "stream": False,
            "keep_alive": keep_alive,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ],
            "options": {"temperature": 0.65},
        }
        if include_think:
            payload["think"] = False
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        msg = data.get("message") or {}
        return _clean_json_text(msg.get("content") or msg.get("thinking") or "{}")

    def _call(system_prompt: str, user_payload: str) -> str:
        is_thinking_model = any(k in model.lower() for k in ("deepseek-r1", "gemma4", "qwen3"))
        try:
            return _post(include_think=is_thinking_model, system_prompt=system_prompt, user_payload=user_payload)
        except urllib.error.HTTPError as exc:
            if exc.code == 400 and is_thinking_model:
                return _post(include_think=False, system_prompt=system_prompt, user_payload=user_payload)
            raise

    return _call


def build_gemini_callable(
    api_key: Optional[str] = None,
    model: str = "gemini-4-hydrogen",
    ollama_fallback_url: Optional[str] = "[http://127.0.0.1:11434](http://127.0.0.1:11434)",
) -> LLMJudgeFn:
    """
    Calls Gemini via google-genai SDK with strict JSON response MIME type.
    Automatically retries 503/429 spikes, cascades to lighter Gemini models,
    and falls back to running local Ollama if all Gemini endpoints are unavailable.
    """
    from google import genai
    from google.genai import types

    resolved_key = api_key or os.environ.get("GEMINI_API_KEY", "")
    if not resolved_key:
        raise RuntimeError("GEMINI_API_KEY is not set. Add it to .env or your shell environment.")

    client = genai.Client(api_key=resolved_key)
    candidates: List[str] = [model] + [m for m in GEMINI_FALLBACK_ORDER if m != model]

    def _call(system_prompt: str, user_payload: str) -> str:
        last_exc: Optional[Exception] = None

        for cand_idx, cand_model in enumerate(candidates):
            delays = (1.5, 3.0) if cand_idx == 0 else (1.0,)
            for attempt in range(len(delays) + 1):
                try:
                    response = client.models.generate_content(
                        model=cand_model,
                        contents=user_payload,
                        config=types.GenerateContentConfig(
                            system_instruction=system_prompt,
                            response_mime_type="application/json",
                        ),
                    )
                    return _clean_json_text(response.text or "{}")
                except Exception as exc:
                    last_exc = exc
                    if not _is_transient_llm_error(exc):
                        # Non-transient error (e.g. invalid model name) -> try next candidate
                        break
                    if attempt < len(delays):
                        logger.warning(
                            "Gemini %s transient error (%s); retrying in %.1fs...",
                            cand_model,
                            exc,
                            delays[attempt],
                        )
                        time.sleep(delays[attempt])
                    else:
                        logger.warning(
                            "Gemini %s still unavailable after retries; trying next fallback...",
                            cand_model,
                        )

        # Last-resort failover to local Ollama if reachable and error was transient (503/429)
        if ollama_fallback_url and last_exc and _is_transient_llm_error(last_exc):
            ok, installed = probe_ollama_models(ollama_fallback_url, timeout=1.0)
            local_model = _pick_best_ollama_model(installed)
            if ok and local_model:
                logger.warning(
                    "All Gemini models returned 503/429; failing over to local Ollama (%s).",
                    local_model,
                )
                return build_ollama_callable(model=local_model, base_url=ollama_fallback_url)(
                    system_prompt, user_payload
                )

        assert last_exc is not None
        raise last_exc

    return _call


def resolve_default_llm_with_info() -> Tuple[Optional[LLMJudgeFn], Dict[str, str]]:
    _load_dotenv_if_present()

    provider = os.getenv("STUDIO_LLM_PROVIDER", "").strip().lower()
    ollama_url = os.getenv("STUDIO_OLLAMA_URL", "[http://127.0.0.1:11434](http://127.0.0.1:11434)")
    gemini_model = os.getenv("STUDIO_GEMINI_MODEL", "gemini-4-hydrogen")

    if provider == "none":
        return None, {"provider": "none", "model": "", "ollama_url": ollama_url}

    if provider == "gemini" or (not provider and os.getenv("GEMINI_API_KEY")):
        if not os.getenv("GEMINI_API_KEY"):
            raise RuntimeError("STUDIO_LLM_PROVIDER=gemini is set, but GEMINI_API_KEY is missing.")
        return (
            build_gemini_callable(model=gemini_model, ollama_fallback_url=ollama_url),
            {"provider": "gemini", "model": gemini_model, "ollama_url": ollama_url},
        )

    if provider == "ollama" or not provider:
        reachable, installed = probe_ollama_models(ollama_url)
        chosen_model = os.getenv("STUDIO_OLLAMA_MODEL") or _pick_best_ollama_model(installed)
        if provider == "ollama" and not chosen_model:
            chosen_model = OLLAMA_RECOMMENDED[0]
        if chosen_model and (reachable or provider == "ollama"):
            return (
                build_ollama_callable(model=chosen_model, base_url=ollama_url),
                {"provider": "ollama", "model": chosen_model, "ollama_url": ollama_url},
            )

    return None, {"provider": "none", "model": "", "ollama_url": ollama_url}


def resolve_default_llm() -> Optional[LLMJudgeFn]:
    fn, _ = resolve_default_llm_with_info()
    return fn


class RuntimeLLMRouter:
    """
    Thread-safe, live-swappable LLM registry shared by FastAPI assist endpoints,
    TrendResearchService, and all LangGraph nodes without restarting the server.
    """

    def __init__(
        self,
        settings_path: Path = Path("data/llm_settings.json"),
        static_llm_fn: Optional[LLMJudgeFn] = None,
        auto_detect: bool = True,
    ) -> None:
        self._lock = threading.Lock()
        self.settings_path = Path(settings_path)
        self._ollama_url = os.getenv("STUDIO_OLLAMA_URL", "[http://127.0.0.1:11434](http://127.0.0.1:11434)")
        self._provider = "none"
        self._model = ""
        self._callable: Optional[LLMJudgeFn] = None

        if static_llm_fn is not None:
            self._provider = "custom"
            self._model = "injected"
            self._callable = static_llm_fn
        elif auto_detect:
            self._init_auto()

    def __call__(self, system_prompt: str, user_payload: str) -> str:
        fn = self.active_callable()
        if fn is None:
            raise RuntimeError("No active LLM configured (provider='none').")
        return fn(system_prompt, user_payload)

    def _init_auto(self) -> None:
        _load_dotenv_if_present()
        saved = self._load_saved_settings()
        if saved and saved.get("provider") in {"gemini", "ollama", "none"}:
            try:
                self.select(
                    provider=saved["provider"],
                    model=saved.get("model", ""),
                    ollama_url=saved.get("ollama_url") or self._ollama_url,
                    persist=False,
                )
                return
            except Exception:
                pass

        try:
            fn, info = resolve_default_llm_with_info()
            self._callable = fn
            self._provider = info.get("provider", "none")
            self._model = info.get("model", "")
            self._ollama_url = info.get("ollama_url", self._ollama_url)
        except Exception:
            self._callable = None
            self._provider = "none"
            self._model = ""

    def _load_saved_settings(self) -> Optional[Dict[str, Any]]:
        if not self.settings_path.is_file():
            return None
        try:
            return json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def _save_settings(self) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "provider": self._provider,
            "model": self._model,
            "ollama_url": self._ollama_url,
        }
        self.settings_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def active_callable(self) -> Optional[LLMJudgeFn]:
        with self._lock:
            return self._callable

    def get_info(self) -> Dict[str, str]:
        with self._lock:
            return {
                "provider": self._provider,
                "model": self._model,
                "ollama_url": self._ollama_url,
            }

    def select(
        self,
        provider: str,
        model: str = "",
        ollama_url: Optional[str] = None,
        persist: bool = True,
    ) -> Dict[str, Any]:
        _load_dotenv_if_present()
        prov = provider.strip().lower()
        if prov not in {"gemini", "ollama", "none"}:
            raise ValueError(f"Unsupported provider '{provider}'. Use 'ollama', 'gemini', or 'none'.")

        with self._lock:
            target_url = (ollama_url or self._ollama_url).strip() or "[http://127.0.0.1:11434](http://127.0.0.1:11434)"
            chosen_model = model.strip()

            if prov == "none":
                self._provider = "none"
                self._model = ""
                self._ollama_url = target_url
                self._callable = None
            elif prov == "gemini":
                if not os.getenv("GEMINI_API_KEY"):
                    raise RuntimeError(
                        "Cannot switch to Gemini: GEMINI_API_KEY is missing from .env or environment."
                    )
                chosen_model = chosen_model or os.getenv("STUDIO_GEMINI_MODEL", "gemini-4-hydrogen")
                self._callable = build_gemini_callable(
                    model=chosen_model,
                    ollama_fallback_url=target_url,
                )
                self._provider = "gemini"
                self._model = chosen_model
                self._ollama_url = target_url
            else:
                reachable, installed = probe_ollama_models(target_url)
                if not chosen_model:
                    chosen_model = _pick_best_ollama_model(installed) or OLLAMA_RECOMMENDED[0]
                self._callable = build_ollama_callable(model=chosen_model, base_url=target_url)
                self._provider = "ollama"
                self._model = chosen_model
                self._ollama_url = target_url
                if not reachable:
                    if persist:
                        self._save_settings()
                    return {
                        "provider": self._provider,
                        "model": self._model,
                        "ollama_url": self._ollama_url,
                        "warning": f"Ollama is not reachable at {target_url}. Start it with `ollama serve`.",
                    }

            if persist:
                self._save_settings()
            return {
                "provider": self._provider,
                "model": self._model,
                "ollama_url": self._ollama_url,
            }

    def list_options(self) -> Dict[str, Any]:
        _load_dotenv_if_present()
        with self._lock:
            info = {
                "provider": self._provider,
                "model": self._model,
                "ollama_url": self._ollama_url,
            }
        ollama_ok, installed = probe_ollama_models(info["ollama_url"])
        return {
            "active": info,
            "providers": [
                {
                    "id": "ollama",
                    "label": "Local (Ollama)",
                    "reachable": ollama_ok,
                    "models": installed,
                    "recommended": OLLAMA_RECOMMENDED,
                },
                {
                    "id": "gemini",
                    "label": "Cloud (Gemini API)",
                    "reachable": bool(os.getenv("GEMINI_API_KEY")),
                    "models": [m["id"] for m in GEMINI_MODELS],
                    "catalog": GEMINI_MODELS,
                },
                {
                    "id": "none",
                    "label": "Offline (No LLM)",
                    "reachable": True,
                    "models": [],
                },
            ],
        }

    def release_local_memory(self) -> None:
        """Unloads active local Ollama weights from unified RAM right before ACE-Step 1.5 renders."""
        with self._lock:
            prov, model, url = self._provider, self._model, self._ollama_url
        if prov == "ollama" and model:
            unload_ollama_model(model=model, base_url=url)
