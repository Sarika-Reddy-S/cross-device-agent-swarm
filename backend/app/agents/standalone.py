"""Shared configuration, validation, and lifecycle helper for standalone worker agents."""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
import logging
import os
from typing import Type

from ..communication.mqtt_client import MQTTBus
from ..config import VALID_IDENTIFIER_RE, settings
from .base_agent import BaseAgent

logger = logging.getLogger("agent.standalone")


@dataclass(frozen=True)
class WorkerConfig:
    """Resolved, validated runtime identity and MQTT settings for a standalone worker."""

    agent_type: str
    agent_id: str
    mqtt_client_id: str
    mqtt_host: str
    mqtt_port: int
    mqtt_strict: bool


def validate_identifier(value: str, *, field_name: str) -> str:
    """Validate an agent_id or mqtt_client_id so it is safe and non-empty."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty")
    if not VALID_IDENTIFIER_RE.match(cleaned):
        raise ValueError(
            f"{field_name} must match {VALID_IDENTIFIER_RE.pattern}, got {value!r}"
        )
    return cleaned


def _parse_bool(raw: str | bool, *, field_name: str) -> bool:
    if isinstance(raw, bool):
        return raw
    norm = raw.strip().lower()
    if norm in ("true", "1", "t", "yes", "y", "on"):
        return True
    if norm in ("false", "0", "f", "no", "n", "off"):
        return False
    raise ValueError(f"{field_name} must be a boolean value, got {raw!r}")


def resolve_worker_config(
    agent_type: str,
    *,
    agent_id: str | None = None,
    mqtt_client_id: str | None = None,
    mqtt_host: str | None = None,
    mqtt_port: int | None = None,
    mqtt_strict: bool | None = None,
) -> WorkerConfig:
    """Resolve and validate standalone worker identity and broker connection settings.

    Precedence: explicit argument > environment variable > Settings (.env) > stable default.
    """
    raw_agent_id = agent_id
    if raw_agent_id is None:
        env_agent = os.environ.get("AGENT_ID")
        raw_agent_id = env_agent if env_agent is not None else (settings.agent_id or f"{agent_type}-01")
    resolved_agent_id = validate_identifier(raw_agent_id, field_name="AGENT_ID")

    raw_client_id = mqtt_client_id
    if raw_client_id is None:
        env_client = os.environ.get("MQTT_CLIENT_ID")
        if env_client is not None:
            raw_client_id = env_client
        elif settings.mqtt_client_id:
            raw_client_id = settings.mqtt_client_id
        else:
            raw_client_id = f"swarm-{resolved_agent_id}"
    resolved_client_id = validate_identifier(raw_client_id, field_name="MQTT_CLIENT_ID")

    raw_host = mqtt_host
    if raw_host is None:
        env_host = os.environ.get("MQTT_HOST")
        raw_host = env_host if env_host is not None else settings.mqtt_host
    resolved_host = raw_host.strip()
    if not resolved_host:
        raise ValueError("MQTT_HOST must not be empty")

    if mqtt_port is not None:
        resolved_port = int(mqtt_port)
    elif os.environ.get("MQTT_PORT") is not None:
        try:
            resolved_port = int(os.environ["MQTT_PORT"].strip())
        except ValueError as exc:
            raise ValueError(f"MQTT_PORT must be an integer, got {os.environ['MQTT_PORT']!r}") from exc
    else:
        resolved_port = int(settings.mqtt_port)
    if not (1 <= resolved_port <= 65535):
        raise ValueError(f"MQTT_PORT must be between 1 and 65535, got {resolved_port}")

    if mqtt_strict is not None:
        resolved_strict = bool(mqtt_strict)
    elif os.environ.get("MQTT_STRICT") is not None:
        resolved_strict = _parse_bool(os.environ["MQTT_STRICT"], field_name="MQTT_STRICT")
    else:
        resolved_strict = bool(settings.mqtt_strict)

    return WorkerConfig(
        agent_type=agent_type,
        agent_id=resolved_agent_id,
        mqtt_client_id=resolved_client_id,
        mqtt_host=resolved_host,
        mqtt_port=resolved_port,
        mqtt_strict=resolved_strict,
    )


def parse_standalone_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse optional CLI overrides for standalone worker entrypoints."""
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--agent-id", default=None, help="Unique agent ID (overrides AGENT_ID)")
    parser.add_argument("--client-id", default=None, help="Unique MQTT client ID (overrides MQTT_CLIENT_ID)")
    parser.add_argument("--mqtt-host", default=None, help="Central MQTT broker host/IP (overrides MQTT_HOST)")
    parser.add_argument("--mqtt-port", type=int, default=None, help="Central MQTT broker port (overrides MQTT_PORT)")
    parser.add_argument(
        "--strict",
        action="store_true",
        default=None,
        help="Require real MQTT broker connection without in-process fallback (overrides MQTT_STRICT)",
    )
    return parser.parse_args(argv)


async def run_standalone_worker(
    agent_cls: Type[BaseAgent],
    *,
    agent_id: str | None = None,
    mqtt_client_id: str | None = None,
    mqtt_host: str | None = None,
    mqtt_port: int | None = None,
    mqtt_strict: bool | None = None,
):
    """Boot a standalone worker process, connect to MQTT, and serve until interrupted."""
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )

    cfg = resolve_worker_config(
        agent_cls.agent_type,
        agent_id=agent_id,
        mqtt_client_id=mqtt_client_id,
        mqtt_host=mqtt_host,
        mqtt_port=mqtt_port,
        mqtt_strict=mqtt_strict,
    )
    logger.info(
        "Starting standalone %s worker: agent_id=%s mqtt_client_id=%s broker=%s:%s strict=%s",
        cfg.agent_type, cfg.agent_id, cfg.mqtt_client_id, cfg.mqtt_host, cfg.mqtt_port, cfg.mqtt_strict,
    )

    bus = MQTTBus(
        client_id=cfg.mqtt_client_id,
        host=cfg.mqtt_host,
        port=cfg.mqtt_port,
        strict=cfg.mqtt_strict,
    )
    await bus.connect()
    if bus.connection_mode() != "mosquitto":
        logger.warning(
            "Worker %s connected in %s mode (not connected to a central MQTT broker; "
            "set MQTT_STRICT=true to fail instead of falling back).",
            cfg.agent_id,
            bus.connection_mode(),
        )

    agent = agent_cls(bus, agent_id=cfg.agent_id)
    await agent.start()
    print(
        f"{cfg.agent_type.capitalize()} agent running standalone "
        f"(agent_id={cfg.agent_id}, client_id={cfg.mqtt_client_id}, "
        f"broker={cfg.mqtt_host}:{cfg.mqtt_port}, mode={bus.connection_mode()}). Ctrl+C to stop."
    )
    try:
        await asyncio.Event().wait()
    finally:
        await agent.stop()
        await bus.disconnect()
