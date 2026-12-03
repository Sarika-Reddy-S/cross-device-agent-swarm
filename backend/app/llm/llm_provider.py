"""LLMProvider abstraction: OllamaProvider | MockProvider.

The system must never require a cloud LLM. When Ollama is unreachable the
MockProvider takes over with a deterministic rule-based planner so task
decomposition keeps working end-to-end.
"""
from __future__ import annotations

import abc
import json
from typing import Any

import httpx

from ..config import settings


class LLMProvider(abc.ABC):
    name: str

    @abc.abstractmethod
    async def complete(self, prompt: str, system: str = "") -> str:
        ...

    @abc.abstractmethod
    async def is_available(self) -> bool:
        ...


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self):
        self.base_url = settings.ollama_base_url
        self.model = settings.ollama_model

    async def is_available(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"{self.base_url}/api/tags")
                return r.status_code == 200
        except Exception:  # noqa: BLE001
            return False

    async def complete(self, prompt: str, system: str = "") -> str:
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                f"{self.base_url}/api/generate",
                json={"model": self.model, "prompt": prompt, "system": system, "stream": False},
            )
            r.raise_for_status()
            return r.json().get("response", "")


class MockProvider(LLMProvider):
    """Deterministic keyword-based planner — no network calls, always available."""

    name = "mock"

    async def is_available(self) -> bool:
        return True

    async def complete(self, prompt: str, system: str = "") -> str:
        return json.dumps({"note": "mock provider: see planner/task_decomposer.py for real logic"})


async def get_llm_provider() -> LLMProvider:
    ollama = OllamaProvider()
    if not settings.demo_mode and await ollama.is_available():
        return ollama
    return MockProvider()
