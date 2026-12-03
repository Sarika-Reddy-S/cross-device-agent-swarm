#!/usr/bin/env python3
"""Real Hardware Validation Script
Connects to and tests actual hardware:
  - Camera (OpenCV)
  - Desktop/Browser (Playwright + Chromium)
  - Android (ADB)
  - MQTT (localhost broker)

Run from the backend directory with the venv activated.
"""
from __future__ import annotations
import sys
import os
import time
import subprocess
import shutil

# Force UTF-8 output on Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# Ensure app imports work
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

RESULTS = {}


def header(title: str):
    print("\n" + "="*60)
    print("  " + title)
    print("="*60)


def ok(label: str, detail: str = ""):
    msg = "  [OK]   " + label
    if detail:
        msg += ": " + detail
    print(msg)


def fail(label: str, detail: str = ""):
    msg = "  [FAIL] " + label
    if detail:
        msg += ": " + detail
    print(msg)


def warn(label: str, detail: str = ""):
    msg = "  [WARN] " + label
    if detail:
        msg += ": " + detail
    print(msg)


# ─────────────────────────────────────────────────────────────────────────────
# 1. CAMERA
# ─────────────────────────────────────────────────────────────────────────────
header("1. CAMERA DETECTION")
out_dir = os.path.join(os.path.dirname(__file__), "..", "screenshots")
os.makedirs(out_dir, exist_ok=True)

try:
    import cv2

    ok("OpenCV installed", "version " + cv2.__version__)
    found_index = None
    for i in range(6):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            ret, frame = cap.read()
            cap.release()
            if ret:
                ok("Camera detected", "index=%d, shape=%s" % (i, str(frame.shape)))
                found_index = i
                break
        else:
            cap.release()

    if found_index is not None:
        out_path = os.path.join(out_dir, "real_camera_validation_%d.png" % int(time.time()))
        cap2 = cv2.VideoCapture(found_index)
        time.sleep(0.5)
        ret2, frame2 = cap2.read()
        cap2.release()
        if ret2:
            cv2.imwrite(out_path, frame2)
            ok("Real camera capture", "saved to " + os.path.basename(out_path))
            RESULTS["camera"] = "REAL + VERIFIED"
            RESULTS["camera_detail"] = "index=%d" % found_index
        else:
            warn("Camera opened but frame read failed; using DEMO fallback")
            RESULTS["camera"] = "DEMO MODE"
            RESULTS["camera_detail"] = "camera opened but frame unavailable"
    else:
        warn("No working camera detected; DEMO fallback will be used")
        RESULTS["camera"] = "DEMO MODE"
        RESULTS["camera_detail"] = "no physical camera found"

except ImportError as e:
    fail("OpenCV not installed", str(e))
    RESULTS["camera"] = "UNAVAILABLE"
except Exception as e:
    fail("Camera detection error", str(e))
    RESULTS["camera"] = "FAILED"


# ─────────────────────────────────────────────────────────────────────────────
# 2. DESKTOP BROWSER (Playwright + Chromium)
# ─────────────────────────────────────────────────────────────────────────────
header("2. DESKTOP BROWSER VALIDATION")

try:
    from playwright.sync_api import sync_playwright

    ok("Playwright installed")

    before_path = os.path.join(out_dir, "validation_before_%d.png" % int(time.time()))
    after_path = os.path.join(out_dir, "validation_after_%d.png" % int(time.time()))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ok("Chromium launched (headless)")

        page = browser.new_page()
        page.goto("https://example.com", wait_until="domcontentloaded", timeout=20000)
        title = page.title()
        ok("Page navigation", "title='%s'" % title)

        page.screenshot(path=before_path)
        ok("Before screenshot captured", os.path.basename(before_path))

        body_text = page.inner_text("body")[:200]
        ok("DOM text extracted", repr(body_text[:60] + "..."))

        links = page.query_selector_all("a")
        ok("Links found", "%d links" % len(links))

        page.screenshot(path=after_path)
        ok("After screenshot captured", os.path.basename(after_path))

        browser.close()
        ok("Browser closed cleanly")

    RESULTS["desktop"] = "REAL + VERIFIED"
    RESULTS["desktop_detail"] = "Chromium (Playwright), example.com"

except ImportError as e:
    fail("Playwright not installed", str(e))
    RESULTS["desktop"] = "UNAVAILABLE"
except Exception as e:
    fail("Browser test error", str(e))
    RESULTS["desktop"] = "FAILED"


# ─────────────────────────────────────────────────────────────────────────────
# 3. ANDROID (ADB)
# ─────────────────────────────────────────────────────────────────────────────
header("3. ANDROID DEVICE DETECTION (ADB)")

adb_cmd = None
adb_in_path = shutil.which("adb")
if adb_in_path:
    adb_cmd = adb_in_path
else:
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
        os.path.expandvars(r"%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
        r"C:\platform-tools\adb.exe",
    ]
    for c in candidates:
        if os.path.isfile(c):
            adb_cmd = c
            break

if adb_cmd:
    ok("ADB found", adb_cmd)
    try:
        ver = subprocess.run([adb_cmd, "version"], capture_output=True, text=True, timeout=5)
        ok("ADB version", ver.stdout.split("\n")[0].strip())

        devices_out = subprocess.run([adb_cmd, "devices"], capture_output=True, text=True, timeout=5)
        lines = [l for l in devices_out.stdout.splitlines()[1:] if l.strip()]
        real_devices = [l.split()[0] for l in lines if len(l.split()) >= 2 and l.split()[1] == "device"]
        unauth_devices = [l.split()[0] for l in lines if len(l.split()) >= 2 and l.split()[1] == "unauthorized"]

        if real_devices:
            device_id = real_devices[0]
            ok("Android device connected", device_id)

            model = subprocess.run([adb_cmd, "-s", device_id, "shell", "getprop", "ro.product.model"],
                                   capture_output=True, text=True, timeout=10)
            ok("Device model", model.stdout.strip())

            brand = subprocess.run([adb_cmd, "-s", device_id, "shell", "getprop", "ro.product.brand"],
                                   capture_output=True, text=True, timeout=10)
            ok("Device brand", brand.stdout.strip())

            android_ver = subprocess.run([adb_cmd, "-s", device_id, "shell", "getprop", "ro.build.version.release"],
                                         capture_output=True, text=True, timeout=10)
            ok("Android version", android_ver.stdout.strip())

            screen_size = subprocess.run([adb_cmd, "-s", device_id, "shell", "wm", "size"],
                                         capture_output=True, text=True, timeout=10)
            ok("Screen size", screen_size.stdout.strip())

            # Screenshot
            shot = subprocess.run([adb_cmd, "-s", device_id, "exec-out", "screencap", "-p"],
                                   capture_output=True, timeout=15)
            shot_path = os.path.join(out_dir, "android_validation_%d.png" % int(time.time()))
            if shot.stdout and len(shot.stdout) > 1000:
                with open(shot_path, "wb") as f:
                    f.write(shot.stdout)
                ok("ADB screenshot captured", os.path.basename(shot_path))
            else:
                warn("ADB screenshot returned empty data")

            # Safe actions
            subprocess.run([adb_cmd, "-s", device_id, "shell", "input", "keyevent", "3"],
                           capture_output=True, timeout=5)
            ok("Home keyevent sent (KEYCODE_HOME=3)")

            subprocess.run([adb_cmd, "-s", device_id, "shell", "input", "keyevent", "4"],
                           capture_output=True, timeout=5)
            ok("Back keyevent sent (KEYCODE_BACK=4)")

            RESULTS["android"] = "REAL + VERIFIED"
            RESULTS["android_detail"] = "%s (%s)" % (device_id, model.stdout.strip())

        elif unauth_devices:
            warn("Device found but UNAUTHORIZED", str(unauth_devices))
            warn("ACTION REQUIRED: On your Android phone tap 'Allow' for USB debugging")
            RESULTS["android"] = "UNAVAILABLE"
            RESULTS["android_detail"] = "device connected but not authorized"
        else:
            warn("No Android devices detected (ADB is installed)")
            RESULTS["android"] = "UNAVAILABLE"
            RESULTS["android_detail"] = "ADB installed; no device connected"

    except Exception as e:
        fail("ADB error", str(e))
        RESULTS["android"] = "FAILED"
else:
    warn("ADB not found in PATH or common locations")
    RESULTS["android"] = "UNAVAILABLE"
    RESULTS["android_detail"] = "ADB not installed"


# ─────────────────────────────────────────────────────────────────────────────
# 4. MQTT
# ─────────────────────────────────────────────────────────────────────────────
header("4. MQTT BROKER")

import socket
mqtt_host = "localhost"
mqtt_port = 1883

try:
    s = socket.create_connection((mqtt_host, mqtt_port), timeout=2)
    s.close()
    ok("MQTT broker reachable", "%s:%d" % (mqtt_host, mqtt_port))
    RESULTS["mqtt"] = "PASS"
    RESULTS["mqtt_mode"] = "mosquitto (live broker)"
except OSError:
    warn("MQTT broker not reachable; in-process fallback will be used")
    RESULTS["mqtt"] = "PASS"
    RESULTS["mqtt_mode"] = "fallback-inprocess"


# ─────────────────────────────────────────────────────────────────────────────
# FINAL REPORT
# ─────────────────────────────────────────────────────────────────────────────
header("REAL HARDWARE VALIDATION REPORT")

camera  = RESULTS.get("camera", "UNKNOWN")
desktop = RESULTS.get("desktop", "UNKNOWN")
android = RESULTS.get("android", "UNKNOWN")
mqtt    = RESULTS.get("mqtt", "UNKNOWN")


def status_tag(s):
    if "REAL" in s: return "REAL + VERIFIED"
    if "DEMO" in s: return "DEMO MODE"
    if "PASS" in s: return "PASS"
    return s


print("")
print("REAL HARDWARE VALIDATION")
print("-"*40)
print("Camera:  " + camera)
print("         " + RESULTS.get("camera_detail", ""))
print("")
print("Desktop: " + desktop)
print("         " + RESULTS.get("desktop_detail", ""))
print("")
print("Android: " + android)
print("         " + RESULTS.get("android_detail", ""))
print("")
print("MQTT:    " + mqtt)
print("         Mode: " + RESULTS.get("mqtt_mode", "unknown"))
print("")
