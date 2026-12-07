"""Run the Camera Agent as its own process, connected only via MQTT.
Demonstrates that agents are independently deployable (e.g. on a Raspberry
Pi with a real webcam) rather than only runnable in-process with the API.

Usage (from backend/ so the `app` package resolves):
    cd backend && python ../agents/camera/run_standalone.py
"""
import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))

from app.communication.mqtt_client import MQTTBus
from app.agents.camera_agent import CameraAgent


async def main():
    bus = MQTTBus(client_id="camera-standalone")
    await bus.connect()
    agent = CameraAgent(bus, agent_id="camera-01")
    await agent.start()
    print("Camera agent running standalone. Ctrl+C to stop.")
    try:
        await asyncio.Event().wait()
    finally:
        await agent.stop()
        await bus.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
