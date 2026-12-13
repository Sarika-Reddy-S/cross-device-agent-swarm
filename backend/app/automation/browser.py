"""Real Playwright-based browser automation used by the Laptop Agent.

Uses an allowlist of domains for demo safety and captures before/after
screenshots of important actions for audit/debugging.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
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
    if not url or url == "about:blank":
        return True if url == "about:blank" else False
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    host = parsed.netloc.lower().split(":")[0]
    return any(host == d or host.endswith("." + d) for d in ALLOWED_DOMAINS)


class BrowserAutomation:
    """Wraps Playwright sync API on a dedicated single-thread executor so
    browser state persists cleanly across actions and closes on shutdown.
    Falls back to a documented simulated result if Playwright's browser
    binaries are not installed in the environment."""

    def __init__(self):
        self._playwright_ready = False
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
            self._playwright_ready = True
        except Exception:  # noqa: BLE001
            self._playwright_ready = False
        self._executor: ThreadPoolExecutor | None = None
        self._pw = None
        self._browser = None
        self._page = None

    def _ensure_executor(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="playwright-worker")
        return self._executor

    def _ensure_page(self):
        from playwright.sync_api import sync_playwright

        if self._pw is None:
            self._pw = sync_playwright().start()
        if self._browser is None or not self._browser.is_connected():
            self._browser = self._pw.chromium.launch(headless=settings.browser_headless)
            self._page = None
        if self._page is None or self._page.is_closed():
            self._page = self._browser.new_page()
        return self._page

    def _close_sync(self):
        try:
            if self._page is not None and not self._page.is_closed():
                self._page.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._browser is not None:
                self._browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:  # noqa: BLE001
            pass
        self._page = None
        self._browser = None
        self._pw = None

    def close(self):
        if self._executor is not None:
            try:
                self._executor.submit(self._close_sync).result(timeout=5)
            except Exception:  # noqa: BLE001
                pass
            self._executor.shutdown(wait=False)
            self._executor = None

    def _shot(self, page, prefix: str) -> str:
        os.makedirs(SCREENSHOT_DIR, exist_ok=True)
        path = os.path.join(SCREENSHOT_DIR, f"{prefix}_{int(time.time() * 1000)}.png")
        page.screenshot(path=path)
        return path

    def _check_nav_url(self, url: str) -> dict[str, Any] | None:
        if not _is_allowed(url):
            return {"status": "blocked", "reason": f"URL not in allowlist: {url}", "url": url}
        return None

    def _run_sync(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        timeout_ms = int(payload.get("timeout_ms", 20000))
        explicit_url = payload.get("url")
        if explicit_url is not None:
            blocked = self._check_nav_url(explicit_url)
            if blocked:
                return blocked

        page = self._ensure_page()
        result: dict[str, Any] = {"action": action}

        # Navigate if URL is supplied, or default URL for open_url/search_web when no page loaded
        if explicit_url:
            page.goto(explicit_url, wait_until="domcontentloaded", timeout=timeout_ms)
        elif action in ("open_url",):
            default_url = "https://example.com"
            page.goto(default_url, wait_until="domcontentloaded", timeout=timeout_ms)
        elif action == "search_web":
            default_search = "https://en.wikipedia.org/wiki/Special:Search"
            page.goto(default_search, wait_until="domcontentloaded", timeout=timeout_ms)
        elif action == "navigate":
            return {"status": "failed", "error": "navigate requires a 'url' in payload"}
        elif page.url == "about:blank":
            return {"status": "failed", "error": f"action '{action}' requires an open page or 'url' in payload"}

        blocked_after_nav = self._check_nav_url(page.url)
        if blocked_after_nav:
            page.goto("about:blank")
            return blocked_after_nav

        before_path = self._shot(page, "before")

        if action in ("open_url", "navigate"):
            result["title"] = page.title()
            result["url"] = page.url

        elif action == "search_web":
            target = payload.get("target") if isinstance(payload.get("target"), dict) else {}
            query = (payload.get("query") or target.get("query") or payload.get("text") or "").strip()
            if not query:
                return {"status": "failed", "error": "search_web requires a non-empty 'query'"}

            selector = payload.get("selector")
            search_selectors = (
                [selector] if selector else [
                    "input#searchInput",
                    "input[name='search']",
                    "input[name='q']",
                    "input[type='search']",
                    "input[type='text']",
                ]
            )
            entered = False
            for sel in search_selectors:
                loc_group = page.locator(sel)
                chosen = loc_group.first
                count = chosen.count()
                if isinstance(count, int) and count > 0:
                    group_count = loc_group.count()
                    if isinstance(group_count, int) and group_count > 1:
                        for idx in range(min(group_count, 5)):
                            cand = loc_group.nth(idx)
                            try:
                                if cand.is_visible():
                                    chosen = cand
                                    break
                            except Exception:  # noqa: BLE001
                                break
                    chosen.fill(query, timeout=timeout_ms)
                    chosen.press("Enter", timeout=timeout_ms)
                    page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
                    entered = True
                    break
            if not entered:
                return {"status": "failed", "error": f"Could not locate search input on {page.url}"}

            blocked_redirect = self._check_nav_url(page.url)
            if blocked_redirect:
                page.goto("about:blank")
                return blocked_redirect

            result["query"] = query
            result["title"] = page.title()
            result["url"] = page.url
            result["text"] = page.inner_text("body")[:2000]

        elif action == "click":
            selector = payload.get("selector")
            text_target = payload.get("text")
            if selector:
                page.locator(selector).first.click(timeout=timeout_ms)
            elif text_target:
                page.get_by_text(str(text_target)).first.click(timeout=timeout_ms)
            else:
                return {"status": "failed", "error": "click requires 'selector' or 'text'"}
            try:
                page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 5000))
            except Exception:  # noqa: BLE001
                pass
            blocked_redirect = self._check_nav_url(page.url)
            if blocked_redirect:
                page.goto("about:blank")
                return blocked_redirect
            result["clicked"] = selector or text_target
            result["title"] = page.title()
            result["url"] = page.url

        elif action == "type":
            selector = payload.get("selector") or payload.get("field")
            text = payload.get("text")
            if not selector or text is None:
                return {"status": "failed", "error": "type requires 'selector' and 'text'"}
            loc = page.locator(selector).first
            loc.fill(str(text), timeout=timeout_ms)
            if payload.get("submit"):
                loc.press("Enter", timeout=timeout_ms)
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 5000))
                except Exception:  # noqa: BLE001
                    pass
            result["typed"] = str(text)
            result["selector"] = selector
            result["title"] = page.title()
            result["url"] = page.url

        elif action == "select":
            selector = payload.get("selector")
            if not selector:
                return {"status": "failed", "error": "select requires 'selector'"}
            loc = page.locator(selector).first
            if "value" in payload:
                selected = loc.select_option(value=str(payload["value"]), timeout=timeout_ms)
            elif "label" in payload:
                selected = loc.select_option(label=str(payload["label"]), timeout=timeout_ms)
            else:
                return {"status": "failed", "error": "select requires 'value' or 'label'"}
            result["selected"] = selected
            result["title"] = page.title()
            result["url"] = page.url

        elif action in ("read_page", "extract_text"):
            selector = payload.get("selector") or "body"
            result["title"] = page.title()
            result["url"] = page.url
            result["text"] = page.inner_text(selector, timeout=timeout_ms)[:4000]

        elif action in ("take_screenshot", "screenshot"):
            result["title"] = page.title()
            result["url"] = page.url
            result["screenshot"] = before_path

        elif action == "go_back":
            resp = page.go_back(wait_until="domcontentloaded", timeout=timeout_ms)
            if resp is None:
                return {"status": "failed", "error": "No previous page in browser history"}
            blocked_back = self._check_nav_url(page.url)
            if blocked_back:
                page.goto("about:blank")
                return blocked_back
            result["title"] = page.title()
            result["url"] = page.url

        else:
            return {"status": "failed", "error": f"unsupported browser action: {action}"}

        after_path = self._shot(page, "after")
        result["before_screenshot"] = before_path
        result["after_screenshot"] = after_path
        result.setdefault("screenshot", after_path)
        result["status"] = "completed"
        result["mode"] = "real"
        result["execution_mode"] = "REAL"
        return result

    async def execute(self, action: str, payload: dict) -> dict[str, Any]:
        url = payload.get("url")
        if url is not None and not _is_allowed(url):
            return {"status": "blocked", "reason": f"URL not in allowlist: {url}", "url": url}

        require_real = bool(payload.get("require_real")) or (not settings.demo_mode)

        if not self._playwright_ready:
            if require_real:
                return {
                    "status": "failed",
                    "mode": "unavailable",
                    "execution_mode": "REAL",
                    "error": "Playwright browser binaries not installed; refusing simulated fallback",
                    "action": action,
                }
            return {
                "status": "simulated",
                "mode": "simulated",
                "execution_mode": "DEMO",
                "reason": "Playwright browser binaries not installed in this environment",
                "action": action,
                "url": url or "https://example.com",
            }

        loop = asyncio.get_running_loop()
        executor = self._ensure_executor()
        try:
            return await loop.run_in_executor(executor, self._run_sync, action, payload)
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "Executable doesn't exist" in msg or "playwright install" in msg:
                if require_real:
                    return {
                        "status": "failed",
                        "mode": "unavailable",
                        "execution_mode": "REAL",
                        "error": "Chromium browser binary unavailable; refusing simulated fallback",
                        "action": action,
                    }
                return {
                    "status": "simulated",
                    "mode": "simulated",
                    "execution_mode": "DEMO",
                    "reason": "Chromium browser binary unavailable in this environment; "
                              "code path is real Playwright automation and will use a real browser "
                              "after `playwright install chromium`.",
                    "action": action,
                    "url": url or "https://example.com",
                }
            return {"status": "failed", "error": msg, "action": action}
