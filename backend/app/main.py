"""FastAPI entrypoint. Boots the DB, MQTT bus, and all four agents
in-process (each agent is independent and communicates only via MQTT
messages, so any of them could equally be run as a separate process/host —
see agents/camera, agents/laptop, agents/mobile standalone runners)."""
from __future__ import annotations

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
from .api import routes_tasks, routes_agents, routes_system, routes_demo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Cross-Device Autonomous Agent Swarm", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

app_state: dict = {}

app.include_router(routes_system.router)
app.include_router(routes_agents.router)
app.include_router(routes_tasks.router)
app.include_router(routes_demo.router)


@app.on_event("startup")
async def startup():
    init_db()

    bus = MQTTBus(client_id="backend")
    await bus.connect()
    app_state["mqtt_connected"] = bus.is_connected()
    app_state["mqtt_mode"] = "fallback-inprocess" if bus._fallback else "mosquitto"

    llm = await get_llm_provider()
    vision = await get_vision_provider()
    app_state["ai_provider"] = llm.name
    app_state["vision_provider"] = vision.name

    master = MasterAgent(bus)
    camera = CameraAgent(bus, agent_id="camera-01")
    laptop = LaptopAgent(bus, agent_id="laptop-01")
    mobile = MobileAgent(bus, agent_id="mobile-01")

    await master.start()
    await camera.start()
    await laptop.start()
    await mobile.start()

    app_state["bus"] = bus
    app_state["master_agent"] = master
    logging.getLogger("main").info(
        "startup complete: mqtt_mode=%s ai_provider=%s vision_provider=%s demo_mode=%s",
        app_state["mqtt_mode"], llm.name, vision.name, settings.demo_mode,
    )


@app.get("/")
async def root():
    return {
        "name": "Cross-Device Autonomous Agent Swarm",
        "demo_mode": settings.demo_mode,
        "docs": "/docs",
    }
