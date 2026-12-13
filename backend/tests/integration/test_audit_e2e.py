"""End-to-end integration tests covering audit Scenarios A through I plus screenshot API."""
from __future__ import annotations

import asyncio
from io import BytesIO
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.agents.camera_agent import CameraAgent
from app.agents.laptop_agent import LaptopAgent
from app.agents.master_agent import MasterAgent
from app.agents.mobile_agent import MobileAgent
from app.communication.mqtt_client import InProcessBus, MQTTBus
from app.database import init_db
from app.llm.llm_provider import OllamaProvider
from app.services import task_service


@pytest.fixture(autouse=True)
def _reset_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


@pytest.mark.asyncio
async def test_scenario_a_desktop_resume_search_found_and_missing(tmp_path):
    init_db()
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    resume = desktop / "Alex_Resume.pdf"
    resume.write_text("Resume PDF", encoding="utf-8")

    bus = MQTTBus(client_id="audit-e2e-a")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, "cam-a")
    laptop = LaptopAgent(bus, "lap-a")
    mobile = MobileAgent(bus, "mob-a")
    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()

    try:
        with patch("app.automation.desktop.Path.home", return_value=tmp_path):
            res_ok = await master.run_task("Find a particular resume in my desktop and return its exact file path.")
            assert res_ok["status"] == "COMPLETED"
            assert [s["agent"] for s in res_ok["subtasks"]] == ["laptop"]
            assert res_ok["result"]["file_path"] == str(resume.resolve())

            resume.unlink()
            res_fail = await master.run_task("Find a particular resume in my desktop and return its exact file path.")
            assert res_fail["status"] == "FAILED"
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await camera.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_scenario_b_real_webcam_ocr_and_no_fake_demo():
    init_db()
    bus = MQTTBus(client_id="audit-e2e-b")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, "cam-b")
    await master.start()
    await camera.start()

    buf = BytesIO()
    Image.new("RGB", (300, 150), (255, 255, 255)).save(buf, format="PNG")

    try:
        # Missing webcam must fail, not return demo sample
        with patch("app.agents.camera_agent.cached_camera_index", return_value=None):
            res_missing = await master.run_task("Capture a document using my connected webcam and extract its contents.")
            assert res_missing["status"] == "FAILED"

        # Real webcam + real OCR path succeeds cleanly
        real_ocr = {"engine": "tesseract", "ocr_mode": "REAL", "text": "Invoice #1042\nTotal: $50", "confidence": 0.9}
        with patch("app.agents.camera_agent.cached_camera_index", return_value=0), \
             patch("app.agents.camera_agent._capture_frame", return_value=buf.getvalue()), \
             patch("app.agents.camera_agent.run_ocr", return_value=real_ocr):
            res_ok = await master.run_task("Capture a document using my connected webcam and extract its contents.")
            assert res_ok["status"] == "COMPLETED"
            cam_out = res_ok["subtasks"][0]["output"]
            assert cam_out["source"] == "webcam"
            assert cam_out["ocr_mode"] == "REAL"
            assert "Invoice #1042" in cam_out["text"]
    finally:
        await master.stop()
        await camera.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_scenario_c_and_d_desktop_file_read_and_android_form(tmp_path):
    init_db()
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    info = desktop / "student_info.txt"
    info.write_text(
        "Student Name: Rohan Verma\nRoll Number: 24ME101\nCollege: BITS Pilani\nBranch: Mechanical\n",
        encoding="utf-8",
    )

    bus = MQTTBus(client_id="audit-e2e-cd")
    await bus.connect()
    master = MasterAgent(bus)
    laptop = LaptopAgent(bus, "lap-cd")
    mobile = MobileAgent(bus, "mob-cd")
    await master.start()
    await laptop.start()
    await mobile.start()

    try:
        with patch("app.automation.desktop.Path.home", return_value=tmp_path), \
             patch("app.automation.android.list_devices", return_value=[]):
            res_c = await master.run_task("Read student information from student_info.txt on my desktop.")
            assert res_c["status"] == "COMPLETED"
            assert all(s["agent"] == "laptop" for s in res_c["subtasks"])
            assert res_c["result"]["extracted_fields"]["name"] == "Rohan Verma"

            res_d = await master.run_task(
                "Read student information from student_info.txt on my desktop and enter it into the Android registration form."
            )
            assert res_d["status"] == "COMPLETED"
            assert res_d["mobile_form_state"]["name"] == "Rohan Verma"
            assert res_d["mobile_form_state"]["roll_number"] == "24ME101"
            assert res_d["verification_result"]["verified"] is True
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_scenario_e_multi_device_camera_laptop_mobile_workflow():
    init_db()
    bus = MQTTBus(client_id="audit-e2e-e")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, "cam-e")
    laptop = LaptopAgent(bus, "lap-e")
    mobile = MobileAgent(bus, "mob-e")
    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()

    try:
        with patch.object(
            laptop.browser,
            "execute",
            new=AsyncMock(return_value={"status": "completed", "title": "ABC Institute", "url": "https://en.wikipedia.org/wiki/ABC"}),
        ), patch("app.automation.android.list_devices", return_value=[]):
            res_e = await master.run_task(
                "Capture a document, extract information, search for relevant information on the laptop, "
                "and enter the information into an Android application."
            )
        assert res_e["status"] == "COMPLETED"
        assert res_e["result"]["agents_executed"] == ["camera", "laptop", "mobile"]
        assert res_e["verification_result"]["verified"] is True
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await camera.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_scenario_f_and_g_selective_availability_and_ollama_unavailable_i(tmp_path):
    init_db()
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    (desktop / "My_Resume.pdf").write_text("cv", encoding="utf-8")

    bus = MQTTBus(client_id="audit-e2e-fgi")
    await bus.connect()
    master = MasterAgent(bus)
    laptop = LaptopAgent(bus, "lap-fgi")
    # Note: camera and mobile are NOT started (offline)
    await master.start()
    await laptop.start()

    try:
        # Scenario G + I: Ollama unavailable -> MockProvider fallback, offline camera/mobile do NOT block laptop
        with patch("app.automation.desktop.Path.home", return_value=tmp_path), \
             patch("app.llm.llm_provider.settings") as llm_s, \
             patch.object(OllamaProvider, "is_available", new=AsyncMock(return_value=False)):
            llm_s.demo_mode = False
            llm_s.ollama_base_url = "http://localhost:11434"
            llm_s.ollama_model = "qwen2.5-coder:1.5b"

            res_g = await master.run_task("Find a particular resume in my desktop and return its exact file path.")
            assert res_g["status"] == "COMPLETED"
            assert res_g["result"]["planner_provider"] == "mock"
            assert "unavailable" in (res_g["result"].get("planner_fallback_reason") or "").lower()

        # Scenario F: Request requiring offline camera fails cleanly
        res_f = await master.run_task("Capture a document and extract its contents.")
        assert res_f["status"] == "FAILED"
        assert "unavailable" in (res_f.get("error") or "").lower()
    finally:
        await master.stop()
        await laptop.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_scenario_h_retry_dedup_and_cancellation():
    init_db()
    bus = MQTTBus(client_id="audit-e2e-h")
    await bus.connect()
    master = MasterAgent(bus)
    laptop = LaptopAgent(bus, "lap-h")
    await master.start()
    await laptop.start()

    calls = 0

    async def flaky_then_ok(action, payload):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("transient network blip")
        return {"status": "completed", "title": "OK", "url": "https://example.com"}

    try:
        with patch.object(laptop, "execute_action", side_effect=flaky_then_ok), \
             patch("app.agents.master_agent.RETRY_BACKOFF", [0, 0, 0]):
            res = await master.run_task("Open https://example.com in browser.")
        assert res["status"] == "COMPLETED"
        assert calls == 2
        assert res["subtasks"][0]["retry_count"] == "1"

        # Cancellation propagation
        started = asyncio.Event()

        async def slow_op(_action, _payload):
            started.set()
            await asyncio.sleep(5)
            return {"status": "completed"}

        with patch.object(laptop, "execute_action", side_effect=slow_op):
            created = master.begin_task("Open https://example.com in browser.")
            await asyncio.wait_for(started.wait(), timeout=5)
            cancelled = await master.cancel_task(created["id"])
            assert cancelled["status"] == "CANCELLED"
            await asyncio.sleep(0.05)
            final = task_service.get_task(created["id"])
            assert final["status"] == "CANCELLED"
    finally:
        await master.stop()
        await laptop.stop()
        await bus.disconnect()


def test_screenshot_endpoint_serves_valid_file_and_blocks_traversal(tmp_path):
    from app import main as main_mod
    from app.api import routes_system

    shot = tmp_path / "test_shot.png"
    shot.write_bytes(b"\x89PNG\r\n\x1a\n")

    with patch.object(routes_system, "_SCREENSHOT_DIR", tmp_path):
        with TestClient(main_mod.app, raise_server_exceptions=True) as client:
            ok_resp = client.get("/screenshots/test_shot.png")
            assert ok_resp.status_code == 200
            assert ok_resp.content.startswith(b"\x89PNG")

            bad_resp = client.get("/screenshots/..%2F..%2F.env")
            assert bad_resp.status_code in (400, 404)
