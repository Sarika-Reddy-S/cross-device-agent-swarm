"""
LLMProvider abstraction:

    LLMProvider
        +-- OllamaProvider   (real local inference via Ollama)
        +-- MockProvider     (deterministic canned responses, used when
                               Ollama is unreachable, so the system never
                               depends on a cloud LLM and never crashes)
"""
from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger("agent_swarm.llm")


class LLMProvider(ABC):
    name: str = "base"
    mode: str = "unknown"

    @abstractmethod
    def is_available(self) -> bool: ...

    @abstractmethod
    def complete(self, prompt: str, system: str | None = None) -> str: ...

    def complete_json(self, prompt: str, system: str | None = None) -> dict[str, Any]:
        """Ask the model for JSON-only output and parse it defensively."""
        raw = self.complete(prompt, system=system)
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            logger.warning("LLM did not return valid JSON, returning empty dict")
            return {}


class OllamaProvider(LLMProvider):
    name = "ollama"
    mode = "real"

    def __init__(self, base_url: str | None = None, model: str | None = None):
        settings = get_settings()
        self.base_url = base_url or settings.OLLAMA_BASE_URL
        self.model = model or settings.OLLAMA_MODEL

    def is_available(self) -> bool:
        try:
            resp = httpx.get(f"{self.base_url}/api/tags", timeout=1.5)
            return resp.status_code == 200
        except Exception:
            return False

    def complete(self, prompt: str, system: str | None = None) -> str:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "system": system or "",
            "stream": False,
        }
        resp = httpx.post(f"{self.base_url}/api/generate", json=payload, timeout=60)
        resp.raise_for_status()
        return resp.json().get("response", "")


class MockProvider(LLMProvider):
    """
    Deterministic mock used for demo mode / when Ollama is unavailable.
    Rule-based rather than random, so behaviour is reproducible and
    honestly labelled as a mock everywhere in the UI/logs.
    """
    name = "mock"
    mode = "mock"

    def is_available(self) -> bool:
        return True

    def complete(self, prompt: str, system: str | None = None) -> str:
        return f"[MOCK RESPONSE] Acknowledged prompt of {len(prompt)} chars."


def get_llm_provider() -> LLMProvider:
    ollama = OllamaProvider()
    if ollama.is_available():
        logger.info("Using OllamaProvider (model=%s)", ollama.model)
        return ollama
    logger.warning("Ollama unavailable at %s -> falling back to MockProvider", ollama.base_url)
    return MockProvider()
