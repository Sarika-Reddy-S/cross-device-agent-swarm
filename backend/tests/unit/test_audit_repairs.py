"""Unit tests covering the engineering audit repairs:
- Ollama connectivity + model availability checks and prompt sanitization
- Camera frame validation, image saving, OCR confidence/error handling, parser fields
- Desktop file operations (spaces, relative read_file resolution, write/list/move)
- Android multi-device selection, configured device enforcement, unauthorized state
- Central ACTION_REGISTRY consistency
"""
from __future__ import annotations

import base64
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.agents.camera_agent import CameraAgent, _capture_frame
from app.agents.laptop_agent import LaptopAgent
from app.agents.master_agent import MasterAgent
from app.agents.mobile_agent import MobileAgent
from app.automation.android import AndroidAutomation, list_device_states
from app.automation.desktop import DesktopAutomation, find_local_file
from app.communication.mqtt_client import InProcessBus, MQTTBus
from app.database import init_db
from app.llm.llm_provider import (
    MockProvider,
    OllamaProvider,
    extract_json_object,
    get_llm_provider,
)
from app.planner.action_planner import ACTION_REGISTRY, ALLOWED_ACTIONS, is_action_supported
from app.planner.task_decomposer import parse_llm_plan
from app.planner.task_planner import plan_task_async
from app.vision.document_parser import parse_document
from app.vision.ocr import run_ocr
from app.vision.vision_provider import OllamaVisionProvider


@pytest.fixture(autouse=True)
def _reset_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


# ── LLM & Planner ─────────────────────────────────────────────────────────────

def test_extract_json_object_tolerates_prose_around_fence():
    raw = (
        "Sure, here is your execution plan:\n"
        "```json\n"
        '{"objective": "Find resume", "tasks": [{"id": "t1", "agent": "laptop", "action": "find_file", "depends_on": []}]}\n'
        "```\n"
        "Let me know if you need more."
    )
    parsed = extract_json_object(raw)
    assert parsed["objective"] == "Find resume"
    assert parsed["tasks"][0]["action"] == "find_file"


def test_extract_json_object_rejects_empty_or_invalid():
    with pytest.raises(ValueError):
        extract_json_object("")
    with pytest.raises(ValueError):
        extract_json_object("no json here at all")


@pytest.mark.asyncio
async def test_ollama_provider_checks_installed_model_in_tags():
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"models": [{"name": "qwen2.5-coder:1.5b"}]}

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get.return_value = resp

    with patch("app.llm.llm_provider.httpx.AsyncClient", return_value=mock_client):
        ok_provider = OllamaProvider(base_url="http://localhost:11434", model="qwen2.5-coder:1.5b")
        ok, err = await ok_provider.check_availability()
        assert ok is True
        assert err is None

        missing_provider = OllamaProvider(base_url="http://localhost:11434", model="qwen2.5")
        ok2, err2 = await missing_provider.check_availability()
        assert ok2 is False
        assert err2 is not None
        assert "not installed" in err2
        assert "qwen2.5-coder:1.5b" in err2


@pytest.mark.asyncio
async def test_vision_provider_checks_vision_model_installed():
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"models": [{"name": "qwen2.5-coder:1.5b"}]}

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get.return_value = resp

    with patch("app.vision.vision_provider.httpx.AsyncClient", return_value=mock_client):
        vp = OllamaVisionProvider(base_url="http://localhost:11434", model="llava")
        ok, err = await vp.check_availability()
        assert ok is False
        assert "llava" in (err or "")


@pytest.mark.asyncio
async def test_get_llm_provider_prefers_ollama_in_prod_and_falls_back_on_error():
    prod_settings = SimpleNamespace(
        demo_mode=False,
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen2.5-coder:1.5b",
    )
    with patch("app.llm.llm_provider.settings", prod_settings), \
         patch.object(OllamaProvider, "is_available", new=AsyncMock(return_value=True)):
        p = await get_llm_provider()
        assert isinstance(p, OllamaProvider)
        assert p.model == "qwen2.5-coder:1.5b"

    with patch("app.llm.llm_provider.settings", prod_settings), \
         patch.object(OllamaProvider, "check_availability", new=AsyncMock(return_value=(False, "Ollama unreachable"))):
        p2 = await get_llm_provider()
        assert isinstance(p2, MockProvider)
        assert "ollama" in (p2.reason or "").lower()


@pytest.mark.asyncio
async def test_plan_task_async_reports_provider_and_fallback_reason():
    class _GoodLLM:
        name = "ollama"
        model = "qwen2.5-coder:1.5b"

        async def is_available(self):
            return True

        async def complete(self, prompt, system=""):
            return (
                '{"objective": "Find resume", "tasks": [{"id": "t1", "agent": "laptop", '
                '"action": "find_file", "depends_on": [], "payload": {"query": "resume", "scope": "desktop"}}]}'
            )

    plan = await plan_task_async(
        "Find a particular resume in my desktop and return its exact file path.",
        llm=_GoodLLM(),
    )
    assert plan["planner_provider"] == "ollama"
    assert plan["planner_model"] == "qwen2.5-coder:1.5b"
    assert [t["agent"] for t in plan["tasks"]] == ["laptop"]

    class _BadLLM:
        name = "ollama"
        model = "qwen2.5-coder:1.5b"

        async def is_available(self):
            return True

        async def complete(self, prompt, system=""):
            return '{"tasks": [{"id": "t1", "agent": "laptop", "action": "exec_shell", "depends_on": []}]}'

    fallback = await plan_task_async(
        "Find a particular resume in my desktop and return its exact file path.",
        llm=_BadLLM(),
    )
    assert fallback["planner_provider"] == "rule_based_fallback"
    assert "not allowed" in (fallback.get("planner_fallback_reason") or "")
    assert fallback["tasks"][0]["action"] == "find_file"


def test_parse_llm_plan_strips_hallucinated_student_fields():
    raw = (
        '{"objective": "Fill form", "tasks": ['
        '{"id": "t1", "agent": "laptop", "action": "find_file", "depends_on": [], "payload": {"query": "student_info.txt", "scope": "desktop"}},'
        '{"id": "t2", "agent": "laptop", "action": "read_file", "depends_on": ["t1"], "payload": {}},'
        '{"id": "t3", "agent": "mobile", "action": "fill_student_form", "depends_on": ["t2"], '
        '"payload": {"fields": {"name": "John Doe", "roll_number": "000"}}}'
        "]}"
    )
    plan = parse_llm_plan(
        raw,
        "Read student information from student_info.txt on my desktop and enter it into the Android registration form.",
    )
    fill_task = next(t for t in plan["tasks"] if t["action"] == "fill_student_form")
    assert "fields" not in (fill_task.get("payload") or {})


def test_parse_llm_plan_assigns_unique_subtask_ids_across_plans():
    raw = '{"objective": "Open", "tasks": [{"id": "t1", "agent": "laptop", "action": "open_url", "depends_on": []}, {"id": "t2", "agent": "laptop", "action": "read_page", "depends_on": ["t1"]}]}'
    p1 = parse_llm_plan(raw, "Open https://example.com and read it")
    p2 = parse_llm_plan(raw, "Open https://example.com and read it")
    assert p1["tasks"][0]["id"] != p2["tasks"][0]["id"]
    assert p1["tasks"][1]["depends_on"] == [p1["tasks"][0]["id"]]
    assert p2["tasks"][1]["depends_on"] == [p2["tasks"][0]["id"]]


# ── Camera & OCR ──────────────────────────────────────────────────────────────

def test_capture_frame_rejects_empty_frame():
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.read.return_value = (True, np.array([], dtype=np.uint8))

    with patch("app.agents.camera_agent.cv2.VideoCapture", return_value=mock_cap):
        with pytest.raises(RuntimeError, match="valid frame"):
            _capture_frame(0)
    mock_cap.release.assert_called_once()


def test_ocr_validation_and_real_confidence():
    empty_res = run_ocr(b"", allow_demo=True)
    assert empty_res["ocr_mode"] == "ERROR"

    buf = BytesIO()
    img = Image.new("RGB", (300, 120), color=(255, 255, 255))
    ImageDraw.Draw(img).text((10, 10), "Student Name: Asha", fill=(0, 0, 0))
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    fake_tess = MagicMock()
    fake_tess.Output.DICT = "DICT"
    fake_tess.get_languages.return_value = ["eng"]
    fake_tess.image_to_string.return_value = "Student Name: Asha\nRoll Number: 24CS11"
    fake_tess.image_to_data.return_value = {
        "text": ["Student", "Name:", "Asha", ""],
        "conf": ["92", "88", "96", "-1"],
    }

    with patch("app.vision.ocr._find_tesseract_cmd", return_value="tesseract"), \
         patch("app.vision.ocr._TESSERACT_AVAILABLE", True), \
         patch.dict("sys.modules", {"pytesseract": fake_tess}):
        res = run_ocr(png_bytes, allow_demo=False)
        assert res["ocr_mode"] == "REAL"
        assert res["engine"] == "tesseract"
        assert res["confidence"] == 0.92
        assert "Asha" in res["text"]

        bad_lang = run_ocr(png_bytes, allow_demo=False, lang="fra")
        assert bad_lang["ocr_mode"] == "ERROR"
        assert "not available" in bad_lang["error"]


def test_parse_document_extracts_extended_fields_without_invention():
    text = (
        "Student Name: Meera Krishnan\n"
        "Registration Number: REG-2026-88\n"
        "Email: meera.k@example.edu\n"
        "Phone: +91 98765 43210\n"
        "Date: 2026-08-15\n"
    )
    parsed = parse_document(text, 0.9)
    assert parsed["fields"]["name"] == "Meera Krishnan"
    assert parsed["fields"]["registration_number"] == "REG-2026-88"
    assert parsed["fields"]["email"] == "meera.k@example.edu"
    assert parsed["fields"]["phone"] == "+91 98765 43210"
    assert parsed["fields"]["date"] == "2026-08-15"
    assert "roll_number" not in parsed["fields"]


@pytest.mark.asyncio
async def test_camera_agent_saves_uploaded_image_and_rejects_bad_base64(tmp_path):
    agent = CameraAgent(bus=None, agent_id="cam-upload")
    with pytest.raises(RuntimeError, match="Invalid base64"):
        await agent.execute_action("capture_and_extract_document", {"image_base64": "!!!not-base64!!!"})

    buf = BytesIO()
    img = Image.new("RGB", (320, 140), color=(255, 255, 255))
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    save_dest = tmp_path / "captured.png"

    fake_ocr = {
        "engine": "tesseract",
        "ocr_mode": "REAL",
        "text": "Hello Document",
        "confidence": 0.91,
    }

    class _MockVis:
        name = "mock"

        async def describe_image(self, _b, _p):
            return {"provider": "mock", "text": "doc"}

    with patch("app.agents.camera_agent.run_ocr", return_value=fake_ocr), \
         patch("app.agents.camera_agent.get_vision_provider", new=AsyncMock(return_value=_MockVis())):
        res = await agent.execute_action(
            "capture_and_extract_document",
            {"image_base64": b64, "require_student_fields": False, "save_path": str(save_dest)},
        )
    assert res["image_path"] == str(save_dest.resolve())
    assert save_dest.is_file()
    assert res["source"] == "uploaded"
    assert res["ocr_mode"] == "REAL"


# ── Desktop File Operations ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_desktop_find_spaces_relative_read_write_list_move(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    spaced = desktop / "Surya Final Resume 2026.pdf"
    spaced.write_text("pdf-bytes", encoding="utf-8")
    info = desktop / "student_info.txt"
    info.write_text("Student Name: Kavya\nRoll Number: 24CS09\nCollege: IIT\nBranch: CS\n", encoding="utf-8")

    with patch("app.automation.desktop.Path.home", return_value=tmp_path):
        found = find_local_file("Final Resume 2026", scope="desktop")
        assert found["status"] == "completed"
        assert found["file_path"] == str(spaced.resolve())

        desk = DesktopAutomation(screenshot_dir=str(tmp_path))
        # Relative filename + query passed directly to read_file (as LLM sometimes does)
        read_res = await desk.execute("read_file", {"query": "student_info.txt", "scope": "desktop"})
        assert read_res["status"] == "completed"
        assert read_res["file_path"] == str(info.resolve())
        assert read_res["fields"]["name"] == "Kavya"

        created = await desk.execute("create_file", {"file_path": "notes.txt", "content": "hello", "directory": "desktop"})
        assert created["status"] == "completed"
        assert created["verified"] is True

        listed = await desk.execute("list_dir", {"scope": "desktop"})
        assert listed["status"] == "completed"
        assert any(e["name"] == "notes.txt" for e in listed["entries"])

        moved_dest = tmp_path / "Archive" / "notes_moved.txt"
        moved = await desk.execute("move_file", {"source": created["file_path"], "destination": str(moved_dest)})
        assert moved["status"] == "completed"
        assert moved_dest.is_file()


# ── Android Multi-Device Selection & States ─────────────────────────────────────

def test_android_list_device_states_detects_unauthorized_and_offline():
    fake_proc = SimpleNamespace(
        returncode=0,
        stdout="List of devices attached\nSER123\tdevice\nSER456\tunauthorized\nSER789\toffline\n",
        stderr="",
    )
    with patch("app.automation.android._adb_available", return_value=True), \
         patch("app.automation.android._run_adb", return_value=fake_proc):
        states = list_device_states(use_cache=False)
    assert states["ready"] == ["SER123"]
    assert states["unauthorized"] == ["SER456"]
    assert states["offline"] == ["SER789"]


@pytest.mark.asyncio
async def test_android_multiple_devices_require_explicit_selection():
    with patch("app.automation.android.list_devices", return_value=["dev-A", "dev-B"]):
        auto = AndroidAutomation()
        # Ambiguous: must fail rather than silently choosing dev-A
        res_ambig = await auto.execute("screenshot", {})
        assert res_ambig["status"] == "failed"
        assert "Multiple Android devices" in res_ambig["error"]

        # Missing configured device: must fail rather than falling back to dev-A
        res_wrong = await auto.execute("home", {"device_id": "dev-MISSING"})
        assert res_wrong["status"] == "failed"
        assert "dev-MISSING" in res_wrong["error"]

        # Explicit device_id: routes ONLY to dev-B
        with patch("app.automation.android._run_adb", return_value=SimpleNamespace(returncode=0, stdout="", stderr="")) as adb_mock:
            res_ok = await auto.execute("home", {"device_id": "dev-B"})
        assert res_ok["status"] == "completed"
        assert res_ok["device"] == "dev-B"
        adb_mock.assert_called_once()
        assert adb_mock.call_args[0][:2] == ("-s", "dev-B")


# ── Central Action Registry & Master Validation ───────────────────────────────

def test_action_registry_matches_agent_capabilities():
    for agent_type, actions in ALLOWED_ACTIONS.items():
        for action in actions:
            assert is_action_supported(agent_type, action)
            assert (agent_type, action) in ACTION_REGISTRY

    assert set(ALLOWED_ACTIONS["camera"]).issubset(set(CameraAgent.capabilities))
    assert set(ALLOWED_ACTIONS["laptop"]).issubset(set(LaptopAgent.capabilities))
    assert set(ALLOWED_ACTIONS["mobile"]).issubset(set(MobileAgent.capabilities))


@pytest.mark.asyncio
async def test_master_rejects_unsupported_action_before_dispatch():
    import uuid
    init_db()
    bus = MQTTBus(client_id="master-unsupported-act")
    await bus.connect()
    master = MasterAgent(bus)
    sub_id = f"sub-bad-{uuid.uuid4().hex[:8]}"
    try:
        from app.services import task_service
        t = task_service.create_task("bad subtask test")
        task_service.create_subtasks(t.id, {
            "objective": "bad",
            "tasks": [{"id": sub_id, "agent": "laptop", "action": "drop_database", "depends_on": []}],
        })
        ok = await master._run_subtask(t.id, {"id": sub_id, "agent": "laptop", "action": "drop_database", "depends_on": []})
        assert ok is False
        fetched = task_service.get_task(t.id)
        assert fetched["subtasks"][0]["status"] == "FAILED"
        assert "Unsupported action" in fetched["subtasks"][0]["error"]
    finally:
        await master.stop()
        await bus.disconnect()
