"""Targeted tests for multi-agent coordination, lifecycle recovery, hybrid fallback, and API endpoints."""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import asyncio
import json
import pytest
from fastapi.testclient import TestClient

from app.agents.base_agent import BaseAgent, STATUS_ERROR, STATUS_READY
from app.agents.camera_agent import CameraAgent
from app.agents.master_agent import MasterAgent
from app.communication import topics
from app.communication.mqtt_client import InProcessBus, MQTTBus
from app.database import init_db
from app.llm.llm_provider import OllamaProvider, get_llm_provider
from app.planner.task_planner import plan_task_async
from app.services import agent_service


@pytest.fixture(autouse=True)
def _reset_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


@pytest.mark.asyncio
async def test_multi_instance_selective_dispatch_routes_to_one_ready_agent():
    """When two instances of the same agent type register, Master dispatches to one ready instance."""
    init_db()
    bus = MQTTBus(client_id="test-multi-instance")
    await bus.connect()
    master = MasterAgent(bus)
    cam1 = CameraAgent(bus, agent_id="camera-01")
    cam2 = CameraAgent(bus, agent_id="camera-02")

    calls: list[str] = []
    sample_res = {
        "source": "sample",
        "mode": "simulated",
        "execution_mode": "DEMO/SIMULATED",
        "capture_identity": "DEMO/SIMULATED",
        "ocr_engine": "mock",
        "ocr_mode": "DEMO",
        "vision_provider": "mock",
        "text": "Student Name: Rahul Kumar\nRoll Number: 23CS104\nCollege: ABC\nBranch: CSE",
        "fields": {
            "name": "Rahul Kumar",
            "roll_number": "23CS104",
            "college": "ABC",
            "branch": "CSE",
        },
        "confidence": 0.94,
    }

    async def exec_cam1(_action, _payload):
        calls.append("camera-01")
        return dict(sample_res)

    async def exec_cam2(_action, _payload):
        calls.append("camera-02")
        return dict(sample_res)

    await master.start()
    await cam1.start()
    await cam2.start()
    try:
        # Force camera-01 BUSY so Master selects camera-02
        master._agent_statuses["camera"]["camera-01"] = "BUSY"
        master._agent_statuses["camera"]["camera-02"] = "READY"

        with patch.object(cam1, "execute_action", side_effect=exec_cam1), \
             patch.object(cam2, "execute_action", side_effect=exec_cam2):
            result = await master.run_task("Capture the document and extract the student information.")

        assert result["status"] == "COMPLETED"
        assert calls == ["camera-02"]
    finally:
        await cam2.stop()
        await cam1.stop()
        await master.stop()
        await bus.disconnect()



@pytest.mark.asyncio
async def test_agent_publishes_ready_recovery_immediately_after_action_failure():
    """After an action fails, BaseAgent publishes ERROR and immediately recovers to READY."""
    init_db()
    bus = MQTTBus(client_id="test-recovery")
    await bus.connect()

    observed_statuses: list[str] = []
    recovery_event = asyncio.Event()

    class _FailingAgent(BaseAgent):
        agent_type = "camera"
        capabilities = ["capture"]

        async def execute_action(self, action: str, payload: dict) -> dict:
            raise RuntimeError("boom")

    async def on_status(_topic, payload):
        if payload.get("agent_id") != "camera-recover":
            return

        observed_statuses.append(payload["status"])

        if (
            STATUS_ERROR in observed_statuses
            and observed_statuses[-1] == STATUS_READY
        ):
            recovery_event.set()

    await bus.subscribe(topics.status_topic("camera"), on_status)

    agent = _FailingAgent(bus, agent_id="camera-recover")
    await agent.start()

    try:
        # Ignore startup status messages.
        observed_statuses.clear()
        recovery_event.clear()

        await agent._on_task(
            topics.CAMERA_TASKS,
            {
                "task_id": "t-rec",
                "subtask_id": "s-rec",
                "target_agent_id": "camera-recover",
                "action": "capture",
                "payload": {},
            },
        )

        # Mosquitto delivery is asynchronous; wait for ERROR followed by READY.
        await asyncio.wait_for(recovery_event.wait(), timeout=5.0)

        assert STATUS_ERROR in observed_statuses
        assert observed_statuses[-1] == STATUS_READY
        assert agent.status == STATUS_READY

    finally:
        await agent.stop()
        await bus.disconnect()


def test_master_expires_stale_agent_heartbeats():
    """An agent whose last heartbeat is older than OFFLINE_TIMEOUT_SECONDS is treated as OFFLINE."""
    master = MasterAgent(bus=None)
    master._running = True
    master._agent_statuses = {"camera": {"camera-stale": "READY"}}
    master._agent_last_seen = {
        "camera": {"camera-stale": time.monotonic() - (agent_service.OFFLINE_TIMEOUT_SECONDS + 5)}
    }
    from app.planner.task_decomposer import decompose

    plan = decompose("Capture the document and extract the student information.")
    assert master._unavailable_required_agents(plan) == [("camera", "OFFLINE")]


@pytest.mark.asyncio
async def test_camera_agent_falls_back_to_mock_vision_when_ollama_errors():
    """If OllamaVisionProvider fails at runtime, CameraAgent keeps OCR results and uses mock vision."""
    agent = CameraAgent(bus=None, agent_id="cam-vision-fallback")

    class _BrokenVision:
        name = "ollama"

        async def describe_image(self, _bytes, _prompt):
            raise RuntimeError("model 'llava' not found")

    fake_ocr = {
        "engine": "mock",
        "ocr_mode": "DEMO",
        "text": "Student Name: Rahul Kumar\nRoll Number: 23CS104\nCollege: ABC\nBranch: CSE",
        "confidence": 0.94,
    }
    fake_settings = MagicMock()
    fake_settings.demo_mode = True
    fake_settings.get_camera_index.return_value = None

    with patch("app.agents.camera_agent.settings", fake_settings), \
         patch("app.agents.camera_agent.cached_camera_index", return_value=None), \
         patch("app.agents.camera_agent._load_sample_image", return_value=b"sample"), \
         patch("app.agents.camera_agent.run_ocr", return_value=fake_ocr), \
         patch("app.agents.camera_agent.get_vision_provider", new=AsyncMock(return_value=_BrokenVision())):
        res = await agent.execute_action("capture_and_extract_document", {})

    assert res["vision_provider"] == "mock"
    assert "llava" in res["vision_error"]
    assert res["fields"]["name"] == "Rahul Kumar"


@pytest.mark.asyncio
async def test_hybrid_llm_provider_selection_and_runtime_fallback():
    """Mocked OllamaProvider selects local LLM when demo_mode=False and falls back on error."""
    fake_settings = SimpleNamespace(
        demo_mode=False,
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5",
        ollama_vision_model="llava",
    )
    with patch("app.llm.llm_provider.settings", fake_settings), \
         patch.object(OllamaProvider, "is_available", new=AsyncMock(return_value=True)):
        provider = await get_llm_provider()
        assert provider.name == "ollama"

    broken_ollama = OllamaProvider()
    with patch.object(broken_ollama, "is_available", new=AsyncMock(return_value=True)), \
         patch.object(broken_ollama, "complete", new=AsyncMock(side_effect=RuntimeError("timeout"))):
        plan = await plan_task_async("Capture the document.", llm=broken_ollama)
    assert plan["tasks"][0]["agent"] == "camera"


def test_agent_detail_enriched_and_demo_upload_validation():
    """GET /agents/{id} includes device_mode/device_info and POST /camera/process rejects empty uploads."""
    from app.main import app

    with TestClient(app, raise_server_exceptions=True) as client:
        agents = client.get("/agents").json()
        assert len(agents) >= 3
        first_id = agents[0]["id"]
        detail = client.get(f"/agents/{first_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert "device_mode" in body
        assert "device_info" in body

        empty_upload = client.post(
            "/camera/process",
            files={"file": ("empty.png", b"", "image/png")},
        )
        assert empty_upload.status_code == 422
