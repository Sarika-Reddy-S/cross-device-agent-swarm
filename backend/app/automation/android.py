"""Android automation via ADB, with a full Mobile Simulator fallback so the
Document -> Android Form workflow can be demonstrated with zero hardware.

The simulator maintains an in-memory UI state machine (home -> app -> form ->
success) that real actions (tap/type/back/home) mutate, so the dashboard can
render a believable, clearly-labeled simulated device.

Real-device execution uses ADB with binary-safe screenshot capture and
uiautomator XML parsing to locate/focus fields and tap targets—never falling
back to the simulator mid-action when a real device is active.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from typing import Any

logger = logging.getLogger("agent_swarm.android")

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")

_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("name", "student_name", "student name", "full_name", "full name"),
    "roll_number": ("roll_number", "roll number", "roll_no", "roll no", "roll"),
    "college": ("college", "institution", "institute", "school"),
    "branch": ("branch", "department", "dept", "stream", "course"),
    "year": ("year", "semester", "sem"),
    "submit": ("submit", "register", "save", "done", "confirm"),
}


def _get_adb_cmd() -> str | None:
    """Returns the resolved adb binary path."""
    from ..config import settings
    return settings.get_adb_path()


def _adb_available() -> bool:
    return _get_adb_cmd() is not None


def _run_adb(*args: str, timeout: int = 10) -> subprocess.CompletedProcess[str]:
    """Run a text-output adb command using the resolved binary."""
    adb = _get_adb_cmd()
    if not adb:
        raise RuntimeError("ADB binary not found")
    return subprocess.run(
        [adb, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _run_adb_bytes(*args: str, timeout: int = 15) -> subprocess.CompletedProcess[bytes]:
    """Run a binary-output adb command (e.g., exec-out screencap -p)."""
    adb = _get_adb_cmd()
    if not adb:
        raise RuntimeError("ADB binary not found")
    return subprocess.run(
        [adb, *args],
        capture_output=True,
        text=False,
        timeout=timeout,
    )


def _escape_adb_text(text: str) -> str:
    """Escape text for `adb shell input text`."""
    # Escape characters interpreted by Android's sh before input command
    special = set(r'\&|;<>()$`"\'*?~#')
    out: list[str] = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch in special:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _parse_bounds(bounds_str: str) -> tuple[int, int, int, int] | None:
    m = _BOUNDS_RE.search(bounds_str or "")
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))


def _find_ui_node(
    xml_text: str,
    selector: str,
    *,
    prefer_editable: bool = False,
    prefer_clickable: bool = False,
) -> dict[str, Any] | None:
    """Locate a UI node in uiautomator XML by resource-id, text, content-desc, or hint."""
    if not xml_text or not selector:
        return None
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None

    key = selector.strip().lower()
    candidates = _FIELD_ALIASES.get(key, (key,))
    best: tuple[int, dict[str, Any]] | None = None

    for node in root.iter("node"):
        bounds = _parse_bounds(node.attrib.get("bounds", ""))
        if not bounds:
            continue
        x1, y1, x2, y2 = bounds
        if x2 <= x1 or y2 <= y1:
            continue

        attrs = {
            "resource_id": (node.attrib.get("resource-id") or "").lower(),
            "text": (node.attrib.get("text") or "").lower(),
            "content_desc": (node.attrib.get("content-desc") or "").lower(),
            "hint": (node.attrib.get("hint") or "").lower(),
        }
        cls_name = (node.attrib.get("class") or "").lower()
        is_editable = "edittext" in cls_name or node.attrib.get("focusable") == "true"
        is_clickable = node.attrib.get("clickable") == "true" or "button" in cls_name

        score = 0
        for cand in candidates:
            rid_short = attrs["resource_id"].split("/")[-1]
            if cand == rid_short or cand == attrs["text"] or cand == attrs["content_desc"] or cand == attrs["hint"]:
                score = max(score, 100)
            elif any(cand in v for v in attrs.values() if v):
                score = max(score, 60)

        if score == 0:
            continue
        if prefer_editable and is_editable:
            score += 25
        if prefer_clickable and is_clickable:
            score += 25

        info = {
            "center": ((x1 + x2) // 2, (y1 + y2) // 2),
            "bounds": bounds,
            "resource_id": node.attrib.get("resource-id", ""),
            "text": node.attrib.get("text", ""),
            "content_desc": node.attrib.get("content-desc", ""),
            "class": node.attrib.get("class", ""),
        }
        if best is None or score > best[0]:
            best = (score, info)

    return best[1] if best else None


_DEVICES_CACHE: dict[str, Any] = {
    "ts": 0.0,
    "devices": [],
    "states": {"ready": [], "unauthorized": [], "offline": []},
}
_DEVICES_CACHE_TTL = 5.0


def list_device_states(*, use_cache: bool = False) -> dict[str, list[str]]:
    now = time.monotonic()
    if use_cache and _DEVICES_CACHE["ts"] > 0 and (now - _DEVICES_CACHE["ts"]) < _DEVICES_CACHE_TTL:
        cached = _DEVICES_CACHE["states"]
        return {k: list(v) for k, v in cached.items()}
    empty = {"ready": [], "unauthorized": [], "offline": []}
    if not _adb_available():
        _DEVICES_CACHE["ts"] = now
        _DEVICES_CACHE["devices"] = []
        _DEVICES_CACHE["states"] = empty
        return empty
    try:
        out = _run_adb("devices", timeout=2)
        rc = getattr(out, "returncode", 0)
        states: dict[str, list[str]] = {"ready": [], "unauthorized": [], "offline": []}
        if not (isinstance(rc, int) and rc != 0):
            lines = [l for l in out.stdout.splitlines()[1:] if l.strip()]
            for line in lines:
                parts = line.split()
                if len(parts) >= 2:
                    serial, state = parts[0], parts[1].lower()
                    if state == "device":
                        states["ready"].append(serial)
                    elif state == "unauthorized":
                        states["unauthorized"].append(serial)
                    elif state == "offline":
                        states["offline"].append(serial)
        _DEVICES_CACHE["ts"] = time.monotonic()
        _DEVICES_CACHE["devices"] = list(states["ready"])
        _DEVICES_CACHE["states"] = {k: list(v) for k, v in states.items()}
        return states
    except Exception:  # noqa: BLE001
        _DEVICES_CACHE["ts"] = time.monotonic()
        _DEVICES_CACHE["devices"] = []
        _DEVICES_CACHE["states"] = empty
        return empty


def list_devices(*, use_cache: bool = False) -> list[str]:
    return list_device_states(use_cache=use_cache)["ready"]


_ORIG_LIST_DEVICES = list_devices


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
        self.selected_device: str | None = None
        self.real_device = False
        self.device_error: str | None = None
        self.simulator = get_simulator()
        self._real_fields: dict[str, str] = {}
        self.refresh_devices()

    def refresh_devices(self, requested_device_id: str | None = None):
        """Re-check connected devices and enforce explicit multi-device selection."""
        from ..config import settings

        previous = (self.selected_device, list(self.devices))
        if list_devices is _ORIG_LIST_DEVICES:
            states = list_device_states(use_cache=True)
            detected = states["ready"]
        else:
            detected = list_devices(use_cache=True)
            states = {"ready": detected, "unauthorized": [], "offline": []}
        target = (requested_device_id or settings.android_device_id or "").strip()

        if detected:
            if target:
                if target in detected:
                    self.devices = [target]
                    self.selected_device = target
                    self.real_device = True
                    self.device_error = None
                else:
                    self.devices = []
                    self.selected_device = None
                    self.real_device = False
                    self.device_error = (
                        f"Configured Android device '{target}' is not connected "
                        f"(connected: {', '.join(detected)})"
                    )
            elif len(detected) == 1:
                self.devices = [detected[0]]
                self.selected_device = detected[0]
                self.real_device = True
                self.device_error = None
            else:
                self.devices = list(detected)
                self.selected_device = None
                self.real_device = False
                self.device_error = (
                    f"Multiple Android devices connected ({', '.join(detected)}); "
                    "specify ANDROID_DEVICE_ID or payload.device_id"
                )
        else:
            self.devices = []
            self.selected_device = None
            self.real_device = False
            if not _adb_available():
                self.device_error = "ADB is unavailable"
            else:
                if states.get("unauthorized"):
                    self.device_error = (
                        f"Android device unauthorized ({', '.join(states['unauthorized'])}); "
                        "accept USB debugging prompt on device"
                    )
                elif states.get("offline"):
                    self.device_error = (
                        f"Android device offline ({', '.join(states['offline'])})"
                    )
                elif target:
                    self.device_error = f"Configured Android device '{target}' is not connected"
                else:
                    self.device_error = "No physical Android device is connected"

        if (self.selected_device, self.devices) != previous:
            if self.real_device and self.selected_device:
                logger.info("Selected real Android device: %s", self.selected_device)
            elif self.device_error:
                logger.info("Android device selection status: %s", self.device_error)

    def _dump_ui_xml(self, device: str, timeout: int = 10) -> str:
        dump = _run_adb("-s", device, "shell", "uiautomator", "dump", "/sdcard/ui_dump.xml", timeout=timeout)
        if dump.returncode != 0:
            raise RuntimeError(f"uiautomator dump failed: {(dump.stderr or dump.stdout).strip()}")
        cat = _run_adb("-s", device, "shell", "cat", "/sdcard/ui_dump.xml", timeout=timeout)
        if cat.returncode != 0:
            raise RuntimeError(f"failed to read UI dump: {(cat.stderr or cat.stdout).strip()}")
        return cat.stdout or ""

    def _capture_screenshot(self, device: str, prefix: str, screenshots_dir: str) -> str:
        os.makedirs(screenshots_dir, exist_ok=True)
        path = os.path.join(screenshots_dir, f"{prefix}_{int(time.time() * 1000)}.png")
        res = _run_adb_bytes("-s", device, "exec-out", "screencap", "-p", timeout=15)
        if res.returncode != 0:
            err = res.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ADB screencap failed: {err or f'exit {res.returncode}'}")
        raw = res.stdout or b""
        if not raw.startswith(b"\x89PNG"):
            raise RuntimeError("ADB screencap did not return valid PNG data")
        with open(path, "wb") as f:
            f.write(raw)
        return path

    async def execute(self, action: str, payload: dict) -> dict[str, Any]:
        from ..config import settings

        payload = payload or {}
        requested_id = payload.get("device_id")
        self.refresh_devices(requested_device_id=requested_id if isinstance(requested_id, str) else None)
        if self.real_device and self.selected_device:
            return await self._execute_real(action, payload, device=self.selected_device)

        dependency_error = self.device_error or "No physical Android device is connected"
        hard_device_error = any(
            marker in dependency_error.lower()
            for marker in ("multiple android devices", "configured android device", "unauthorized", "offline")
        )
        require_real = bool(payload.get("require_real")) or (not settings.demo_mode)
        if hard_device_error:
            return {
                "status": "failed",
                "mode": "unavailable",
                "execution_mode": "REAL",
                "error": dependency_error,
            }
        if require_real:
            return {
                "status": "failed",
                "mode": "unavailable",
                "execution_mode": "REAL",
                "error": f"{dependency_error}; refusing simulator fallback",
            }
        simulated = self._execute_simulated(action, payload)
        simulated["execution_mode"] = "DEMO"
        simulated["dependency_error"] = dependency_error
        return simulated

    async def _execute_real(self, action: str, payload: dict, device: str | None = None) -> dict[str, Any]:
        device = device or self.selected_device or self.devices[0]
        screenshots_dir = os.path.join(os.path.dirname(__file__), "..", "..", "screenshots")
        os.makedirs(screenshots_dir, exist_ok=True)
        try:
            if action == "screenshot":
                path = self._capture_screenshot(device, "android_screenshot", screenshots_dir)
                return {"status": "completed", "screenshot": path, "device": device, "mode": "real"}

            if action == "launch_app":
                pkg = payload.get("package", "com.example.studentregistration")
                activity = payload.get("activity")
                self._real_fields = {}
                if activity:
                    res = _run_adb("-s", device, "shell", "am", "start", "-n", f"{pkg}/{activity}", timeout=10)
                else:
                    res = _run_adb(
                        "-s", device, "shell", "monkey", "-p", pkg,
                        "-c", "android.intent.category.LAUNCHER", "1", timeout=10,
                    )
                combined = f"{res.stdout}\n{res.stderr}".strip()
                if res.returncode != 0 or "No activities found" in combined or "Error" in combined:
                    return {
                        "status": "failed",
                        "device": device,
                        "mode": "real",
                        "package": pkg,
                        "error": f"Failed to launch package '{pkg}': {combined or f'exit {res.returncode}'}",
                    }
                return {"status": "completed", "device": device, "mode": "real", "package": pkg}

            if action == "tap":
                if "x" in payload and "y" in payload:
                    x, y = int(payload["x"]), int(payload["y"])
                    res = _run_adb("-s", device, "shell", "input", "tap", str(x), str(y), timeout=10)
                    if res.returncode != 0:
                        return {"status": "failed", "device": device, "mode": "real", "error": res.stderr.strip()}
                    return {"status": "completed", "device": device, "mode": "real", "coords": [x, y]}
                target = (payload.get("target") or payload.get("selector") or "").strip()
                if not target:
                    return {"status": "failed", "device": device, "mode": "real", "error": "tap requires x/y or target"}
                xml_text = self._dump_ui_xml(device)
                node = _find_ui_node(xml_text, target, prefer_clickable=True)
                if not node:
                    return {
                        "status": "failed",
                        "device": device,
                        "mode": "real",
                        "error": f"UI element '{target}' not found on connected device",
                    }
                cx, cy = node["center"]
                res = _run_adb("-s", device, "shell", "input", "tap", str(cx), str(cy), timeout=10)
                if res.returncode != 0:
                    return {"status": "failed", "device": device, "mode": "real", "error": res.stderr.strip()}
                return {
                    "status": "completed",
                    "device": device,
                    "mode": "real",
                    "target": target,
                    "coords": [cx, cy],
                    "matched_node": node.get("resource_id") or node.get("text") or target,
                }

            if action == "type_text":
                text = payload.get("text")
                if text is None or text == "":
                    return {"status": "failed", "device": device, "mode": "real", "error": "type_text requires non-empty text"}
                field = payload.get("field") or payload.get("selector") or ""
                focused_coords: list[int] | None = None
                if "x" in payload and "y" in payload:
                    cx, cy = int(payload["x"]), int(payload["y"])
                    focused_coords = [cx, cy]
                    tap_res = _run_adb("-s", device, "shell", "input", "tap", str(cx), str(cy), timeout=10)
                    if tap_res.returncode != 0:
                        return {"status": "failed", "device": device, "mode": "real", "error": tap_res.stderr.strip()}
                elif field:
                    xml_text = self._dump_ui_xml(device)
                    node = _find_ui_node(xml_text, field, prefer_editable=True)
                    if not node:
                        return {
                            "status": "failed",
                            "device": device,
                            "mode": "real",
                            "field": field,
                            "error": f"Input field '{field}' not found on connected device UI",
                        }
                    cx, cy = node["center"]
                    focused_coords = [cx, cy]
                    tap_res = _run_adb("-s", device, "shell", "input", "tap", str(cx), str(cy), timeout=10)
                    if tap_res.returncode != 0:
                        return {"status": "failed", "device": device, "mode": "real", "error": tap_res.stderr.strip()}
                else:
                    return {
                        "status": "failed",
                        "device": device,
                        "mode": "real",
                        "error": "type_text requires field/selector or x/y coordinates to focus target field",
                    }

                escaped = _escape_adb_text(str(text))
                res = _run_adb("-s", device, "shell", "input", "text", escaped, timeout=10)
                if res.returncode != 0:
                    return {"status": "failed", "device": device, "mode": "real", "error": res.stderr.strip()}
                field_key = field or "unknown"
                self._real_fields[field_key] = str(text)
                return {
                    "status": "completed",
                    "device": device,
                    "mode": "real",
                    "field": field_key,
                    "text": str(text),
                    "focused_coords": focused_coords,
                    "form_fields": dict(self._real_fields),
                }

            if action == "swipe":
                x1 = str(payload.get("x1", 500))
                y1 = str(payload.get("y1", 1500))
                x2 = str(payload.get("x2", 500))
                y2 = str(payload.get("y2", 500))
                res = _run_adb("-s", device, "shell", "input", "swipe", x1, y1, x2, y2, timeout=10)
                if res.returncode != 0:
                    return {"status": "failed", "device": device, "mode": "real", "error": res.stderr.strip()}
                return {"status": "completed", "device": device, "mode": "real"}

            if action == "back":
                res = _run_adb("-s", device, "shell", "input", "keyevent", "4", timeout=10)
                if res.returncode != 0:
                    return {"status": "failed", "device": device, "mode": "real", "error": res.stderr.strip()}
                return {"status": "completed", "device": device, "mode": "real"}

            if action == "home":
                res = _run_adb("-s", device, "shell", "input", "keyevent", "3", timeout=10)
                if res.returncode != 0:
                    return {"status": "failed", "device": device, "mode": "real", "error": res.stderr.strip()}
                return {"status": "completed", "device": device, "mode": "real"}

            if action == "find_element":
                xml_text = self._dump_ui_xml(device)
                selector = payload.get("selector", "")
                node = _find_ui_node(xml_text, selector)
                found = bool(node) or (bool(selector) and selector.lower() in xml_text.lower())
                return {
                    "status": "completed",
                    "found": found,
                    "node": node,
                    "device": device,
                    "mode": "real",
                }

            if action == "verify_screen":
                path = None
                try:
                    path = self._capture_screenshot(device, "android_verify", screenshots_dir)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("ADB screenshot for verification failed: %s", exc)
                dump_text = self._dump_ui_xml(device)
                tokens = ("success", "submitted", "registered", "thank you", "confirmation")
                haystack = dump_text.lower()
                verified = bool(haystack) and any(tok in haystack for tok in tokens)
                return {
                    "status": "completed" if verified else "failed",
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
        except subprocess.TimeoutExpired as exc:
            logger.error("Real device action '%s' timed out: %s", action, exc)
            return {"status": "failed", "error": f"ADB command timed out during '{action}'", "mode": "real"}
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
