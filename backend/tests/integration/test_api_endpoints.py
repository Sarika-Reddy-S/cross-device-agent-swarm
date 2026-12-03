"""API endpoint integration tests using FastAPI TestClient (no live server required)."""
import pytest
from fastapi.testclient import TestClient

from app.database import init_db
from app.communication.mqtt_client import InProcessBus


@pytest.fixture(autouse=True)
def _reset_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


@pytest.fixture
def client():
    init_db()
    from app.main import app, app_state
    from app.communication.mqtt_client import MQTTBus
    from app.agents.master_agent import MasterAgent
    from app.agents.camera_agent import CameraAgent
    from app.agents.laptop_agent import LaptopAgent
    from app.agents.mobile_agent import MobileAgent

    import asyncio

    async def _boot():
        bus = MQTTBus(client_id="test-api")
        await bus.connect()
        master = MasterAgent(bus)
        camera = CameraAgent(bus, agent_id="camera-api")
        laptop = LaptopAgent(bus, agent_id="laptop-api")
        mobile = MobileAgent(bus, agent_id="mobile-api")
        await master.start()
        await camera.start()
        await laptop.start()
        await mobile.start()
        app_state["bus"] = bus
        app_state["master_agent"] = master
        app_state["mqtt_connected"] = bus.is_connected()
        app_state["mqtt_mode"] = "fallback-inprocess"
        app_state["ai_provider"] = "mock"
        app_state["vision_provider"] = "mock"

    asyncio.get_event_loop().run_until_complete(_boot())
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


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


# ── GET /agents ──────────────────────────────────────────────────────────────

def test_agents_returns_list(client):
    r = client.get("/agents")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


# ── GET /tasks (empty) ───────────────────────────────────────────────────────

def test_get_tasks_returns_list(client):
    r = client.get("/tasks")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


# ── POST /tasks ──────────────────────────────────────────────────────────────

def test_create_task_document_only(client):
    r = client.post("/tasks", json={"request": "Capture the student document."})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "COMPLETED"
    assert body["subtasks"][0]["agent"] == "camera"


def test_create_task_missing_field(client):
    r = client.post("/tasks", json={})
    assert r.status_code == 422  # pydantic validation error


def test_create_task_malformed_json(client):
    r = client.post("/tasks", content="not-json", headers={"Content-Type": "application/json"})
    assert r.status_code == 422


# ── GET /tasks/{id} ──────────────────────────────────────────────────────────

def test_get_task_by_id(client):
    create = client.post("/tasks", json={"request": "Capture the document."})
    task_id = create.json()["id"]
    r = client.get(f"/tasks/{task_id}")
    assert r.status_code == 200
    assert r.json()["id"] == task_id


def test_get_task_not_found(client):
    r = client.get("/tasks/does-not-exist-12345")
    assert r.status_code == 404


# ── GET /tasks/{id}/events ───────────────────────────────────────────────────

def test_get_task_events(client):
    create = client.post("/tasks", json={"request": "Capture the document."})
    task_id = create.json()["id"]
    r = client.get(f"/tasks/{task_id}/events")
    assert r.status_code == 200
    events = r.json()
    assert isinstance(events, list)
    assert len(events) > 0
    assert "event_type" in events[0]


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


# ── POST /tasks/{id}/cancel ───────────────────────────────────────────────────

def test_cancel_task(client):
    create = client.post("/tasks", json={"request": "Capture the document."})
    task_id = create.json()["id"]
    # cancel (even if already completed — should still work)
    r = client.post(f"/tasks/{task_id}/cancel")
    assert r.status_code == 200


def test_cancel_nonexistent_task(client):
    r = client.post("/tasks/no-such-task/cancel")
    assert r.status_code == 404
