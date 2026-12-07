"""Laptop Agent: real Playwright browser automation (with DOM-first actions
and before/after screenshots) plus PyAutoGUI desktop actions."""
from __future__ import annotations

from .base_agent import BaseAgent
from ..automation.browser import BrowserAutomation
from ..automation.desktop import DesktopAutomation


class LaptopAgent(BaseAgent):
    agent_type = "laptop"
    capabilities = [
        "open_url",
        "navigate",
        "search_web",
        "take_screenshot",
        "read_page",
        "extract_text",
        "click",
        "type",
        "select",
        "go_back",
        "find_file",
        "read_file",
        "desktop_screenshot",
        "desktop_click",
        "desktop_type",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.browser = BrowserAutomation()
        self.desktop = DesktopAutomation()

    async def stop(self):
        self.browser.close()
        await super().stop()

    async def execute_action(self, action: str, payload: dict) -> dict:
        if action.startswith("desktop_") or action in ("find_file", "read_file"):
            return await self.desktop.execute(action, payload)
        if action == "search_web":
            payload = {**payload, "url": payload.get("url", "https://en.wikipedia.org/wiki/Special:Search")}
        return await self.browser.execute(action, payload)
