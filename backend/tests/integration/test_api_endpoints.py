"""API endpoint integration tests using FastAPI TestClient (no live server required)."""
import time
import pytest
from fastapi.testclient import TestClient

from app.communication.mqtt_client import InProcessBus


@pytest.fixture(scope="module")
def client():
    InProcessBus._instance = None
    from app.main import app

    with TestClient(app, raise_server_exceptions=True) as c:
        yield c
    InProcessBus._instance = None


def _wait_for_terminal(client: TestClient, task_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"/tasks/{task_id}")
        assert r.status_code == 200
        body = r.json()
        if body["status"] in ("COMPLETED", "FAILED", "CANCELLED"):
            return body
        time.sleep(0.05)
    raise AssertionError(f"Task {task_id} did not finish within {timeout}s")


# ── GET /health ──────────────────────────────────────────────────────────────

def test_health_returns_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


# ── GET /system/status ───────────────────────────────────────────────────────

def test_system_status_shape(client):
    r = client.get("/system/status")
    assert r.status_code == 200
    body = r.json()
    assert "mqtt" in body
    assert "demo_mode" in body
    assert "ai_provider" in body
    assert "last_ocr" in body["metrics"]


# ── GET /agents ──────────────────────────────────────────────────────────────

def test_agents_returns_list(client):
    r = client.get("/agents")
    assert r.status_code == 200
    agents = r.json()
    assert isinstance(agents, list)
    types = {a["type"] for a in agents}
    assert {"camera", "laptop", "mobile"}.issubset(types)


# ── GET /tasks (empty) ───────────────────────────────────────────────────────

def test_get_tasks_returns_list(client):
    r = client.get("/tasks")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


# ── POST /tasks ──────────────────────────────────────────────────────────────

def test_create_task_returns_id_immediately_and_completes(client):
    r = client.post("/tasks", json={"request": "Capture the student document."})
    assert r.status_code == 200
    created = r.json()
    assert created["id"]
    assert created["status"] in ("CREATED", "PLANNING", "RUNNING", "VERIFYING", "COMPLETED")

    final = _wait_for_terminal(client, created["id"])
    assert final["status"] == "COMPLETED"
    assert final["subtasks"][0]["agent"] == "camera"


def test_create_task_missing_field(client):
    r = client.post("/tasks", json={})
    assert r.status_code == 422  # pydantic validation error


def test_create_task_empty_request(client):
    r = client.post("/tasks", json={"request": "   "})
    assert r.status_code == 422


def test_create_task_malformed_json(client):
    r = client.post("/tasks", content="not-json", headers={"Content-Type": "application/json"})
    assert r.status_code == 422


# ── GET /tasks/{id} ──────────────────────────────────────────────────────────

def test_get_task_by_id(client):
    create = client.post("/tasks", json={"request": "Capture the document."})
    task_id = create.json()["id"]
    final = _wait_for_terminal(client, task_id)
    assert final["id"] == task_id
    assert final["status"] == "COMPLETED"


def test_get_task_not_found(client):
    r = client.get("/tasks/does-not-exist-12345")
    assert r.status_code == 404


# ── GET /tasks/{id}/events ───────────────────────────────────────────────────

def test_get_task_events(client):
    create = client.post("/tasks", json={"request": "Capture the document."})
    task_id = create.json()["id"]
    _wait_for_terminal(client, task_id)
    r = client.get(f"/tasks/{task_id}/events")
    assert r.status_code == 200
    events = r.json()
    assert isinstance(events, list)
    assert len(events) > 0
    assert "event_type" in events[0]


# ── WS /ws/tasks/{id} ────────────────────────────────────────────────────────

def test_ws_task_snapshot(client):
    create = client.post("/tasks", json={"request": "Capture the document."})
    task_id = create.json()["id"]
    with client.websocket_connect(f"/ws/tasks/{task_id}") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "snapshot"
        assert msg["task"]["id"] == task_id


# ── GET /logs ────────────────────────────────────────────────────────────────

def test_get_logs(client):
    r = client.get("/logs")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_get_logs_limit(client):
    r = client.get("/logs?limit=5")
    assert r.status_code == 200
    assert len(r.json()) <= 5


# ── GET / (root) ─────────────────────────────────────────────────────────────

def test_root_endpoint(client):
    r = client.get("/")
    assert r.status_code == 200
    body = r.json()
    assert "name" in body
    assert "demo_mode" in body


# ── POST /tasks/{id}/cancel & /retry ─────────────────────────────────────────

def test_cancel_task_stops_execution(client):
    from unittest.mock import patch
    from app.main import app_state

    camera = next(a for a in app_state["agents"] if a.agent_type == "camera")

    async def slow_camera(_action, _payload):
        import asyncio
        await asyncio.sleep(5.0)
        return {"fields": {"name": "X", "roll_number": "1", "college": "Y", "branch": "Z"}, "confidence": 0.9}

    with patch.object(camera, "execute_action", side_effect=slow_camera):
        create = client.post("/tasks", json={"request": "Capture the document."})
        task_id = create.json()["id"]
        time.sleep(0.1)
        r = client.post(f"/tasks/{task_id}/cancel")
        assert r.status_code == 200
        assert r.json()["status"] == "CANCELLED"
        # Ensure it stays CANCELLED and does not later transition to COMPLETED
        time.sleep(0.2)
        check = client.get(f"/tasks/{task_id}").json()
        assert check["status"] == "CANCELLED"


def test_retry_task(client):
    create = client.post("/tasks", json={"request": "Capture the document."})
    first_id = create.json()["id"]
    _wait_for_terminal(client, first_id)
    r = client.post(f"/tasks/{first_id}/retry")
    assert r.status_code == 200
    retried = r.json()
    assert retried["id"] != first_id
    final = _wait_for_terminal(client, retried["id"])
    assert final["status"] == "COMPLETED"


def test_cancel_nonexistent_task(client):
    r = client.post("/tasks/no-such-task/cancel")
    assert r.status_code == 404
