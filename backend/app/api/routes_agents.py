"""Agent registry and device connection endpoints."""
from fastapi import APIRouter, HTTPException
from ..services import agent_service
from ..automation.android import list_devices, get_device_info, _adb_available
from ..automation.camera import cached_camera_index

router = APIRouter()


def _enrich_agent(a: dict) -> dict:
    """Enrich an agent record with live device mode and info."""
    if a["type"] == "camera":
        idx = cached_camera_index()
        a["device_mode"] = "real" if idx is not None else "demo"
        a["device_info"] = {"device": f"Camera {idx}"} if idx is not None else {"device": "Demo Camera"}
    elif a["type"] == "laptop":
        try:
            from playwright.sync_api import sync_playwright  # noqa: F401
            a["device_mode"] = "real"
            a["device_info"] = {"browser": "Chromium"}
        except Exception:
            a["device_mode"] = "demo"
            a["device_info"] = {"browser": "Unavailable"}
    elif a["type"] == "mobile":
        devices = list_devices(use_cache=True)
        a["device_mode"] = "real" if devices else "simulator"
        a["device_info"] = get_device_info(devices[0]) if devices else {"device": "Mobile Simulator"}
    return a


@router.get("/agents")
async def get_agents():
    agents = agent_service.list_agents()
    return [_enrich_agent(a) for a in agents]


@router.get("/agents/{agent_id}")
async def get_agent(agent_id: str):
    agent = agent_service.get_agent(agent_id)
    if not agent:
        raise HTTPException(404, "agent not found")
    return _enrich_agent(agent)


@router.get("/mobile/devices")
async def mobile_devices():
    devices = list_devices(use_cache=True)
    device_info = [get_device_info(d) for d in devices]
    return {
        "devices": devices,
        "device_info": device_info,
        "mode": "real" if devices else "simulated",
        "adb_available": _adb_available(),
    }


@router.post("/mobile/connect")
async def mobile_connect():
    devices = list_devices()
    return {
        "connected": bool(devices),
        "devices": devices,
        "mode": "real" if devices else "simulated",
        "adb_available": _adb_available(),
    }


@router.get("/laptop/status")
async def laptop_status():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        return {"playwright_installed": True, "mode": "real", "browser": "Chromium"}
    except Exception:
        return {"playwright_installed": False, "mode": "demo"}


@router.get("/camera/status")
async def camera_status():
    idx = cached_camera_index()
    if idx is not None:
        return {"mode": "real", "camera_index": idx, "info": {"index": idx, "device": f"Camera {idx}"}}
    return {"mode": "demo", "camera_index": None}
