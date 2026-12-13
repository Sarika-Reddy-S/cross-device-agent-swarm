"""Run the Laptop Agent as its own process, connected only via MQTT."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))

from app.agents.laptop_agent import LaptopAgent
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
        LaptopAgent,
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
