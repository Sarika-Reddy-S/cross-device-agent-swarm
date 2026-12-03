"""PyAutoGUI-based desktop interaction — used only where a genuine desktop
UI action is required and no DOM/ADB path exists. Requires a display; in
headless server environments (like this one) it reports unavailable rather
than crashing the process, per the error-handling rules."""
from __future__ import annotations

from typing import Any


class DesktopAutomation:
    def __init__(self):
        try:
            import pyautogui  # noqa: F401
            self._available = True
        except Exception:  # noqa: BLE001
            self._available = False

    async def execute(self, action: str, payload: dict) -> dict[str, Any]:
        if not self._available:
            return {
                "status": "unavailable",
                "reason": "No display / PyAutoGUI not usable in this headless environment",
                "action": action,
            }
        import pyautogui

        if action == "screenshot":
            img = pyautogui.screenshot()
            path = "/tmp/desktop_screenshot.png"
            img.save(path)
            return {"status": "completed", "screenshot": path}
        if action == "click" and "x" in payload and "y" in payload:
            pyautogui.click(payload["x"], payload["y"])
            return {"status": "completed"}
        if action == "type_text" and "text" in payload:
            pyautogui.typewrite(payload["text"])
            return {"status": "completed"}
        return {"status": "failed", "error": f"unsupported desktop action: {action}"}
