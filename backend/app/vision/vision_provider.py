"""VisionProvider abstraction: LocalVisionProvider (Ollama) | MockVisionProvider.

The app must never crash because Ollama is unavailable, and the UI must show
which provider is actually in effect (never silently pretend the mock is real).
"""
from __future__ import annotations

import abc
import base64
from typing import Any

import httpx

from ..config import settings


class VisionProvider(abc.ABC):
    name: str

    @abc.abstractmethod
    async def describe_image(self, image_bytes: bytes, prompt: str) -> dict[str, Any]:
        ...

    @abc.abstractmethod
    async def is_available(self) -> bool:
        ...


class OllamaVisionProvider(VisionProvider):
    name = "ollama"

    def __init__(self):
        self.base_url = settings.ollama_base_url
        self.model = settings.ollama_vision_model

    async def is_available(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                r = await client.get(f"{self.base_url}/api/tags")
                return r.status_code == 200
        except Exception:  # noqa: BLE001
            return False

    async def describe_image(self, image_bytes: bytes, prompt: str) -> dict[str, Any]:
        b64 = base64.b64encode(image_bytes).decode()
        async with httpx.AsyncClient(timeout=60.0) as client:
            r = await client.post(
                f"{self.base_url}/api/generate",
                json={"model": self.model, "prompt": prompt, "images": [b64], "stream": False},
            )
            r.raise_for_status()
            data = r.json()
            return {"provider": self.name, "text": data.get("response", "")}


class MockVisionProvider(VisionProvider):
    name = "mock"

    async def is_available(self) -> bool:
        return True

    async def describe_image(self, image_bytes: bytes, prompt: str) -> dict[str, Any]:
        return {
            "provider": self.name,
            "text": (
                "[MOCK VISION] Simulated description for a document image. "
                "Real local-vision inference was unavailable in this environment."
            ),
        }


async def get_vision_provider() -> VisionProvider:
    ollama = OllamaVisionProvider()
    if not settings.demo_mode and await ollama.is_available():
        return ollama
    return MockVisionProvider()
