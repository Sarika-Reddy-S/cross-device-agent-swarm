"""Direct single-agent endpoints (POST /camera/capture etc.) for testing an
agent in isolation without going through the full Master orchestration."""
import base64

from fastapi import APIRouter, UploadFile, File

from ..agents.camera_agent import CameraAgent
from ..automation.android import get_simulator

router = APIRouter()

_camera = CameraAgent(bus=None, agent_id="camera-standalone")


@router.post("/camera/capture")
async def camera_capture():
    return await _camera.execute_action("capture_and_extract_document", {})


@router.post("/camera/process")
async def camera_process(file: UploadFile = File(...)):
    data = await file.read()
    b64 = base64.b64encode(data).decode()
    return await _camera.execute_action("capture_and_extract_document", {"image_base64": b64})


@router.get("/mobile/simulator/state")
async def simulator_state():
    return get_simulator().state()
