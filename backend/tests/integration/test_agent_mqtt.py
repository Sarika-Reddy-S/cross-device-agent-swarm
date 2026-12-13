"""Integration tests: Master -> MQTT -> {Camera,Laptop,Mobile}. Uses the
in-process fallback bus (same MQTTBus class, no real broker needed) so these
tests are hermetic and fast, while exercising the exact same publish/
subscribe/dispatch code path used against a real Mosquitto broker."""
import asyncio
import pytest

from app.communication.mqtt_client import MQTTBus, InProcessBus
from app.communication import topics
from app.communication.message_schema import TaskMessage
from app.agents.camera_agent import CameraAgent
from app.agents.laptop_agent import LaptopAgent
from app.agents.mobile_agent import MobileAgent


@pytest.fixture(autouse=True)
def _reset_inprocess_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


async def _dispatch_and_wait(
    bus: MQTTBus, agent_type: str, action: str, payload: dict, target_agent_id: str
) -> dict:
    result_holder = {}
    done = asyncio.Event()

    async def on_result(_topic, msg):
        result_holder.update(msg)
        done.set()

    await bus.subscribe(topics.RESULT_TOPICS[agent_type], on_result)
    msg = TaskMessage(
        task_id="t1",
        subtask_id="s1",
        source_agent="master",
        target_agent=agent_type,
        target_agent_id=target_agent_id,
        action=action,
        payload=payload,
    )
    await bus.publish(topics.TASK_TOPICS[agent_type], msg.model_dump())
    await asyncio.wait_for(done.wait(), timeout=10)
    return result_holder


@pytest.mark.asyncio
async def test_master_to_camera_over_mqtt():
    bus = MQTTBus(client_id="test-camera")
    await bus.connect()  # broker unreachable in test env -> fallback bus, same code path
    agent = CameraAgent(bus, agent_id="camera-test")
    await agent.start()
    try:
        result = await _dispatch_and_wait(bus, "camera", "capture_and_extract_document", {}, "camera-test")
        assert result["status"] == "completed"
        assert result["agent"] == "camera"
        assert result["agent_id"] == "camera-test"
        assert "fields" in result["result"]
    finally:
        await agent.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_master_to_laptop_over_mqtt():
    """Validates the MQTT dispatch→result path for the Laptop Agent.
    BrowserAutomation is mocked to avoid a real network call (> 10 s) that
    would exceed the 10-second test timeout. Browser functionality is tested
    separately in the real-hardware validation script."""
    from unittest.mock import AsyncMock, patch

    bus = MQTTBus(client_id="test-laptop")
    await bus.connect()
    agent = LaptopAgent(bus, agent_id="laptop-test")
    await agent.start()
    try:
        fast_browser_result = {"status": "simulated", "reason": "mocked for MQTT path test",
                               "action": "search_web", "url": "https://example.com"}
        with patch.object(agent.browser, "execute", new=AsyncMock(return_value=fast_browser_result)):
            result = await _dispatch_and_wait(bus, "laptop", "search_web", {}, "laptop-test")

        assert result["agent"] == "laptop"
        assert result["agent_id"] == "laptop-test"
        assert result["status"] == "completed"
        assert result["result"]["status"] in ("completed", "simulated", "blocked")
    finally:
        await agent.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_master_to_mobile_over_mqtt():
    bus = MQTTBus(client_id="test-mobile")
    await bus.connect()
    agent = MobileAgent(bus, agent_id="mobile-test")
    await agent.start()
    try:
        result = await _dispatch_and_wait(bus, "mobile", "open_student_form", {}, "mobile-test")
        assert result["agent"] == "mobile"
        assert result["agent_id"] == "mobile-test"
        assert result["status"] == "completed"
        assert result["result"]["screen"] == "student_form"
    finally:
        await agent.stop()
        await bus.disconnect()
