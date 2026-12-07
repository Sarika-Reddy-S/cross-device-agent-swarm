"""LLMProvider abstraction: OllamaProvider | MockProvider.

The system must never require a cloud LLM. When Ollama is unreachable the
MockProvider takes over with a deterministic rule-based planner so task
decomposition keeps working end-to-end.
"""
from __future__ import annotations

import abc
import json
import re
from typing import Any

import httpx

from ..config import settings


def extract_json_object(raw: str) -> dict[str, Any]:
    """Parse a JSON object from raw LLM output, tolerating markdown fences or prose."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("Empty LLM response")
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            raise
        parsed = json.loads(m.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object from LLM")
    return parsed


class LLMProvider(abc.ABC):
    name: str

    @abc.abstractmethod
    async def complete(self, prompt: str, system: str = "") -> str:
        ...

    @abc.abstractmethod
    async def is_available(self) -> bool:
        ...

    async def complete_json(self, prompt: str, system: str = "") -> dict[str, Any]:
        raw = await self.complete(prompt, system=system)
        return extract_json_object(raw)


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
