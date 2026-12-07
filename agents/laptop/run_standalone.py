"""Run the Laptop Agent as its own process, connected only via MQTT."""
import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))

from app.communication.mqtt_client import MQTTBus
from app.agents.laptop_agent import LaptopAgent


async def main():
    bus = MQTTBus(client_id="laptop-standalone")
    await bus.connect()
    agent = LaptopAgent(bus, agent_id="laptop-01")
    await agent.start()
    print("Laptop agent running standalone. Ctrl+C to stop.")
    try:
        await asyncio.Event().wait()
    finally:
        await agent.stop()
        await bus.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
