"""PyAutoGUI-based desktop interaction — used only where a genuine desktop
UI action is required and no DOM/ADB path exists. Requires a display; in
headless server environments it reports unavailable rather than crashing."""
from __future__ import annotations

import os
import tempfile
import time
from typing import Any


def _default_screenshot_dir() -> str:
    env_dir = os.environ.get("SCREENSHOT_DIR")
    if env_dir:
        os.makedirs(env_dir, exist_ok=True)
        return env_dir
    base = os.path.join(os.path.dirname(__file__), "..", "..", "screenshots")
    try:
        os.makedirs(base, exist_ok=True)
        return os.path.abspath(base)
    except OSError:
        tmp = os.path.join(tempfile.gettempdir(), "agent_swarm_screenshots")
        os.makedirs(tmp, exist_ok=True)
        return tmp


class DesktopAutomation:
    def __init__(self, screenshot_dir: str | None = None):
        self.screenshot_dir = screenshot_dir or _default_screenshot_dir()
        try:
            import pyautogui  # noqa: F401
            self._available = True
        except Exception:  # noqa: BLE001
            self._available = False

    async def execute(self, action: str, payload: dict) -> dict[str, Any]:
        if not self._available:
            return {
                "status": "unavailable",
                "reason": "No display / PyAutoGUI not usable in this environment",
                "action": action,
            }
        import pyautogui

        normalized = action.removeprefix("desktop_")
        try:
            if normalized == "screenshot":
                os.makedirs(self.screenshot_dir, exist_ok=True)
                path = os.path.join(self.screenshot_dir, f"desktop_screenshot_{int(time.time() * 1000)}.png")
                img = pyautogui.screenshot()
                img.save(path)
                return {"status": "completed", "screenshot": path}
            if normalized == "click":
                if "x" not in payload or "y" not in payload:
                    return {"status": "failed", "error": "desktop_click requires numeric x and y coordinates"}
                pyautogui.click(int(payload["x"]), int(payload["y"]))
                return {"status": "completed", "x": int(payload["x"]), "y": int(payload["y"])}
            if normalized in ("type", "type_text"):
                text = payload.get("text")
                if not isinstance(text, str) or not text:
                    return {"status": "failed", "error": "desktop_type requires non-empty text"}
                pyautogui.typewrite(text)
                return {"status": "completed", "typed_length": len(text)}
            return {"status": "failed", "error": f"unsupported desktop action: {action}"}
        except Exception as exc:  # noqa: BLE001
            return {"status": "failed", "error": str(exc)}
