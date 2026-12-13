"""FastAPI entrypoint. Boots the DB, MQTT bus, and all four agents
in-process (each agent is independent and communicates only via MQTT
messages, so any of them could equally be run as a separate process/host —
see agents/camera, agents/laptop, agents/mobile standalone runners)."""
from __future__ import annotations

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .database import init_db
from .communication.mqtt_client import MQTTBus
from .agents.master_agent import MasterAgent
from .agents.camera_agent import CameraAgent
from .agents.laptop_agent import LaptopAgent
from .agents.mobile_agent import MobileAgent
from .llm.llm_provider import get_llm_provider
from .vision.vision_provider import get_vision_provider
from .services import task_service
from .api import routes_tasks, routes_agents, routes_system, routes_demo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app_state: dict = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    orphans = task_service.fail_orphaned_tasks("interrupted by server restart")
    if orphans:
        logging.getLogger("main").warning("Marked %d orphaned task(s) from prior run as FAILED", orphans)

    bus: MQTTBus | None = None
    master: MasterAgent | None = None
    agents: list = []

    try:
        mode = settings.deployment_mode
        if mode not in ("combined", "master_only"):
            raise ValueError(
                f"Backend server requires deployment_mode='combined' or 'master_only', got {mode!r}. "
                "Use agents/<type>/run_standalone.py for standalone worker processes."
            )

        client_id = settings.mqtt_client_id or "backend"
        bus = MQTTBus(client_id=client_id)
        await bus.connect()
        app_state["mqtt_connected"] = bus.is_connected()
        app_state["mqtt_mode"] = bus.connection_mode()
        app_state["deployment_mode"] = mode

        llm = await get_llm_provider()
        vision = await get_vision_provider()
        app_state["ai_provider"] = llm.name
        app_state["ai_model"] = getattr(llm, "model", None) or settings.ollama_model
        app_state["ai_provider_reason"] = getattr(llm, "reason", None)
        app_state["vision_provider"] = vision.name
        app_state["vision_model"] = getattr(vision, "model", None) or settings.ollama_vision_model
        app_state["vision_provider_reason"] = getattr(vision, "reason", None)

        master = MasterAgent(bus)
        if mode == "combined":
            camera = CameraAgent(bus, agent_id="camera-01")
            laptop = LaptopAgent(bus, agent_id="laptop-01")
            mobile = MobileAgent(bus, agent_id="mobile-01")
            agents = [camera, laptop, mobile]
        else:
            agents = []

        await master.start()
        for agent in agents:
            await agent.start()

        app_state["bus"] = bus
        app_state["master_agent"] = master
        app_state["agents"] = agents
        logging.getLogger("main").info(
            "startup complete: deployment_mode=%s local_workers=%d mqtt_mode=%s mqtt=%s:%s "
            "ai_provider=%s vision_provider=%s demo_mode=%s",
            mode, len(agents), app_state["mqtt_mode"], settings.mqtt_host, settings.mqtt_port,
            llm.name, vision.name, settings.demo_mode,
        )
        yield
    finally:
        if master is not None:
            try:
                await master.stop()
            except Exception:  # noqa: BLE001
                logging.getLogger("main").exception("Error stopping master agent")
        for agent in reversed(agents):
            try:
                await agent.stop()
            except Exception:  # noqa: BLE001
                logging.getLogger("main").exception("Error stopping agent %s", getattr(agent, "agent_id", agent))
        if bus is not None:
            try:
                await bus.disconnect()
            except Exception:  # noqa: BLE001
                logging.getLogger("main").exception("Error disconnecting MQTT bus")
        app_state.clear()


app = FastAPI(title="Cross-Device Autonomous Agent Swarm", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

app.include_router(routes_system.router)
app.include_router(routes_agents.router)
app.include_router(routes_tasks.router)
app.include_router(routes_demo.router)


@app.get("/")
async def root():
    return {
        "name": "Cross-Device Autonomous Agent Swarm",
        "demo_mode": settings.demo_mode,
        "docs": "/docs",
    }
