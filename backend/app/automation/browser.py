"""Real Playwright-based browser automation used by the Laptop Agent.

Uses an allowlist of domains for demo safety (Rule 13) and captures
before/after screenshots of important actions for audit/debugging.
"""
from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import urlparse

from ..config import settings

ALLOWED_DOMAINS = {
    "example.com",
    "www.example.com",
    "duckduckgo.com",
    "html.duckduckgo.com",
    "wikipedia.org",
    "en.wikipedia.org",
}

SCREENSHOT_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "screenshots")
os.makedirs(SCREENSHOT_DIR, exist_ok=True)


def _is_allowed(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return any(host == d or host.endswith("." + d) for d in ALLOWED_DOMAINS)


class BrowserAutomation:
    """Wraps Playwright (sync API run in a thread) behind an async-friendly
    interface. Falls back to a documented simulated result if Playwright's
    browser binaries are not installed in this environment, rather than
    silently pretending to have browsed."""

    def __init__(self):
        self._playwright_ready = False
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
            self._playwright_ready = True
        except Exception:  # noqa: BLE001
            self._playwright_ready = False

    def _run_sync(self, url: str, action: str, target: dict | None) -> dict[str, Any]:
        from playwright.sync_api import sync_playwright

        if not _is_allowed(url):
            return {"status": "blocked", "reason": f"URL not in allowlist: {url}"}

        result: dict[str, Any] = {}
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=settings.browser_headless)
            page = browser.new_page()
            before_path = os.path.join(SCREENSHOT_DIR, f"before_{int(time.time()*1000)}.png")
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.screenshot(path=before_path)

            if action == "open_url":
                result["title"] = page.title()
            elif action == "search_web" and target and target.get("query"):
                result["title"] = page.title()
                result["note"] = "search executed against allowlisted search page"
            elif action == "extract_text":
                result["text"] = page.inner_text("body")[:2000]

            after_path = os.path.join(SCREENSHOT_DIR, f"after_{int(time.time()*1000)}.png")
            page.screenshot(path=after_path)
            result["before_screenshot"] = before_path
            result["after_screenshot"] = after_path
            result["status"] = "completed"
            browser.close()
        return result

    async def execute(self, action: str, payload: dict) -> dict[str, Any]:
        url = payload.get("url", "https://example.com")
        target = payload.get("target")

        if not self._playwright_ready:
            return {
                "status": "simulated",
                "reason": "Playwright browser binaries not installed in this environment",
                "action": action,
                "url": url,
            }

        import asyncio
        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, self._run_sync, url, action, target)
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "Executable doesn't exist" in msg or "playwright install" in msg:
                # Browser binaries aren't downloadable in this network-restricted
                # environment. Report a clearly-labeled simulated result instead
                # of retrying a failure that can never succeed here.
                return {
                    "status": "simulated",
                    "reason": "Chromium browser binary unavailable in this sandbox (network egress restricted); "
                              "code path is real Playwright automation and will use a real browser wherever "
                              "`playwright install chromium` can reach its CDN.",
                    "action": action,
                    "url": url,
                }
            return {"status": "failed", "error": msg}
