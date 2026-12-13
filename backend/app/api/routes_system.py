"""System status and health endpoints, including real hardware detection."""
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from ..config import settings
from ..services import execution_service
from ..vision.ocr import get_available_languages, tesseract_available

router = APIRouter()
_SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "screenshots"


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/system/status")
async def system_status(request_app=None):
    from ..main import app_state
    bus = app_state.get("bus")
    mqtt_connected = bus.is_connected() if bus is not None else app_state.get("mqtt_connected", False)
    mqtt_mode = bus.connection_mode() if bus is not None else app_state.get("mqtt_mode", "unknown")
    return {
        "app_env": settings.app_env,
        "deployment_mode": app_state.get("deployment_mode", settings.deployment_mode),
        "demo_mode": settings.demo_mode,
        "mqtt": {
            "connected": mqtt_connected,
            "mode": mqtt_mode,
            "host": settings.mqtt_host,
            "port": settings.mqtt_port,
            "strict": settings.mqtt_strict,
        },
        "ai_provider": app_state.get("ai_provider", "unknown"),
        "ai_model": app_state.get("ai_model", settings.ollama_model),
        "ai_provider_reason": app_state.get("ai_provider_reason"),
        "vision_provider": app_state.get("vision_provider", "unknown"),
        "vision_model": app_state.get("vision_model", settings.ollama_vision_model),
        "vision_provider_reason": app_state.get("vision_provider_reason"),
        "ocr": {
            "tesseract_available": tesseract_available(),
            "languages": get_available_languages(),
        },
        "database": "connected",
        "metrics": execution_service.metrics_summary(),
        "hardware": app_state.get("hardware", {}),
    }


@router.get("/system/hardware")
async def hardware_status():
    """Live hardware detection — uses cached camera probe; Android is re-listed."""
    from ..main import app_state
    from ..automation.camera import cached_camera_index
    from ..automation.android import list_devices, get_device_info, _adb_available

    camera_index = cached_camera_index()
    camera_status = {
        "mode": "real" if camera_index is not None else "demo",
        "status": "READY" if camera_index is not None else "DEMO",
        "device": f"Camera {camera_index}" if camera_index is not None else "Demo Camera",
        "info": {"index": camera_index, "device": f"Camera {camera_index}"} if camera_index is not None else None,
    }

    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        browser_available = True
    except Exception:
        browser_available = False
    desktop_status = {
        "mode": "real" if browser_available else "demo",
        "status": "READY" if browser_available else "UNAVAILABLE",
        "browser": "Chromium" if browser_available else "N/A",
    }

    adb_found = _adb_available()
    devices = list_devices(use_cache=True) if adb_found else []
    device_info = get_device_info(devices[0]) if devices else None
    mobile_status = {
        "mode": "real" if devices else "simulator",
        "status": "READY" if devices else "SIMULATOR",
        "adb_available": adb_found,
        "devices": devices,
        "connection": "ADB" if devices else "N/A",
        "device_info": device_info,
    }

    bus = app_state.get("bus")
    mqtt_connected = bus.is_connected() if bus is not None else False
    mqtt_mode = bus.connection_mode() if bus is not None else "unknown"
    mqtt_status = {
        "mode": mqtt_mode,
        "status": "READY" if mqtt_connected else "OFFLINE",
        "type": mqtt_mode,
    }

    master = app_state.get("master_agent")
    master_status = {"status": getattr(master, "status", None) or ("READY" if mqtt_connected else "OFFLINE")}
    if master is not None and getattr(master, "status", None) == "READY" and not mqtt_connected:
        master_status = {"status": "CONNECTING"}

    snapshot = {
        "camera": camera_status,
        "desktop": desktop_status,
        "mobile": mobile_status,
        "mqtt": mqtt_status,
        "master": master_status,
    }
    app_state["hardware"] = snapshot
    app_state["mqtt_connected"] = mqtt_connected
    app_state["mqtt_mode"] = mqtt_mode
    return snapshot


@router.get("/logs")
async def logs(limit: int = 100):
    from ..database import SessionLocal
    from ..models.event import EventLog
    db = SessionLocal()
    try:
        rows = db.query(EventLog).order_by(EventLog.id.desc()).limit(limit).all()
        return [
            {"id": r.id, "task_id": r.task_id, "agent": r.agent, "level": r.level,
             "event_type": r.event_type, "message": r.message,
             "timestamp": r.timestamp.isoformat() + "Z"}
            for r in reversed(rows)
        ]
    finally:
        db.close()


@router.get("/screenshots/{filename}")
async def get_screenshot(filename: str):
    """Serve captured screenshot/document images safely from backend/screenshots."""
    if not filename or Path(filename).name != filename or ".." in filename:
        raise HTTPException(400, "invalid screenshot filename")
    root = _SCREENSHOT_DIR.resolve()
    target = (root / filename).resolve()
    if target.parent != root or not target.is_file():
        raise HTTPException(404, "screenshot not found")
    return FileResponse(str(target))
