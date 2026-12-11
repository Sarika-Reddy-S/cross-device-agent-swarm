"""Tests for selective agent dispatch, desktop file search, real-hardware guards,
availability vs selection separation, and end-to-end execution across the 4 test scenarios."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.camera_agent import CameraAgent
from app.agents.laptop_agent import LaptopAgent
from app.agents.master_agent import MasterAgent
from app.agents.mobile_agent import MobileAgent
from app.automation.android import AndroidAutomation
from app.automation.desktop import find_local_file, read_local_file
from app.communication.mqtt_client import InProcessBus, MQTTBus
from app.database import init_db
from app.planner.action_planner import PlanValidationError
from app.planner.task_decomposer import decompose
from app.services.verification_service import verify_result


@pytest.fixture(autouse=True)
def _reset_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


# ── Planner Selection Tests (Scenarios 1-4 + Edge Cases) ─────────────────────

def test_scenario_1_desktop_file_search_selects_only_laptop():
    plan = decompose("Find a particular resume in my desktop and return its exact file path.")
    agents = [t["agent"] for t in plan["tasks"]]
    actions = [t["action"] for t in plan["tasks"]]
    assert agents == ["laptop"]
    assert actions == ["find_file"]
    assert plan["tasks"][0]["payload"]["scope"] == "desktop"
    assert "resume" in plan["tasks"][0]["payload"]["query"].lower()


def test_desktop_document_file_search_does_not_trigger_camera():
    plan = decompose("Search for resume_document.pdf on my desktop and return its path.")
    agents = [t["agent"] for t in plan["tasks"]]
    assert agents == ["laptop"]
    assert plan["tasks"][0]["action"] == "find_file"


def test_webcam_ocr_selects_only_camera_and_requires_real_hardware():
    plan = decompose("Run webcam OCR and extract the text.")
    agents = [t["agent"] for t in plan["tasks"]]
    assert agents == ["camera"]
    assert plan["tasks"][0]["action"] == "capture_and_extract_document"
    assert plan["tasks"][0]["payload"]["require_real"] is True


def test_plain_document_capture_stays_demo_capable():
    plan = decompose("Capture the document and extract the student information.")
    assert [t["agent"] for t in plan["tasks"]] == ["camera"]
    assert plan["tasks"][0]["payload"].get("require_real") is not True


def test_scenario_2_document_capture_selects_only_camera():
    plan = decompose("Capture the document using my connected webcam and extract its contents.")
    agents = [t["agent"] for t in plan["tasks"]]
    assert agents == ["camera"]
    payload = plan["tasks"][0]["payload"]
    assert payload.get("require_real") is True
    assert payload.get("require_student_fields") is False


def test_scenario_3_inline_fields_selects_only_mobile():
    plan = decompose(
        "Enter student Name: Alice Sharma, Roll Number: 24CS001, "
        "College: MIT, Branch: CSE into my connected Android registration form."
    )
    agents = {t["agent"] for t in plan["tasks"]}
    assert agents == {"mobile"}
    fill = next(t for t in plan["tasks"] if t["action"] == "fill_student_form")
    assert fill["payload"]["fields"]["name"] == "Alice Sharma"
    assert fill["payload"]["require_real"] is True


def test_scenario_3_desktop_file_to_mobile_excludes_camera():
    plan = decompose(
        "Read student information from student_info.txt on my desktop and enter it "
        "into my connected Android registration form."
    )
    agents = [t["agent"] for t in plan["tasks"]]
    assert "camera" not in agents
    assert agents[:2] == ["laptop", "laptop"]
    assert [t["action"] for t in plan["tasks"][:2]] == ["find_file", "read_file"]
    assert set(agents[2:]) == {"mobile"}


def test_scenario_3_read_student_info_without_source_requires_camera_and_mobile_not_laptop():
    plan = decompose("Read student information and enter it into my connected Android registration form.")
    agents = [t["agent"] for t in plan["tasks"]]
    assert "laptop" not in agents
    assert agents[0] == "camera"
    assert plan["tasks"][0]["payload"]["require_real"] is True
    assert "mobile" in agents
    fill = next(t for t in plan["tasks"] if t["action"] == "fill_student_form")
    assert fill["payload"]["require_real"] is True


def test_scenario_4_cross_device_workflow_selects_all_three_in_order():
    plan = decompose(
        "Capture a document, extract information, search for relevant information "
        "on the laptop, and enter the information into an Android application."
    )
    agents = [t["agent"] for t in plan["tasks"]]
    assert agents == ["camera", "laptop", "mobile", "mobile", "mobile"]
    cam = plan["tasks"][0]
    lap = plan["tasks"][1]
    mob_open = plan["tasks"][2]
    assert lap["action"] == "search_web"
    assert lap["depends_on"] == [cam["id"]]
    assert mob_open["depends_on"] == [lap["id"]]


def test_web_form_does_not_trigger_mobile():
    plan = decompose("Open https://example.com and fill the web form on the website.")
    agents = {t["agent"] for t in plan["tasks"]}
    assert "mobile" not in agents
    assert "camera" not in agents
    assert agents == {"laptop"}


def test_unsupported_request_fails_instead_of_camera_fallback():
    with pytest.raises(PlanValidationError):
        decompose("Order a pepperoni pizza and play jazz music.")


# ── Desktop File Search & Read Tests ─────────────────────────────────────────

def test_find_local_file_returns_exact_path_and_fails_when_missing(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    resume = desktop / "Rahul_Resume_2026.pdf"
    resume.write_text("Resume content", encoding="utf-8")

    found = find_local_file("resume", directory=str(desktop))
    assert found["status"] == "completed"
    assert found["verified"] is True
    assert found["file_path"] == str(resume.resolve())

    missing = find_local_file("nonexistent_cv_xyz", directory=str(desktop))
    assert missing["status"] == "failed"
    assert missing["verified"] is False
    assert missing["file_path"] is None


def test_read_local_file_parses_student_fields(tmp_path):
    info = tmp_path / "student_info.txt"
    info.write_text(
        "Student Name: Priya Nair\n"
        "Roll Number: 24EC205\n"
        "College: NIT Calicut\n"
        "Branch: Electronics\n",
        encoding="utf-8",
    )
    res = read_local_file(str(info))
    assert res["status"] == "completed"
    assert res["fields"]["name"] == "Priya Nair"
    assert res["fields"]["roll_number"] == "24EC205"


# ── Hardware Fallback & Verification Guards ──────────────────────────────────

@pytest.mark.asyncio
async def test_camera_require_real_fails_without_demo_fallback_when_no_webcam():
    agent = CameraAgent(bus=None, agent_id="cam-real-check")
    with patch("app.agents.camera_agent.settings") as ms, \
         patch("app.agents.camera_agent.cached_camera_index", return_value=None):
        ms.get_camera_index.return_value = None
        ms.demo_mode = True
        with pytest.raises(RuntimeError, match="refusing demo sample fallback"):
            await agent.execute_action("capture_and_extract_document", {"require_real": True})


@pytest.mark.asyncio
async def test_camera_real_webcam_does_not_substitute_mock_ocr_text():
    import numpy as np
    import cv2

    agent = CameraAgent(bus=None, agent_id="cam-webcam-no-tess")
    img = np.full((100, 200, 3), 255, dtype=np.uint8)
    _, buf = cv2.imencode(".png", img)

    with patch("app.agents.camera_agent.settings") as ms, \
         patch("app.agents.camera_agent.cached_camera_index", return_value=0), \
         patch("app.agents.camera_agent._capture_frame", return_value=buf.tobytes()), \
         patch("app.vision.ocr._TESSERACT_AVAILABLE", False), \
         patch("app.vision.ocr.tesseract_available", return_value=False):
        ms.get_camera_index.return_value = None
        ms.demo_mode = True
        with pytest.raises(RuntimeError, match="Tesseract OCR is not installed"):
            await agent.execute_action("capture_and_extract_document", {"require_real": True})


@pytest.mark.asyncio
async def test_android_require_real_refuses_simulator_fallback():
    with patch("app.automation.android.list_devices", return_value=[]):
        auto = AndroidAutomation()
        res = await auto.execute("launch_app", {"require_real": True})
    assert res["status"] == "failed"
    assert res["mode"] == "unavailable"
    assert "refusing simulator fallback" in res["error"]


@pytest.mark.asyncio
async def test_android_require_real_names_missing_adb():
    with patch("app.automation.android.list_devices", return_value=[]), \
         patch("app.automation.android._adb_available", return_value=False):
        auto = AndroidAutomation()
        res = await auto.execute("launch_app", {"require_real": True})
    assert res["status"] == "failed"
    assert res["mode"] == "unavailable"
    assert "ADB is unavailable" in res["error"]
    assert "refusing simulator fallback" in res["error"]


def test_offline_unselected_agents_do_not_block_an_unrelated_task():
    master = MasterAgent(bus=None)
    master._running = True
    master._agent_statuses = {
        "camera": {"camera-1": "OFFLINE"},
        "mobile": {"mobile-1": "OFFLINE"},
        "laptop": {"laptop-1": "READY"},
    }
    plan = decompose("Find a particular resume in my desktop and return its exact file path.")
    assert [t["agent"] for t in plan["tasks"]] == ["laptop"]
    assert master._unavailable_required_agents(plan) == []


def test_offline_required_agent_is_reported_even_when_others_are_ready():
    master = MasterAgent(bus=None)
    master._running = True
    master._agent_statuses = {
        "camera": {"camera-1": "OFFLINE"},
        "laptop": {"laptop-1": "READY"},
    }
    plan = decompose("Capture the document using my connected webcam and extract its contents.")
    assert master._unavailable_required_agents(plan) == [("camera", "OFFLINE")]


def test_verification_rejects_empty_find_file_and_demo_when_real_required():
    ok, _ = verify_result("laptop", "find_file", {"status": "completed", "matches": [], "file_path": None})
    assert ok is False

    ok2, _ = verify_result("camera", "capture_and_extract_document", {"mode": "demo", "confidence": 0.95}, require_real=True)
    assert ok2 is False


# ── End-to-End Selective Master Execution ────────────────────────────────────

@pytest.mark.asyncio
async def test_master_runs_only_laptop_for_desktop_resume_search(tmp_path):
    init_db()
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    resume = desktop / "Surya_Resume.pdf"
    resume.write_text("resume", encoding="utf-8")

    bus = MQTTBus(client_id="e2e-selective-1")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, agent_id="camera-sel")
    laptop = LaptopAgent(bus, agent_id="laptop-sel")
    mobile = MobileAgent(bus, agent_id="mobile-sel")
    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()

    cam_spy = AsyncMock(side_effect=camera.execute_action)
    mob_spy = AsyncMock(side_effect=mobile.execute_action)
    camera.execute_action = cam_spy  # type: ignore[method-assign]
    mobile.execute_action = mob_spy  # type: ignore[method-assign]

    try:
        with patch("app.automation.desktop.Path.home", return_value=tmp_path):
            res = await master.run_task("Find a particular resume in my desktop and return its exact file path.")
        assert res["status"] == "COMPLETED"
        assert [s["agent"] for s in res["subtasks"]] == ["laptop"]
        assert res["result"]["file_path"] == str(resume.resolve())
        cam_spy.assert_not_called()
        mob_spy.assert_not_called()
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await camera.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_master_fails_when_desktop_resume_missing(tmp_path):
    init_db()
    desktop = tmp_path / "Desktop"
    desktop.mkdir()

    bus = MQTTBus(client_id="e2e-selective-missing")
    await bus.connect()
    master = MasterAgent(bus)
    laptop = LaptopAgent(bus, agent_id="laptop-sel-miss")
    await master.start()
    await laptop.start()
    try:
        with patch("app.automation.desktop.Path.home", return_value=tmp_path):
            res = await master.run_task("Find a particular resume in my desktop and return its exact file path.")
        assert res["status"] == "FAILED"
        assert [s["agent"] for s in res["subtasks"]] == ["laptop"]
    finally:
        await master.stop()
        await laptop.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_master_fails_when_required_agent_is_offline():
    init_db()
    bus = MQTTBus(client_id="e2e-offline")
    await bus.connect()
    master = MasterAgent(bus)
    laptop = LaptopAgent(bus, agent_id="laptop-only")
    await master.start()
    await laptop.start()
    # Camera is NOT started / unavailable
    try:
        res = await master.run_task("Capture the document and extract the student information.")
        assert res["status"] == "FAILED"
        assert "unavailable" in (res.get("error") or "").lower()
        assert res["subtasks"] == []
    finally:
        await master.stop()
        await laptop.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_master_test2_fails_when_connected_webcam_missing():
    init_db()
    bus = MQTTBus(client_id="e2e-test2-nowebcam")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, agent_id="camera-nowebcam")
    laptop = LaptopAgent(bus, agent_id="laptop-unused")
    mobile = MobileAgent(bus, agent_id="mobile-unused")
    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()

    try:
        with patch("app.agents.camera_agent.cached_camera_index", return_value=None), \
             patch("app.agents.camera_agent.settings") as ms:
            ms.get_camera_index.return_value = None
            ms.demo_mode = True
            res = await master.run_task("Capture the document using my connected webcam and extract its contents.")
        assert res["status"] == "FAILED"
        assert [s["agent"] for s in res["subtasks"]] == ["camera"]
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await camera.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_master_test3_fails_when_connected_android_missing():
    init_db()
    bus = MQTTBus(client_id="e2e-test3-nophone")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, agent_id="camera-t3")
    laptop = LaptopAgent(bus, agent_id="laptop-t3")
    mobile = MobileAgent(bus, agent_id="mobile-t3")
    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()

    try:
        with patch("app.automation.android.list_devices", return_value=[]):
            res = await master.run_task(
                "Enter student Name: Alice, Roll Number: 24CS001, College: MIT, Branch: CSE "
                "into my connected Android registration form."
            )
        assert res["status"] == "FAILED"
        assert {s["agent"] for s in res["subtasks"]} == {"mobile"}
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await camera.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_master_test3_desktop_file_to_mobile_excludes_camera(tmp_path):
    init_db()
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    info = desktop / "student_info.txt"
    info.write_text(
        "Student Name: Priya Nair\n"
        "Roll Number: 24EC205\n"
        "College: NIT Calicut\n"
        "Branch: Electronics\n",
        encoding="utf-8",
    )

    bus = MQTTBus(client_id="e2e-test3-file")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, agent_id="camera-t3f")
    laptop = LaptopAgent(bus, agent_id="laptop-t3f")
    mobile = MobileAgent(bus, agent_id="mobile-t3f")
    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()

    cam_spy = AsyncMock(side_effect=camera.execute_action)
    camera.execute_action = cam_spy  # type: ignore[method-assign]

    try:
        with patch("app.automation.desktop.Path.home", return_value=tmp_path), \
             patch("app.automation.android.list_devices", return_value=[]):
            res = await master.run_task(
                "Read student information from student_info.txt on my desktop and enter it "
                "into the Android registration form."
            )
        assert res["status"] == "COMPLETED"
        agents = [s["agent"] for s in res["subtasks"]]
        assert "camera" not in agents
        assert agents[:2] == ["laptop", "laptop"]
        assert set(agents[2:]) == {"mobile"}
        assert res["mobile_form_state"]["name"] == "Priya Nair"
        assert res["mobile_form_state"]["roll_number"] == "24EC205"
        cam_spy.assert_not_called()
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await camera.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_master_test4_cross_device_executes_all_three_in_order():
    init_db()
    bus = MQTTBus(client_id="e2e-test4-all")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, agent_id="camera-t4")
    laptop = LaptopAgent(bus, agent_id="laptop-t4")
    mobile = MobileAgent(bus, agent_id="mobile-t4")
    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()

    try:
        with patch.object(
            laptop.browser,
            "execute",
            new=AsyncMock(return_value={"status": "completed", "title": "Search", "url": "https://example.com"}),
        ), patch("app.automation.android.list_devices", return_value=[]):
            res = await master.run_task(
                "Capture a document, extract information, search for relevant information "
                "on the laptop, and enter the information into an Android application."
            )
        assert res["status"] == "COMPLETED"
        agents = [s["agent"] for s in res["subtasks"]]
        assert agents == ["camera", "laptop", "mobile", "mobile", "mobile"]
        assert res["result"]["agents_executed"] == ["camera", "laptop", "mobile"]
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await camera.stop()
        await bus.disconnect()
