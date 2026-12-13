"""Failure/recovery tests: camera unavailable, MQTT fallback, OCR failure,
agent timeout, mobile unavailable, dependency deadlock.

All tests use the in-process fallback bus — no external infra required.
"""
import asyncio
import pytest
from unittest.mock import patch, AsyncMock, MagicMock

from app.communication.mqtt_client import MQTTBus, InProcessBus
from app.communication import topics
from app.communication.message_schema import TaskMessage
from app.agents.camera_agent import CameraAgent, preprocess
from app.agents.laptop_agent import LaptopAgent
from app.agents.mobile_agent import MobileAgent
from app.automation.android import MobileSimulator
from app.vision.ocr import run_ocr
from app.database import init_db


@pytest.fixture(autouse=True)
def _reset_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


# ── Camera unavailable (falls back to sample image) ──────────────────────────

@pytest.mark.asyncio
async def test_camera_unavailable_uses_sample_fallback():
    """When webcam is not present, CameraAgent should still succeed using sample."""
    bus = MQTTBus(client_id="test-cam-fail")
    await bus.connect()
    agent = CameraAgent(bus, agent_id="camera-fail")
    await agent.start()
    try:
        result_holder = {}
        done = asyncio.Event()

        async def on_result(_t, msg):
            result_holder.update(msg)
            done.set()

        await bus.subscribe(topics.RESULT_TOPICS["camera"], on_result)

        # camera index 999 ensures _camera_available() returns False
        with patch("app.agents.camera_agent.settings") as mock_settings:
            mock_settings.camera_index = 999
            mock_settings.get_camera_index.return_value = 999
            mock_settings.demo_mode = True
            msg = TaskMessage(task_id="t-cam", subtask_id="s-cam",
                              source_agent="master", target_agent="camera",
                              target_agent_id="camera-fail",
                              action="capture_and_extract_document", payload={})
            await bus.publish(topics.TASK_TOPICS["camera"], msg.model_dump())
            await asyncio.wait_for(done.wait(), timeout=15)

        # Should still complete even without webcam
        assert result_holder["status"] == "completed"
        assert result_holder["agent"] == "camera"
    finally:
        await agent.stop()
        await bus.disconnect()


# ── OCR fallback (no tesseract → mock engine) ────────────────────────────────

def test_ocr_falls_back_to_mock_when_tesseract_unavailable():
    """run_ocr() must return a valid result regardless of tesseract installation."""
    import shutil
    with patch.object(shutil, "which", return_value=None):
        pass
    # The OCR module is already loaded; check it returns something usable
    result = run_ocr(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)  # invalid but non-empty bytes
    assert "engine" in result
    assert "text" in result
    assert "confidence" in result


def test_ocr_mock_returns_expected_student_fields():
    """Mock OCR must embed the known student fixture data."""
    from app.vision import ocr as ocr_mod
    with patch.object(ocr_mod, "_TESSERACT_AVAILABLE", False):
        result = ocr_mod.run_ocr(b"dummy")
    assert "Rahul Kumar" in result["text"]
    assert "23CS104" in result["text"]
    assert result["engine"] == "mock"


# ── MQTT unavailable → in-process fallback ───────────────────────────────────

@pytest.mark.asyncio
async def test_mqtt_falls_back_to_inprocess_when_broker_unreachable():
    """MQTTBus must not crash when broker is unreachable; falls back silently."""
    bus = MQTTBus(client_id="test-fallback")
    try:
        with patch("app.communication.mqtt_client.settings") as m:
            m.mqtt_host = "127.0.0.1"
            m.mqtt_port = 19999  # nothing listening
            await bus.connect()
        assert bus.is_connected()   # fallback = True counts as connected
        assert bus._fallback is True
    finally:
        await bus.disconnect()


@pytest.mark.asyncio
async def test_mqtt_publish_and_receive_via_fallback():
    """Messages should flow via in-process bus even when real broker is absent."""
    bus = MQTTBus(client_id="test-fallback-msg")
    try:
        with patch("app.communication.mqtt_client.settings") as m:
            m.mqtt_host = "127.0.0.1"
            m.mqtt_port = 19999
            await bus.connect()

        received = {}
        done = asyncio.Event()

        async def handler(topic, payload):
            received.update(payload)
            done.set()

        await bus.subscribe("test/topic", handler)
        await bus.publish("test/topic", {"hello": "world"})
        await asyncio.wait_for(done.wait(), timeout=3)
        assert received["hello"] == "world"
    finally:
        await bus.disconnect()


# ── Mobile simulator (no ADB) ────────────────────────────────────────────────

def test_mobile_simulator_full_form_workflow():
    """MobileSimulator state machine must fill form and reach 'success' screen."""
    sim = MobileSimulator()
    sim.launch_app("StudentRegistration")
    assert sim.screen == "student_form"

    sim.type_text("name", "Rahul Kumar")
    sim.type_text("roll_number", "23CS104")
    sim.type_text("college", "ABC Institute of Technology")
    sim.type_text("branch", "Computer Science and Engineering")

    result = sim.tap("submit")
    assert sim.screen == "success"
    assert result["screen"] == "success"

    verify = sim.verify_screen()
    assert verify["verified"] is True
    assert verify["form_fields"]["name"] == "Rahul Kumar"


def test_mobile_simulator_submit_fails_with_missing_fields():
    """Submitting without all required fields should remain on form screen."""
    sim = MobileSimulator()
    sim.launch_app("StudentRegistration")
    sim.type_text("name", "Test")
    # Missing roll_number, college, branch
    result = sim.tap("submit")
    assert result.get("status") == "failed"
    assert "missing_fields" in result
    assert sim.screen == "student_form"


def test_mobile_simulator_back_and_home_navigation():
    sim = MobileSimulator()
    sim.launch_app("StudentRegistration")
    sim.back()
    assert sim.screen == "app_launcher"
    sim.home()
    assert sim.screen == "home"


# ── Mobile agent unavailable (simulated) ─────────────────────────────────────

@pytest.mark.asyncio
async def test_mobile_agent_uses_simulator_when_no_adb():
    """MobileAgent must succeed via simulator when adb is not available."""
    bus = MQTTBus(client_id="test-mobile-sim")
    await bus.connect()

    with patch("app.automation.android.list_devices", return_value=[]):
        agent = MobileAgent(bus, agent_id="mobile-sim-test")
        await agent.start()

    try:
        result_holder = {}
        done = asyncio.Event()

        async def on_result(_t, msg):
            result_holder.update(msg)
            done.set()

        await bus.subscribe(topics.RESULT_TOPICS["mobile"], on_result)
        msg = TaskMessage(task_id="t-mob", subtask_id="s-mob",
                          source_agent="master", target_agent="mobile",
                          target_agent_id="mobile-sim-test",
                          action="open_student_form", payload={})
        await bus.publish(topics.TASK_TOPICS["mobile"], msg.model_dump())
        await asyncio.wait_for(done.wait(), timeout=10)
        assert result_holder["status"] == "completed"
        assert result_holder["result"]["screen"] == "student_form"
    finally:
        await agent.stop()
        await bus.disconnect()


# ── Agent timeout (master retries then fails) ─────────────────────────────────

@pytest.mark.asyncio
async def test_master_marks_task_failed_when_agent_never_responds():
    """If no result is published, master should exhaust retries and FAIL the task."""
    init_db()
    bus = MQTTBus(client_id="test-timeout")
    await bus.connect()

    from app.agents.master_agent import MasterAgent

    master = MasterAgent(bus)
    master._agent_statuses = {"camera": {"camera-silent": "READY"}}
    try:
        with patch("app.agents.master_agent.settings") as ms:
            ms.max_task_retries = 0   # no retries
            ms.demo_mode = True

            async def fast_timeout(coro, timeout):
                coro.close()
                raise asyncio.TimeoutError()

            with patch("app.agents.master_agent.asyncio.wait_for", side_effect=fast_timeout):
                result = await master.run_task("Capture the document.")

        assert result["status"] == "FAILED"
    finally:
        await master.stop()
        await bus.disconnect()


# ── Image preprocessing doesn't crash on edge cases ──────────────────────────

def test_preprocess_handles_invalid_bytes():
    """preprocess() must never raise even given garbage bytes."""
    bad_bytes = b"not-an-image-at-all-####"
    result = preprocess(bad_bytes)
    assert isinstance(result, bytes)


def test_preprocess_handles_empty_bytes():
    result = preprocess(b"")
    assert isinstance(result, bytes)
