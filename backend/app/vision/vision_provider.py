"""VisionProvider abstraction: OllamaVisionProvider | MockVisionProvider.

The app must never crash because Ollama is unavailable, and the UI must show
which provider is actually in effect (never silently pretend the mock is real).
"""
from __future__ import annotations

import abc
import base64
import logging
from typing import Any

import httpx

from ..config import settings
from ..llm.llm_provider import _model_matches

logger = logging.getLogger("vision.provider")


class VisionProvider(abc.ABC):
    name: str
    reason: str | None = None

    @abc.abstractmethod
    async def describe_image(self, image_bytes: bytes, prompt: str) -> dict[str, Any]:
        ...

    @abc.abstractmethod
    async def is_available(self) -> bool:
        ...


class OllamaVisionProvider(VisionProvider):
    name = "ollama"

    def __init__(self, base_url: str | None = None, model: str | None = None):
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.model = (model or settings.ollama_vision_model).strip()
        self.last_error: str | None = None

    async def check_availability(self) -> tuple[bool, str | None]:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=2.0)) as client:
                r = await client.get(f"{self.base_url}/api/tags")
                if r.status_code != 200:
                    self.last_error = f"Ollama returned HTTP {r.status_code}"
                    return False, self.last_error
                data = r.json()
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

        if not _model_matches(self.model, installed):
            self.last_error = (
                f"Ollama vision model '{self.model}' is not installed "
                f"(available: {', '.join(installed) or 'none'})"
            )
            return False, self.last_error

        self.last_error = None
        return True, None

    async def is_available(self) -> bool:
        ok, _ = await self.check_availability()
        return ok

    async def describe_image(self, image_bytes: bytes, prompt: str) -> dict[str, Any]:
        b64 = base64.b64encode(image_bytes).decode()
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0)) as client:
            r = await client.post(
                f"{self.base_url}/api/generate",
                json={"model": self.model, "prompt": prompt, "images": [b64], "stream": False},
            )
            r.raise_for_status()
            data = r.json()
            return {"provider": self.name, "text": data.get("response", "")}


class MockVisionProvider(VisionProvider):
    name = "mock"

    def __init__(self, reason: str = "local vision model unavailable"):
        self.reason = reason

    async def is_available(self) -> bool:
        return True

    async def describe_image(self, image_bytes: bytes, prompt: str) -> dict[str, Any]:
        return {
            "provider": self.name,
            "text": (
                "[MOCK VISION] Simulated description for a document image. "
                f"Reason: {self.reason}."
            ),
        }


async def get_vision_provider() -> VisionProvider:
    if settings.demo_mode:
        return MockVisionProvider(reason="DEMO_MODE=true")
    ollama = OllamaVisionProvider()
    ok, reason = await ollama.check_availability()
    if ok:
        return ollama
    logger.info("Vision falling back to MockVisionProvider: %s", reason)
    return MockVisionProvider(reason=reason or "Ollama vision model unavailable")
