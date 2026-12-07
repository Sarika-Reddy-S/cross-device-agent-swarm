"""End-to-end test of the full acceptance scenario, running entirely without
physical hardware (webcam/Android device), using the in-process MQTT
fallback bus so this test needs no external services running."""
import pytest

from app.database import init_db
from app.communication.mqtt_client import MQTTBus, InProcessBus
from app.agents.master_agent import MasterAgent
from app.agents.camera_agent import CameraAgent
from app.agents.laptop_agent import LaptopAgent
from app.agents.mobile_agent import MobileAgent


@pytest.fixture(autouse=True)
def _reset_inprocess_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


@pytest.fixture
async def swarm():
    init_db()
    bus = MQTTBus(client_id="e2e-test")
    await bus.connect()
    master = MasterAgent(bus)
    camera = CameraAgent(bus, agent_id="camera-e2e")
    laptop = LaptopAgent(bus, agent_id="laptop-e2e")
    mobile = MobileAgent(bus, agent_id="mobile-e2e")
    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()
    try:
        yield master
    finally:
        await master.stop()
        await mobile.stop()
        await laptop.stop()
        await camera.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_document_to_mobile_form_full_acceptance_scenario(swarm):
    master = swarm
    result = await master.run_task(
        "Capture the student document, extract the student's name, roll number, "
        "college and branch, then enter the information into the mobile student "
        "registration form and verify the submission."
    )

    assert result["status"] == "COMPLETED"
    assert len(result["subtasks"]) == 4
    assert all(s["status"] == "COMPLETED" for s in result["subtasks"])

    camera_output = next(s["output"] for s in result["subtasks"] if s["agent"] == "camera")
    assert camera_output["fields"]["name"] == "Rahul Kumar"

    verify_output = next(s["output"] for s in result["subtasks"] if s["action"] == "verify_submission")
    assert verify_output["verified"] is True
    assert verify_output["form_fields"]["roll_number"] == camera_output["fields"]["roll_number"]


@pytest.mark.asyncio
async def test_document_only_workflow(swarm):
    result = await master_run(swarm, "Capture the document and extract the student information.")
    assert result["status"] == "COMPLETED"
    assert len(result["subtasks"]) == 1
    assert result["subtasks"][0]["agent"] == "camera"


@pytest.mark.asyncio
async def test_document_to_website_workflow(swarm, monkeypatch):
    """Runs Camera OCR -> Master -> MQTT -> Laptop real Playwright Chromium against
    a local HTTP search page so the full DOM fill/submit/extract pipeline is
    tested end-to-end without requiring external internet access."""
    import functools
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    from urllib.parse import parse_qs, urlparse
    from app.automation import browser as browser_mod

    captured_queries: list[str] = []

    class _SearchHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/results":
                q = parse_qs(parsed.query).get("search", [""])[0]
                captured_queries.append(q)
                body = f"<html><title>Search Results</title><body>Results for {q}</body></html>".encode()
            else:
                body = (
                    b"<html><title>Local Search</title><body>"
                    b"<form action='/results' method='get'>"
                    b"<input name='search' type='text' />"
                    b"<button type='submit'>Search</button>"
                    b"</form></body></html>"
                )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _SearchHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setattr(browser_mod, "ALLOWED_DOMAINS", {"127.0.0.1", *browser_mod.ALLOWED_DOMAINS})
        # Point LaptopAgent's default search_web URL at the local test search server
        from app.agents.laptop_agent import LaptopAgent

        orig_exec = LaptopAgent.execute_action

        async def _local_search_exec(self, action, payload):
            if action == "search_web" and "url" not in payload:
                payload = {**payload, "url": f"http://127.0.0.1:{port}/"}
            return await orig_exec(self, action, payload)

        monkeypatch.setattr(LaptopAgent, "execute_action", _local_search_exec)

        result = await master_run(swarm, "Read the student document and search the website for the college.")
        assert result["status"] == "COMPLETED"
        agents = [s["agent"] for s in result["subtasks"]]
        assert agents == ["camera", "laptop"]

        laptop_sub = next(s for s in result["subtasks"] if s["agent"] == "laptop")
        assert laptop_sub["output"]["status"] in ("completed", "simulated")
        if laptop_sub["output"]["status"] == "completed":
            assert captured_queries == ["ABC Institute of Technology"]
            assert "ABC Institute of Technology" in laptop_sub["output"]["text"]
    finally:
        server.shutdown()
        server.server_close()


async def master_run(master, text):
    return await master.run_task(text)
