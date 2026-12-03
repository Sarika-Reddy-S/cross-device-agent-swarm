from app.database import init_db
from app.services import agent_service


def test_upsert_and_list_agents(tmp_path, monkeypatch):
    init_db()
    agent_service.upsert_status({
        "agent_id": "camera-test", "agent_type": "camera", "status": "online",
        "capabilities": ["capture", "ocr"], "current_task": None,
    })
    agents = agent_service.list_agents()
    ids = [a["id"] for a in agents]
    assert "camera-test" in ids
    found = next(a for a in agents if a["id"] == "camera-test")
    assert found["capabilities"] == ["capture", "ocr"]
    assert found["status"] == "online"
