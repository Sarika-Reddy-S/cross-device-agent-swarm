"""Unit tests covering Phase 1 stabilization fixes:
- Real Android ADB automation (binary screenshots, XML node focus/tap/verify, timeouts)
- Browser automation actions & DesktopAutomation cross-platform paths
- LLM-based task planning with allowlist/cycle validation and fallback
- Task state machine transition guards & orphan cleanup
- Working-directory-independent Settings loading and validation
"""
from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.automation.android import (
    AndroidAutomation,
    _escape_adb_text,
    _find_ui_node,
)
from app.automation.browser import BrowserAutomation, _is_allowed
from app.automation.desktop import DesktopAutomation
from app.config import Settings
from app.database import init_db
from app.llm.llm_provider import LLMProvider
from app.planner.action_planner import PlanValidationError, validate_plan
from app.planner.task_planner import plan_task_async
from app.services import task_service


SAMPLE_UI_XML = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="Student Name" resource-id="com.example:id/et_name"
        class="android.widget.EditText" focusable="true" clickable="true"
        bounds="[100,200][500,280]" />
  <node index="1" text="Roll Number" resource-id="com.example:id/et_roll"
        class="android.widget.EditText" focusable="true" clickable="true"
        bounds="[100,300][500,380]" />
  <node index="2" text="Submit" resource-id="com.example:id/btn_submit"
        class="android.widget.Button" focusable="true" clickable="true"
        bounds="[200,800][600,900]" />
</hierarchy>
"""


# ── Android real-device automation ───────────────────────────────────────────

def test_find_ui_node_locates_field_and_button():
    name_node = _find_ui_node(SAMPLE_UI_XML, "name", prefer_editable=True)
    assert name_node is not None
    assert name_node["center"] == (300, 240)

    btn_node = _find_ui_node(SAMPLE_UI_XML, "submit", prefer_clickable=True)
    assert btn_node is not None
    assert btn_node["center"] == (400, 850)


def test_escape_adb_text():
    assert _escape_adb_text("Rahul Kumar") == "Rahul%sKumar"
    assert "\\&" in _escape_adb_text("A&B")


@pytest.mark.asyncio
async def test_android_real_tap_uses_adb_not_simulator():
    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]):
        auto = AndroidAutomation()
    assert auto.real_device is True

    calls: list[tuple[str, ...]] = []

    def fake_adb(*args, timeout=10):
        calls.append(args)
        if "dump" in args:
            return SimpleNamespace(returncode=0, stdout="UI hierchary dumped", stderr="")
        if "cat" in args:
            return SimpleNamespace(returncode=0, stdout=SAMPLE_UI_XML, stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    before_screen = auto.simulator.screen
    before_log_len = len(auto.simulator.log)

    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]), \
         patch("app.automation.android._run_adb", side_effect=fake_adb):
        res = await auto.execute("tap", {"target": "submit"})

    assert res["status"] == "completed"
    assert res["mode"] == "real"
    assert res["coords"] == [400, 850]
    assert any("tap" in c and "400" in c and "850" in c for c in calls)
    # Simulator state/log must NOT be mutated by real execution
    assert auto.simulator.screen == before_screen
    assert len(auto.simulator.log) == before_log_len


@pytest.mark.asyncio
async def test_android_real_type_text_focuses_field_first():
    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]):
        auto = AndroidAutomation()

    calls: list[tuple[str, ...]] = []

    def fake_adb(*args, timeout=10):
        calls.append(args)
        if "dump" in args:
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if "cat" in args:
            return SimpleNamespace(returncode=0, stdout=SAMPLE_UI_XML, stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]), \
         patch("app.automation.android._run_adb", side_effect=fake_adb):
        res = await auto.execute("type_text", {"field": "name", "text": "Rahul Kumar"})

    assert res["status"] == "completed"
    assert res["focused_coords"] == [300, 240]
    assert any("tap" in c and "300" in c and "240" in c for c in calls)
    assert any("text" in c and "Rahul%sKumar" in c for c in calls)


@pytest.mark.asyncio
async def test_android_real_screenshot_binary_safe(tmp_path):
    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]):
        auto = AndroidAutomation()

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00\x01\x02" * 10
    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]), \
         patch("app.automation.android._run_adb_bytes",
               return_value=SimpleNamespace(returncode=0, stdout=png_bytes, stderr=b"")):
        res = await auto.execute("screenshot", {})

    assert res["status"] == "completed"
    assert res["mode"] == "real"
    assert os.path.isfile(res["screenshot"])
    with open(res["screenshot"], "rb") as f:
        assert f.read() == png_bytes
    os.unlink(res["screenshot"])


@pytest.mark.asyncio
async def test_android_real_rejects_corrupt_screenshot():
    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]):
        auto = AndroidAutomation()

    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]), \
         patch("app.automation.android._run_adb_bytes",
               return_value=SimpleNamespace(returncode=0, stdout=b"not-a-png", stderr=b"")):
        res = await auto.execute("screenshot", {})

    assert res["status"] == "failed"
    assert "PNG" in res["error"]


@pytest.mark.asyncio
async def test_android_real_handles_adb_timeout():
    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]):
        auto = AndroidAutomation()

    with patch("app.automation.android.list_devices", return_value=["emulator-5554"]), \
         patch("app.automation.android._run_adb", side_effect=subprocess.TimeoutExpired("adb", 10)):
        res = await auto.execute("home", {})

    assert res["status"] == "failed"
    assert "timed out" in res["error"].lower()


# ── Browser & Desktop automation ─────────────────────────────────────────────

def test_browser_allowlist():
    assert _is_allowed("https://example.com") is True
    assert _is_allowed("https://en.wikipedia.org/wiki/Special:Search") is True
    assert _is_allowed("https://evil.example.org") is False
    assert _is_allowed("file:///etc/passwd") is False


@pytest.mark.asyncio
async def test_browser_blocks_disallowed_domain():
    b = BrowserAutomation()
    res = await b.execute("navigate", {"url": "https://unauthorized.invalid/page"})
    assert res["status"] == "blocked"


def test_browser_actions_dispatch_cleanly(tmp_path):
    b = BrowserAutomation()
    fake_loc = MagicMock()
    fake_loc.count.return_value = 1
    fake_loc.select_option.return_value = ["cs"]

    fake_page = MagicMock()
    fake_page.url = "https://en.wikipedia.org/wiki/Special:Search"
    fake_page.title.return_value = "Search - Wikipedia"
    fake_page.inner_text.return_value = "ABC Institute of Technology"
    fake_page.is_closed.return_value = False
    fake_page.locator.return_value.first = fake_loc
    fake_page.go_back.return_value = MagicMock()

    def fake_shot(path):
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")

    fake_page.screenshot.side_effect = fake_shot

    with patch.object(b, "_ensure_page", return_value=fake_page), \
         patch("app.automation.browser.SCREENSHOT_DIR", str(tmp_path)):
        res_nav = b._run_sync("navigate", {"url": "https://en.wikipedia.org/wiki/Special:Search"})
        assert res_nav["status"] == "completed"

        res_search = b._run_sync("search_web", {"query": "ABC Institute"})
        assert res_search["status"] == "completed"
        assert res_search["query"] == "ABC Institute"
        fake_loc.fill.assert_called()
        fake_loc.press.assert_called_with("Enter", timeout=20000)

        res_click = b._run_sync("click", {"selector": "#btn"})
        assert res_click["status"] == "completed"

        res_type = b._run_sync("type", {"selector": "#input", "text": "hello"})
        assert res_type["status"] == "completed"

        res_select = b._run_sync("select", {"selector": "#dept", "value": "cs"})
        assert res_select["status"] == "completed"

        res_read = b._run_sync("read_page", {})
        assert res_read["status"] == "completed"
        assert "ABC Institute" in res_read["text"]

        res_shot = b._run_sync("take_screenshot", {})
        assert res_shot["status"] == "completed"

        res_back = b._run_sync("go_back", {})
        assert res_back["status"] == "completed"

        res_bad_search = b._run_sync("search_web", {})
        assert res_bad_search["status"] == "failed"


@pytest.mark.asyncio
async def test_desktop_automation_cross_platform_path(tmp_path):
    fake_img = MagicMock()
    fake_pyautogui = MagicMock()
    fake_pyautogui.screenshot.return_value = fake_img

    desk = DesktopAutomation(screenshot_dir=str(tmp_path))
    desk._available = True
    with patch.dict("sys.modules", {"pyautogui": fake_pyautogui}):
        res = await desk.execute("desktop_screenshot", {})

    assert res["status"] == "completed"
    assert res["screenshot"].startswith(str(tmp_path))
    assert not res["screenshot"].startswith("/tmp/")


# ── LLM Task Planning & DAG validation ───────────────────────────────────────

class _FakeLLM(LLMProvider):
    name = "ollama"

    def __init__(self, response: str):
        self._response = response

    async def is_available(self) -> bool:
        return True

    async def complete(self, prompt: str, system: str = "") -> str:
        return self._response


def test_validate_plan_rejects_cycles():
    with pytest.raises(PlanValidationError):
        validate_plan({
            "tasks": [
                {"id": "a", "agent": "camera", "action": "capture", "depends_on": ["b"]},
                {"id": "b", "agent": "laptop", "action": "open_url", "depends_on": ["a"]},
            ]
        })


@pytest.mark.asyncio
async def test_plan_task_async_uses_valid_llm_plan():
    llm = _FakeLLM(
        '```json\n'
        '{"objective": "Open example", "tasks": ['
        '{"id": "t1", "agent": "laptop", "action": "open_url", "depends_on": [], '
        '"payload": {"url": "https://example.com"}}'
        ']}\n```'
    )
    plan = await plan_task_async("Open example.com in browser", llm=llm)
    assert len(plan["tasks"]) == 1
    assert plan["tasks"][0]["agent"] == "laptop"
    assert plan["tasks"][0]["action"] == "open_url"
    assert plan["tasks"][0]["payload"]["url"] == "https://example.com"


@pytest.mark.asyncio
async def test_plan_task_async_falls_back_on_malformed_or_disallowed_llm_output():
    bad_action_llm = _FakeLLM(
        '{"objective": "bad", "tasks": [{"id": "t1", "agent": "laptop", "action": "exec_shell", "depends_on": []}]}'
    )
    plan = await plan_task_async("Capture the student document.", llm=bad_action_llm)
    assert plan["tasks"][0]["agent"] == "camera"
    assert plan["tasks"][0]["action"] == "capture_and_extract_document"

    malformed_llm = _FakeLLM("not valid json at all")
    plan2 = await plan_task_async("Search the website for ABC college.", llm=malformed_llm)
    assert plan2["tasks"][0]["agent"] == "laptop"
    assert plan2["tasks"][0]["action"] == "search_web"


# ── Task State Machine & Config ──────────────────────────────────────────────

def test_task_state_transitions_protect_terminal_states():
    init_db()
    t = task_service.create_task("Test cancellation state guard")
    assert task_service.update_task_status(t.id, "PLANNING") is True
    assert task_service.update_task_status(t.id, "CANCELLED", error="cancelled by user") is True
    # Cannot transition out of CANCELLED to COMPLETED or RUNNING
    assert task_service.update_task_status(t.id, "COMPLETED", result={"x": 1}) is False
    assert task_service.update_task_status(t.id, "RUNNING") is False
    fetched = task_service.get_task(t.id)
    assert fetched is not None
    assert fetched["status"] == "CANCELLED"


def test_fail_orphaned_tasks_marks_running_tasks_failed():
    init_db()
    t = task_service.create_task("Orphaned task")
    task_service.update_task_status(t.id, "RUNNING")
    count = task_service.fail_orphaned_tasks("server restart")
    assert count >= 1
    fetched = task_service.get_task(t.id)
    assert fetched is not None
    assert fetched["status"] == "FAILED"
    assert fetched["error"] == "server restart"


def test_settings_loads_from_any_cwd_and_validates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = Settings()
    assert s.mqtt_port == 1883
    with pytest.raises(ValueError):
        Settings(mqtt_port=99999)
    with pytest.raises(ValueError):
        Settings(max_task_retries=-1)
    with pytest.raises(ValueError):
        Settings(ollama_base_url="ftp://invalid")
