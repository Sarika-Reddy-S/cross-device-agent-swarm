"""Direct single-agent endpoints (POST /camera/capture etc.) for testing an
agent in isolation without going through the full Master orchestration."""
import base64

from fastapi import APIRouter, HTTPException, UploadFile, File

from ..agents.camera_agent import CameraAgent
from ..automation.android import get_simulator

router = APIRouter()

_camera = CameraAgent(bus=None, agent_id="camera-standalone")


@router.post("/camera/capture")
async def camera_capture():
    try:
        return await _camera.execute_action("capture_and_extract_document", {})
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/camera/process")
async def camera_process(file: UploadFile = File(...)):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail="uploaded file is empty")
    b64 = base64.b64encode(data).decode()
    try:
        return await _camera.execute_action("capture_and_extract_document", {"image_base64": b64})
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/mobile/simulator/state")
async def simulator_state():
    return get_simulator().state()
