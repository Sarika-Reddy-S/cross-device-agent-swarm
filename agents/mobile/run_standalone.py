"""Run the Mobile Agent as its own process, connected only via MQTT.
Run this on a machine with `adb` and a USB-connected Android phone to get
REAL_MODE mobile automation instead of the simulator."""
import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))

from app.communication.mqtt_client import MQTTBus
from app.agents.mobile_agent import MobileAgent


async def main():
    bus = MQTTBus(client_id="mobile-standalone")
    await bus.connect()
    agent = MobileAgent(bus, agent_id="mobile-01")
    await agent.start()
    print("Mobile agent running standalone. Ctrl+C to stop.")
    try:
        await asyncio.Event().wait()
    finally:
        await agent.stop()
        await bus.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
