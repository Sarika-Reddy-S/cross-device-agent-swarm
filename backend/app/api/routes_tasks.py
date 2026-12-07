import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..services import task_service
from ..services.event_bus import event_bus

router = APIRouter()


class CreateTaskRequest(BaseModel):
    request: str


def _task_events(task_id: str) -> list[dict]:
    from ..database import SessionLocal
    from ..models.event import EventLog
    db = SessionLocal()
    try:
        rows = db.query(EventLog).filter(EventLog.task_id == task_id).order_by(EventLog.id.asc()).all()
        return [
            {"id": r.id, "agent": r.agent, "level": r.level, "event_type": r.event_type,
             "message": r.message, "timestamp": r.timestamp.isoformat() + "Z"}
            for r in rows
        ]
    finally:
        db.close()


def _task_snapshot(task_id: str) -> dict:
    return {
        "type": "snapshot",
        "task": task_service.get_task(task_id),
        "events": _task_events(task_id),
    }


@router.post("/tasks")
async def create_task(body: CreateTaskRequest):
    from ..main import app_state
    master = app_state.get("master_agent")
    if master is None:
        raise HTTPException(503, "master agent not started")
    if not body.request.strip():
        raise HTTPException(422, "request must not be empty")
    return master.begin_task(body.request)


@router.get("/tasks")
async def get_tasks():
    return task_service.list_tasks()


@router.get("/tasks/{task_id}")
async def get_task(task_id: str):
    t = task_service.get_task(task_id)
    if not t:
        raise HTTPException(404, "task not found")
    return t


@router.get("/tasks/{task_id}/subtasks")
async def get_subtasks(task_id: str):
    t = task_service.get_task(task_id)
    if not t:
        raise HTTPException(404, "task not found")
    return t["subtasks"]


@router.get("/tasks/{task_id}/events")
async def get_task_events(task_id: str):
    t = task_service.get_task(task_id)
    if not t:
        raise HTTPException(404, "task not found")
    return _task_events(task_id)


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str):
    from ..main import app_state
    master = app_state.get("master_agent")
    if master is not None:
        cancelled = await master.cancel_task(task_id)
        if not cancelled:
            raise HTTPException(404, "task not found")
        return cancelled
    t = task_service.get_task(task_id)
    if not t:
        raise HTTPException(404, "task not found")
    task_service.update_task_status(task_id, "CANCELLED", error="cancelled by user")
    task_service.cancel_pending_subtasks(task_id, error="cancelled by user")
    return task_service.get_task(task_id)


@router.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str):
    from ..main import app_state
    t = task_service.get_task(task_id)
    if not t:
        raise HTTPException(404, "task not found")
    master = app_state.get("master_agent")
    if master is None:
        raise HTTPException(503, "master agent not started")
    return master.begin_task(t["user_request"])


@router.websocket("/ws/tasks/{task_id}")
async def ws_task(websocket: WebSocket, task_id: str):
    await websocket.accept()
    # Subscribe BEFORE the snapshot so events cannot slip between the two.
    q = event_bus.subscribe(task_id)
    try:
        await websocket.send_text(json.dumps(_task_snapshot(task_id)))
        while True:
            try:
                payload = await asyncio.wait_for(q.get(), timeout=10)
                await websocket.send_text(json.dumps({"type": "event", **payload}))
            except asyncio.TimeoutError:
                await websocket.send_text(json.dumps({
                    "type": "resync",
                    **_task_snapshot(task_id),
                }))
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        pass
    finally:
        event_bus.unsubscribe(task_id, q)
