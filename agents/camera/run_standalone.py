"""Run the Camera Agent as its own process, connected only via MQTT.
Demonstrates that agents are independently deployable (e.g. on a Raspberry
Pi with a real webcam) rather than only runnable in-process with the API.

Usage (from backend/ so the `app` package resolves):
    cd backend && python ../agents/camera/run_standalone.py
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))

from app.agents.camera_agent import CameraAgent
from app.agents.standalone import parse_standalone_args, run_standalone_worker


async def main(
    *,
    agent_id: str | None = None,
    mqtt_client_id: str | None = None,
    mqtt_host: str | None = None,
    mqtt_port: int | None = None,
    mqtt_strict: bool | None = None,
):
    await run_standalone_worker(
        CameraAgent,
        agent_id=agent_id,
        mqtt_client_id=mqtt_client_id,
        mqtt_host=mqtt_host,
        mqtt_port=mqtt_port,
        mqtt_strict=mqtt_strict,
    )


if __name__ == "__main__":
    args = parse_standalone_args()
    asyncio.run(
        main(
            agent_id=args.agent_id,
            mqtt_client_id=args.client_id,
            mqtt_host=args.mqtt_host,
            mqtt_port=args.mqtt_port,
            mqtt_strict=args.strict,
        )
    )
