"""Android automation via ADB, with a full Mobile Simulator fallback so the
Document -> Android Form workflow can be demonstrated with zero hardware.

The simulator maintains an in-memory UI state machine (home -> app -> form ->
success) that real actions (tap/type/back/home) mutate, so the dashboard can
render a believable, clearly-labeled simulated device.

New: resolves ADB path from config, supports swipe/find_element, Windows-safe
screenshot paths.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
from typing import Any

logger = logging.getLogger("agent_swarm.android")


def _get_adb_cmd() -> str | None:
    """Returns the resolved adb binary path."""
    from ..config import settings
    return settings.get_adb_path()


def _adb_available() -> bool:
    return _get_adb_cmd() is not None


def _run_adb(*args: str, timeout: int = 10) -> subprocess.CompletedProcess:
    """Run an adb command using the resolved binary."""
    adb = _get_adb_cmd()
    if not adb:
        raise RuntimeError("ADB binary not found")
    return subprocess.run([adb, *args], capture_output=True, text=True, timeout=timeout)


def list_devices() -> list[str]:
    if not _adb_available():
        return []
    try:
        out = _run_adb("devices")
        lines = [l for l in out.stdout.splitlines()[1:] if l.strip()]
        devices = []
        for line in lines:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                devices.append(parts[0])
        return devices
    except Exception:  # noqa: BLE001
        return []


def get_device_info(device_id: str) -> dict[str, Any]:
    """Get information about a connected Android device."""
    info: dict[str, Any] = {"device_id": device_id}
    try:
        model = _run_adb("-s", device_id, "shell", "getprop", "ro.product.model")
        info["model"] = model.stdout.strip()
        brand = _run_adb("-s", device_id, "shell", "getprop", "ro.product.brand")
        info["brand"] = brand.stdout.strip()
        version = _run_adb("-s", device_id, "shell", "getprop", "ro.build.version.release")
        info["android_version"] = version.stdout.strip()
        size = _run_adb("-s", device_id, "shell", "wm", "size")
        info["screen_size"] = size.stdout.strip()
    except Exception as e:
        info["error"] = str(e)
    return info


class MobileSimulator:
    """A believable, clearly-labeled fake Android device."""

    SCREENS = ["home", "app_launcher", "student_form", "success"]

    def __init__(self):
        self.screen = "home"
        self.form_fields: dict[str, str] = {}
        self.log: list[str] = []

    def _emit(self, msg: str):
        self.log.append(msg)

    def launch_app(self, app_name: str = "StudentRegistration") -> dict[str, Any]:
        self.screen = "student_form"
        self.form_fields = {}
        self._emit(f"Launched app: {app_name}")
        return {"screen": self.screen}

    def tap(self, target: str) -> dict[str, Any]:
        self._emit(f"Tapped: {target}")
        if target.lower() in ("submit", "submit button"):
            missing = [f for f in ("name", "roll_number", "college", "branch") if not self.form_fields.get(f)]
            if missing:
                return {"screen": self.screen, "status": "failed", "missing_fields": missing}
            self.screen = "success"
        return {"screen": self.screen}

    def type_text(self, field: str, text: str) -> dict[str, Any]:
        self.form_fields[field] = text
        self._emit(f"Typed into {field}: {text}")
        return {"screen": self.screen, "form_fields": dict(self.form_fields)}

    def swipe(self, x1: int = 500, y1: int = 1500, x2: int = 500, y2: int = 500) -> dict[str, Any]:
        self._emit(f"Swiped: ({x1},{y1}) -> ({x2},{y2})")
        return {"screen": self.screen}

    def back(self) -> dict[str, Any]:
        self.screen = "app_launcher"
        return {"screen": self.screen}

    def home(self) -> dict[str, Any]:
        self.screen = "home"
        return {"screen": self.screen}

    def find_element(self, selector: str) -> dict[str, Any]:
        self._emit(f"Find element: {selector}")
        return {"screen": self.screen, "found": True, "selector": selector}

    def verify_screen(self) -> dict[str, Any]:
        return {
            "screen": self.screen,
            "verified": self.screen == "success",
            "form_fields": dict(self.form_fields),
        }

    def state(self) -> dict[str, Any]:
        return {"screen": self.screen, "form_fields": dict(self.form_fields), "log": self.log[-10:]}


_simulator = MobileSimulator()


def get_simulator() -> MobileSimulator:
    return _simulator


class AndroidAutomation:
    def __init__(self):
        self.devices: list[str] = []
        self.real_device = False
        self.simulator = get_simulator()
        self._real_fields: dict[str, str] = {}
        self.refresh_devices()

    def refresh_devices(self):
        """Re-check for connected devices (dynamic — USB devices can appear/disappear)."""
        previous = list(self.devices)
        self.devices = list_devices()
        self.real_device = bool(self.devices)
        if self.devices != previous:
            if self.real_device:
                logger.info("Real Android device(s) detected: %s", self.devices)
            else:
                logger.info("No Android devices detected, using Mobile Simulator")

    async def execute(self, action: str, payload: dict) -> dict[str, Any]:
        self.refresh_devices()
        if self.real_device:
            return await self._execute_real(action, payload)
        return self._execute_simulated(action, payload)

    async def _execute_real(self, action: str, payload: dict) -> dict[str, Any]:
        device = self.devices[0]
        screenshots_dir = os.path.join(os.path.dirname(__file__), "..", "..", "screenshots")
        os.makedirs(screenshots_dir, exist_ok=True)
        try:
            if action == "screenshot":
                import time
                path = os.path.join(screenshots_dir, f"android_screenshot_{int(time.time())}.png")
                result = _run_adb("-s", device, "exec-out", "screencap", "-p")
                with open(path, "wb") as f:
                    f.write(result.stdout.encode("latin-1") if isinstance(result.stdout, str) else result.stdout)
                return {"status": "completed", "screenshot": path, "device": device, "mode": "real"}
            if action == "launch_app":
                pkg = payload.get("package", "com.example.studentregistration")
                self._real_fields = {}
                _run_adb("-s", device, "shell", "monkey", "-p", pkg, "1")
                return {"status": "completed", "device": device, "mode": "real"}
            if action == "tap":
                if "x" in payload and "y" in payload:
                    _run_adb("-s", device, "shell", "input", "tap",
                             str(payload["x"]), str(payload["y"]))
                elif "target" in payload:
                    # For named targets, use simulator logic for coordinate mapping
                    return self._execute_simulated(action, payload)
                return {"status": "completed", "device": device, "mode": "real"}
            if action == "type_text" and "text" in payload:
                text = payload["text"]
                field = payload.get("field", "unknown")
                self._real_fields[field] = text
                adb_text = text.replace(" ", "%s")
                _run_adb("-s", device, "shell", "input", "text", adb_text)
                return {
                    "status": "completed",
                    "device": device,
                    "mode": "real",
                    "field": field,
                    "text": text,
                    "form_fields": dict(self._real_fields),
                }
            if action == "swipe":
                x1 = str(payload.get("x1", 500))
                y1 = str(payload.get("y1", 1500))
                x2 = str(payload.get("x2", 500))
                y2 = str(payload.get("y2", 500))
                _run_adb("-s", device, "shell", "input", "swipe", x1, y1, x2, y2)
                return {"status": "completed", "device": device, "mode": "real"}
            if action == "back":
                _run_adb("-s", device, "shell", "input", "keyevent", "4")
                return {"status": "completed", "device": device, "mode": "real"}
            if action == "home":
                _run_adb("-s", device, "shell", "input", "keyevent", "3")
                return {"status": "completed", "device": device, "mode": "real"}
            if action == "find_element":
                # Use uiautomator dump for element finding
                _run_adb("-s", device, "shell", "uiautomator", "dump", "/sdcard/ui_dump.xml")
                result = _run_adb("-s", device, "shell", "cat", "/sdcard/ui_dump.xml")
                selector = payload.get("selector", "")
                found = selector.lower() in result.stdout.lower() if result.stdout else False
                return {"status": "completed", "found": found, "device": device, "mode": "real"}
            if action == "verify_screen":
                import time
                path = os.path.join(screenshots_dir, f"android_verify_{int(time.time())}.png")
                try:
                    shot = _run_adb("-s", device, "exec-out", "screencap", "-p")
                    raw = shot.stdout.encode("latin-1") if isinstance(shot.stdout, str) else shot.stdout
                    if raw:
                        with open(path, "wb") as f:
                            f.write(raw)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("ADB screenshot for verification failed: %s", exc)
                    path = None
                dump_text = ""
                try:
                    _run_adb("-s", device, "shell", "uiautomator", "dump", "/sdcard/ui_dump.xml")
                    dumped = _run_adb("-s", device, "shell", "cat", "/sdcard/ui_dump.xml")
                    dump_text = dumped.stdout or ""
                except Exception as exc:  # noqa: BLE001
                    logger.warning("ADB uiautomator dump failed: %s", exc)
                tokens = ("success", "submitted", "registered", "thank you", "verification")
                haystack = dump_text.lower()
                verified = bool(haystack) and any(tok in haystack for tok in tokens)
                return {
                    "status": "completed",
                    "verified": verified,
                    "device": device,
                    "mode": "real",
                    "form_fields": dict(self._real_fields),
                    "screenshot": path,
                    "verification_method": "uiautomator_dump",
                    "evidence": dump_text[:500] if dump_text else None,
                    "error": None if verified else "no success evidence found on device UI",
                }
            return {"status": "failed", "error": f"unsupported action: {action}", "mode": "real"}
        except Exception as exc:  # noqa: BLE001
            logger.error("Real device action '%s' failed: %s", action, exc)
            return {"status": "failed", "error": str(exc), "mode": "real"}

    def _execute_simulated(self, action: str, payload: dict) -> dict[str, Any]:
        sim = self.simulator
        if action == "launch_app":
            out = sim.launch_app(payload.get("app_name", "StudentRegistration"))
        elif action == "tap":
            out = sim.tap(payload.get("target", ""))
        elif action == "type_text":
            out = sim.type_text(payload.get("field", "unknown"), payload.get("text", ""))
        elif action == "swipe":
            out = sim.swipe(payload.get("x1", 500), payload.get("y1", 1500),
                           payload.get("x2", 500), payload.get("y2", 500))
        elif action == "back":
            out = sim.back()
        elif action == "home":
            out = sim.home()
        elif action == "find_element":
            out = sim.find_element(payload.get("selector", ""))
        elif action == "verify_screen":
            out = sim.verify_screen()
        elif action == "screenshot":
            out = sim.state()
        else:
            return {"status": "failed", "error": f"unsupported action: {action}", "mode": "simulated"}
        out["status"] = out.get("status", "completed")
        out["mode"] = "simulated"
        return out
