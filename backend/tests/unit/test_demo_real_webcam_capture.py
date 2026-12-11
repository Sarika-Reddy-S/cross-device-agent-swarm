"""Regression tests for DEMO MODE vs real webcam capture.

1. DEMO_MODE=true and a generic document capture may simulate, and must say so.
2. A connected, physical, or real webcam request cannot fall back to a sample image.
3. DEMO_MODE=false requires webcam hardware even when the wording is generic.
4. A simulated capture is never reported as a real webcam capture.

Selective dispatch stays camera-only for these capture requests.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.camera_agent import CameraAgent
from app.planner.task_decomposer import decompose
from app.services.verification_service import verify_result

GENERIC_CAPTURE = "Capture the document and extract the student information."
EXPLICIT_WEBCAM_REQUESTS = (
    "Capture the document using my connected webcam and extract its contents.",
    "Capture the document using my physical webcam and extract its contents.",
    "Capture the document using my real webcam and extract its contents.",
)
_OCR_TEXT = (
    "Student Name: Rahul Kumar\n"
    "Roll Number: 23CS104\n"
    "College: ABC Institute of Technology\n"
    "Branch: Computer Science and Engineering\n"
)


class _Vision:
    async def describe_image(self, image_bytes, prompt):
        return {"provider": "mock", "text": "view"}


def _ocr(*, real: bool) -> dict:
    if real:
        return {
            "engine": "tesseract",
            "ocr_mode": "REAL",
            "text": _OCR_TEXT,
            "confidence": 0.91,
        }
    return {
        "engine": "mock",
        "ocr_mode": "DEMO",
        "text": _OCR_TEXT,
        "confidence": 0.94,
        "error": "OCR dependency is unavailable",
    }


def _settings(*, demo_mode: bool, index=None):
    settings = MagicMock()
    settings.demo_mode = demo_mode
    settings.get_camera_index.return_value = index
    return settings


def _camera_plan(request: str) -> dict:
    plan = decompose(request)
    assert [task["agent"] for task in plan["tasks"]] == ["camera"]
    return plan["tasks"][0]["payload"]


async def _execute(payload: dict, *, demo_mode: bool, camera_index, ocr: dict, sample):
    agent = CameraAgent(bus=None, agent_id="cam-mode")

    def _refuse_hardware(_index):
        raise AssertionError("webcam hardware was opened")

    with patch("app.agents.camera_agent.settings", _settings(demo_mode=demo_mode)), \
         patch("app.agents.camera_agent.cached_camera_index", return_value=camera_index), \
         patch("app.agents.camera_agent._capture_frame", side_effect=_refuse_hardware), \
         patch("app.agents.camera_agent._load_sample_image", sample), \
         patch("app.agents.camera_agent.run_ocr", return_value=ocr), \
         patch("app.agents.camera_agent.get_vision_provider", new=AsyncMock(return_value=_Vision())):
        return await agent.execute_action("capture_and_extract_document", payload)


@pytest.mark.asyncio
async def test_demo_mode_generic_capture_is_explicitly_simulated():
    payload = _camera_plan(GENERIC_CAPTURE)
    assert payload.get("require_real") is not True

    sample = MagicMock(return_value=b"sample-image")
    result = await _execute(payload, demo_mode=True, camera_index=None, ocr=_ocr(real=False), sample=sample)

    sample.assert_called_once()
    assert result["capture_identity"] == "DEMO/SIMULATED"
    assert result["execution_mode"] == "DEMO/SIMULATED"
    assert result["mode"] == "simulated"
    assert result["source"] == "sample"
    accepted, reason = verify_result(
        "camera", "capture_and_extract_document", result, require_real=False
    )
    assert accepted is True
    assert reason == "DEMO/SIMULATED execution"


@pytest.mark.asyncio
@pytest.mark.parametrize("user_request", EXPLICIT_WEBCAM_REQUESTS)
async def test_explicit_webcam_request_refuses_sample_fallback(user_request):
    payload = _camera_plan(user_request)
    assert payload.get("require_real") is True

    sample = MagicMock(return_value=b"sample-image")
    agent = CameraAgent(bus=None, agent_id="cam-explicit")
    with patch("app.agents.camera_agent.settings", _settings(demo_mode=True)), \
         patch("app.agents.camera_agent.cached_camera_index", return_value=None), \
         patch("app.agents.camera_agent._load_sample_image", sample):
        with pytest.raises(RuntimeError, match="refusing demo sample fallback"):
            await agent.execute_action("capture_and_extract_document", payload)

    sample.assert_not_called()


@pytest.mark.asyncio
async def test_real_device_mode_generic_capture_requires_hardware():
    payload = _camera_plan("Capture the document and extract its contents.")
    assert payload.get("require_real") is not True

    sample = MagicMock(return_value=b"sample-image")
    agent = CameraAgent(bus=None, agent_id="cam-real-mode")
    with patch("app.agents.camera_agent.settings", _settings(demo_mode=False)), \
         patch("app.agents.camera_agent.cached_camera_index", return_value=None), \
         patch("app.agents.camera_agent._load_sample_image", sample):
        with pytest.raises(RuntimeError, match="refusing demo sample fallback"):
            await agent.execute_action("capture_and_extract_document", payload)

    sample.assert_not_called()


@pytest.mark.asyncio
async def test_real_device_mode_generic_capture_uses_webcam_hardware():
    payload = _camera_plan("Capture the document and extract its contents.")
    assert payload.get("require_real") is not True

    sample = MagicMock(return_value=b"sample-image")
    agent = CameraAgent(bus=None, agent_id="cam-real-frame")
    with patch("app.agents.camera_agent.settings", _settings(demo_mode=False)), \
         patch("app.agents.camera_agent.cached_camera_index", return_value=0), \
         patch("app.agents.camera_agent._capture_frame", return_value=b"frame-bytes") as capture, \
         patch("app.agents.camera_agent._load_sample_image", sample), \
         patch("app.agents.camera_agent.run_ocr", return_value=_ocr(real=True)), \
         patch("app.agents.camera_agent.get_vision_provider", new=AsyncMock(return_value=_Vision())):
        result = await agent.execute_action("capture_and_extract_document", payload)

    capture.assert_called_once_with(0)
    sample.assert_not_called()
    assert result["source"] == "webcam"
    assert result["capture_identity"] == "REAL_WEBCAM"
    assert result["mode"] == "real"
    assert result["execution_mode"] == "REAL"
    assert result["capture_identity"] != "DEMO/SIMULATED"
    accepted, _reason = verify_result(
        "camera", "capture_and_extract_document", result, require_real=True
    )
    assert accepted is True


@pytest.mark.asyncio
async def test_simulated_capture_is_never_represented_as_a_real_webcam():
    payload = _camera_plan(GENERIC_CAPTURE)
    sample = MagicMock(return_value=b"sample-image")
    result = await _execute(payload, demo_mode=True, camera_index=None, ocr=_ocr(real=False), sample=sample)

    assert result["source"] != "webcam"
    assert result["mode"] != "real"
    assert result["execution_mode"] != "REAL"
    assert result["capture_identity"] == "DEMO/SIMULATED"
    assert "camera_index" not in result
    assert "camera_info" not in result

    mislabeled = dict(result)
    mislabeled["source"] = "webcam"
    mislabeled["mode"] = "real"
    mislabeled["execution_mode"] = "REAL"
    accepted, reason = verify_result(
        "camera", "capture_and_extract_document", mislabeled, require_real=False
    )
    assert accepted is False
    assert "misrepresented" in reason
