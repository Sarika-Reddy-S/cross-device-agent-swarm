"""LLMProvider abstraction: OllamaProvider | MockProvider.

The system must never require a cloud LLM. In production (DEMO_MODE=false),
OllamaProvider is selected whenever Ollama is reachable and the configured
model is installed. When Ollama or the model is unavailable, MockProvider is
selected as an explicit fallback with a clear diagnostic reason.
"""
from __future__ import annotations

import abc
import json
import logging
import re
from typing import Any

import httpx

from ..config import settings

logger = logging.getLogger("llm")

_FENCE_RE = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.DOTALL | re.IGNORECASE)


def _model_matches(configured: str, installed_names: list[str]) -> bool:
    target = (configured or "").strip()
    if not target:
        return False
    if target in installed_names:
        return True
    if ":" not in target and f"{target}:latest" in installed_names:
        return True
    return False


def extract_json_object(raw: str) -> dict[str, Any]:
    """Parse a JSON object from raw LLM output, tolerating markdown fences or prose."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("Empty LLM response")

    # Prefer extracting content inside a markdown code fence even if prose surrounds it.
    fence_match = _FENCE_RE.search(text)
    if fence_match:
        fenced = fence_match.group(1).strip()
        if fenced:
            try:
                parsed = json.loads(fenced)
                if not isinstance(parsed, dict):
                    raise ValueError("Expected JSON object from LLM")
                return parsed
            except json.JSONDecodeError:
                text = fenced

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
            raise ValueError("No valid JSON object found in LLM response")
        parsed = json.loads(m.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object from LLM")
    return parsed


class LLMProvider(abc.ABC):
    name: str
    reason: str | None = None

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

    def __init__(self, base_url: str | None = None, model: str | None = None):
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = (model or settings.ollama_model).strip()
        self.last_error: str | None = None
        self.available_models: list[str] = []

    async def check_availability(self) -> tuple[bool, str | None]:
        """Verify Ollama HTTP connectivity AND that the configured model is installed."""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=2.0)) as client:
                r = await client.get(f"{self.base_url}/api/tags")
                if r.status_code != 200:
                    self.last_error = f"Ollama at {self.base_url} returned HTTP {r.status_code}"
                    return False, self.last_error
                data = r.json()
        except httpx.TimeoutException:
            self.last_error = f"Ollama timed out at {self.base_url}"
            return False, self.last_error
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"Ollama unreachable at {self.base_url}: {exc}"
            return False, self.last_error

        models = data.get("models") if isinstance(data, dict) else None
        installed: list[str] = []
        if isinstance(models, list):
            for entry in models:
                if isinstance(entry, dict):
                    name = entry.get("name") or entry.get("model")
                    if isinstance(name, str) and name.strip():
                        installed.append(name.strip())
        self.available_models = installed

        if not _model_matches(self.model, installed):
            avail_str = ", ".join(installed) if installed else "none"
            self.last_error = (
                f"Ollama model '{self.model}' is not installed "
                f"(available: {avail_str}). Run: ollama pull {self.model}"
            )
            return False, self.last_error

        self.last_error = None
        return True, None

    async def is_available(self) -> bool:
        ok, _ = await self.check_availability()
        return ok

    async def complete(self, prompt: str, system: str = "") -> str:
        timeout = httpx.Timeout(60.0, connect=5.0)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                r = await client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": prompt,
                        "system": system,
                        "stream": False,
                        "options": {"temperature": 0.1},
                    },
                )
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text.strip()
            if exc.response.status_code == 404 or "not found" in detail.lower():
                raise RuntimeError(
                    f"Ollama model '{self.model}' is missing or unavailable at {self.base_url}: {detail}"
                ) from exc
            raise RuntimeError(
                f"Ollama returned HTTP {exc.response.status_code}: {detail}"
            ) from exc
        except httpx.TimeoutException as exc:
            raise RuntimeError(
                f"Ollama timed out generating response with model '{self.model}'"
            ) from exc
        except httpx.RequestError as exc:
            raise RuntimeError(
                f"Failed to connect to Ollama at {self.base_url}: {exc}"
            ) from exc

        response = data.get("response", "") if isinstance(data, dict) else ""
        if not isinstance(response, str) or not response.strip():
            raise RuntimeError(f"Ollama model '{self.model}' returned an empty response")
        return response


class MockProvider(LLMProvider):
    """Deterministic keyword-based planner fallback — no network calls, always available."""

    name = "mock"

    def __init__(self, reason: str = "deterministic rule-based fallback"):
        self.reason = reason

    async def is_available(self) -> bool:
        return True

    async def complete(self, prompt: str, system: str = "") -> str:
        return json.dumps({"note": "mock provider: see planner/task_decomposer.py for real logic"})


async def get_llm_provider() -> LLMProvider:
    if settings.demo_mode:
        return MockProvider(reason="DEMO_MODE=true")
    ollama = OllamaProvider()
    if await ollama.is_available():
        return ollama
    reason = ollama.last_error or "Ollama unavailable"
    logger.warning("Falling back to MockProvider: %s", reason)
    return MockProvider(reason=reason)
