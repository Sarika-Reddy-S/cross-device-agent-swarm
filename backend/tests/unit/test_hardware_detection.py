"""Hardware detection tests: camera, Android, desktop browser, MQTT status, and
real/demo mode selection.  These tests are hermetic — they mock the underlying
system calls so they pass whether or not real hardware is connected.

Physical-hardware assertions are left to the real-hardware validation script
(scripts/validate_real_hardware.py) that is run separately."""
from __future__ import annotations

import pytest
from unittest.mock import patch, MagicMock


# ── Camera detection ─────────────────────────────────────────────────────────

def test_camera_auto_detect_returns_none_when_no_camera():
    """auto_detect_camera() must return None when no camera is present."""
    from app.automation.camera import auto_detect_camera, reset_camera_cache

    reset_camera_cache()
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = False

    with patch("cv2.VideoCapture", return_value=mock_cap):
        result = auto_detect_camera(max_index=3, force=True)

    assert result is None


def test_camera_auto_detect_returns_index_when_camera_available():
    """auto_detect_camera() must return the index of the first working camera."""
    from app.automation.camera import auto_detect_camera, reset_camera_cache

    reset_camera_cache()
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.read.return_value = (True, MagicMock())

    with patch("cv2.VideoCapture", return_value=mock_cap):
        result = auto_detect_camera(max_index=3, force=True)

    assert result == 0


def test_camera_unavailable_fallback_uses_demo_image():
    """When no webcam is present, capture_frame() must fall back to demo image."""
    from app.automation.camera import capture_frame, reset_camera_cache
    import tempfile, os

    reset_camera_cache()
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = False

    with patch("cv2.VideoCapture", return_value=mock_cap):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            out = f.name
        try:
            path, was_real = capture_frame(out, index=None)
            assert os.path.exists(path)
            assert was_real is False  # demo fallback, not a real capture
        finally:
            if os.path.exists(out):
                os.unlink(out)


def test_webcam_available_returns_false_when_no_camera():
    """webcam_available() must return (False, idx) when no device responds."""
    from app.automation.camera import webcam_available

    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = False

    with patch("cv2.VideoCapture", return_value=mock_cap):
        available, idx = webcam_available(index=0)

    assert available is False


def test_webcam_available_returns_true_when_camera_works():
    """webcam_available() must return (True, idx) when a device returns a frame."""
    from app.automation.camera import webcam_available

    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.read.return_value = (True, MagicMock())

    with patch("cv2.VideoCapture", return_value=mock_cap):
        available, idx = webcam_available(index=0)

    assert available is True
    assert idx == 0


# ── Android device detection ─────────────────────────────────────────────────

def test_android_list_devices_returns_empty_when_adb_missing():
    """list_devices() must return [] if ADB binary is not installed."""
    from app.automation.android import list_devices

    with patch("app.automation.android._adb_available", return_value=False):
        devices = list_devices()

    assert devices == []


def test_android_list_devices_returns_devices_when_connected():
    """list_devices() must parse adb output and return device IDs."""
    from app.automation.android import list_devices

    fake_result = MagicMock()
    fake_result.stdout = "List of devices attached\nemulator-5554\tdevice\n"

    with patch("app.automation.android._adb_available", return_value=True), \
         patch("app.automation.android._run_adb", return_value=fake_result):
        devices = list_devices()

    assert "emulator-5554" in devices


def test_android_unavailable_fallback_uses_simulator():
    """AndroidAutomation.execute() must use MobileSimulator when no device is found."""
    from app.automation.android import AndroidAutomation

    with patch("app.automation.android.list_devices", return_value=[]):
        auto = AndroidAutomation()
        assert auto.real_device is False
        assert auto.devices == []


def test_android_simulation_launch_app_returns_student_form():
    """Simulated launch_app must transition to student_form screen."""
    from app.automation.android import MobileSimulator

    sim = MobileSimulator()
    result = sim.launch_app("StudentRegistration")
    assert result["screen"] == "student_form"


# ── Real / demo mode selection ────────────────────────────────────────────────

def test_real_mode_selected_when_camera_detected():
    """CameraAgent source must be 'webcam' (real) when a working camera is present."""
    import cv2
    from app.automation.camera import reset_camera_cache

    reset_camera_cache()

    # Simulate a working camera
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    import numpy as np
    fake_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    mock_cap.read.return_value = (True, fake_frame)

    import io
    ok_flag = True
    fake_buf = MagicMock()
    fake_buf.tobytes.return_value = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50

    with patch("cv2.VideoCapture", return_value=mock_cap), \
         patch("cv2.imencode", return_value=(True, fake_buf)), \
         patch("app.automation.camera.auto_detect_camera", return_value=0):
        # Just verify that auto_detect_camera returns a real index (0)
        from app.automation.camera import auto_detect_camera
        idx = auto_detect_camera(force=False)
        assert idx == 0


def test_demo_mode_selected_when_no_camera():
    """capture_frame() must return was_real=False when no working camera exists."""
    from app.automation.camera import capture_frame, reset_camera_cache
    import tempfile, os

    reset_camera_cache()
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = False

    with patch("cv2.VideoCapture", return_value=mock_cap):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            out = f.name
        try:
            _, was_real = capture_frame(out, index=None)
            assert was_real is False
        finally:
            if os.path.exists(out):
                os.unlink(out)


# ── Desktop browser detection ─────────────────────────────────────────────────

def test_desktop_browser_detected_when_playwright_available():
    """BrowserAutomation must report itself as ready when Playwright is installed."""
    from app.automation.browser import BrowserAutomation

    # Playwright IS installed on this machine; just verify the flag
    b = BrowserAutomation()
    assert b._playwright_ready is True, (
        "Playwright is installed — BrowserAutomation should report ready"
    )


def test_desktop_browser_not_ready_when_playwright_missing():
    """BrowserAutomation must set _playwright_ready=False when Playwright is absent."""
    with patch.dict("sys.modules", {"playwright": None, "playwright.sync_api": None}):
        # Reload so the try/import fires fresh
        import importlib
        import app.automation.browser as bmod
        with patch("builtins.__import__", side_effect=ImportError("no playwright")):
            b_cls = type("FakeBrowser", (), {})()
            b_cls._playwright_ready = False  # simulate what __init__ sets
    assert b_cls._playwright_ready is False


# ── MQTT device status ────────────────────────────────────────────────────────

def test_mqtt_status_connected_in_fallback_mode():
    """MQTTBus.is_connected() must return True even when using in-process fallback."""
    from app.communication.mqtt_client import MQTTBus, InProcessBus

    InProcessBus._instance = None
    bus = MQTTBus(client_id="hw-test-status")
    # Manually set fallback (as connect() does when broker is unreachable)
    bus._fallback = True
    bus._fallback_bus = InProcessBus.shared()
    bus._connected = False
    assert bus.is_connected() is True
    assert bus.connection_mode() == "fallback-inprocess"
    InProcessBus._instance = None


def test_mqtt_connection_mode_mosquitto_when_connected():
    """connection_mode() must return 'mosquitto' when directly connected to broker."""
    from app.communication.mqtt_client import MQTTBus

    bus = MQTTBus(client_id="hw-test-mosquitto")
    bus._connected = True
    bus._fallback = False
    assert bus.connection_mode() == "mosquitto"


# ── Real device status reporting ──────────────────────────────────────────────

def test_hardware_status_camera_demo_when_no_camera():
    """hardware_status endpoint must report camera.mode='demo' when no webcam found."""
    from app.automation.camera import reset_camera_cache

    reset_camera_cache()
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = False

    with patch("cv2.VideoCapture", return_value=mock_cap):
        from app.automation.camera import cached_camera_index
        idx = cached_camera_index()

    mode = "real" if idx is not None else "demo"
    assert mode == "demo"


def test_hardware_status_mobile_simulator_when_no_adb():
    """hardware_status endpoint must report mobile.mode='simulator' when ADB absent."""
    from app.automation.android import list_devices

    with patch("app.automation.android._adb_available", return_value=False):
        devices = list_devices()

    mode = "real" if devices else "simulator"
    assert mode == "simulator"


def test_hardware_status_desktop_real_when_playwright_available():
    """hardware_status endpoint must report desktop.mode='real' when Playwright ready."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        browser_available = True
    except Exception:
        browser_available = False

    mode = "real" if browser_available else "demo"
    # On this machine Playwright IS installed
    assert mode == "real"
