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
    return master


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
async def test_document_to_website_workflow(swarm):
    result = await master_run(swarm, "Read the student document and search the website for the college.")
    assert result["status"] == "COMPLETED"
    agents = [s["agent"] for s in result["subtasks"]]
    assert agents == ["camera", "laptop"]


async def master_run(master, text):
    return await master.run_task(text)
