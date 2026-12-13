"""Laptop Agent: real Playwright browser automation (with DOM-first actions
and before/after screenshots) plus desktop filesystem and GUI actions."""
from __future__ import annotations

from .base_agent import BaseAgent
from ..automation.browser import BrowserAutomation
from ..automation.desktop import DesktopAutomation
from ..planner.action_planner import ALLOWED_ACTIONS

_DESKTOP_ACTIONS = {"find_file", "read_file", "write_file", "create_file", "list_dir", "move_file"}


class LaptopAgent(BaseAgent):
    agent_type = "laptop"
    capabilities = sorted(ALLOWED_ACTIONS["laptop"])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.browser = BrowserAutomation()
        self.desktop = DesktopAutomation()

    async def stop(self):
        self.browser.close()
        await super().stop()

    async def execute_action(self, action: str, payload: dict) -> dict:
        if action not in ALLOWED_ACTIONS["laptop"]:
            raise RuntimeError(f"Unsupported laptop action '{action}'")
        if action.startswith("desktop_") or action in _DESKTOP_ACTIONS:
            return await self.desktop.execute(action, payload)
        if action == "search_web":
            payload = {**payload, "url": payload.get("url", "https://en.wikipedia.org/wiki/Special:Search")}
        return await self.browser.execute(action, payload)
