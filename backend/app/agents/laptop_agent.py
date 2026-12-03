"""Laptop Agent: real Playwright browser automation, with DOM-first actions
and screenshot capture before/after important steps."""
from __future__ import annotations

from .base_agent import BaseAgent
from ..automation.browser import BrowserAutomation


class LaptopAgent(BaseAgent):
    agent_type = "laptop"
    capabilities = ["open_url", "search_web", "screenshot", "read_page", "click", "type", "extract_text"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.browser = BrowserAutomation()

    async def execute_action(self, action: str, payload: dict) -> dict:
        if action == "search_web":
            payload = {**payload, "url": payload.get("url", "https://en.wikipedia.org/wiki/Special:Search")}
        return await self.browser.execute(action, payload)
