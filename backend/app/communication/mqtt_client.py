"""Thin asyncio-friendly wrapper around paho-mqtt.

paho's network loop runs in its own thread; incoming messages are handed off
to asyncio callbacks via loop.call_soon_threadsafe so agent handlers can stay
`async def` without blocking the MQTT thread.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Awaitable, Callable

import paho.mqtt.client as mqtt

from ..config import settings

logger = logging.getLogger("mqtt")

Handler = Callable[[str, dict], Awaitable[None]]

try:
    from paho.mqtt.enums import CallbackAPIVersion
    _CALLBACK_API = CallbackAPIVersion.VERSION2
except Exception:  # noqa: BLE001
    _CALLBACK_API = None


def _reason_failed(reason) -> bool:
    if reason is None:
        return False
    if hasattr(reason, "is_failure"):
        try:
            return bool(reason.is_failure)
        except Exception:  # noqa: BLE001
            pass
    try:
        return int(reason) != 0
    except Exception:  # noqa: BLE001
        return False


class MQTTBus:
    """A shared MQTT client. Falls back to a pure-Python in-process bus if the
    broker is unreachable, so the whole system still runs (per Rule 3: always
    provide a working path even without external infra)."""

    def __init__(self, client_id: str):
        self.client_id = client_id
        self._handlers: dict[str, list[Handler]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._connected = False
        self._fallback = False
        self._fallback_bus: "InProcessBus | None" = None
        self._broker_subs: set[str] = set()
        self._loop_started = False
        self._stopping = False
        self._inflight: set[asyncio.Task] = set()
        self._reconnect_task: asyncio.Task | None = None

        kwargs = {"client_id": client_id, "protocol": mqtt.MQTTv5}
        if _CALLBACK_API is not None:
            self._client = mqtt.Client(callback_api_version=_CALLBACK_API, **kwargs)
        else:
            self._client = mqtt.Client(**kwargs)
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._client.on_disconnect = self._on_disconnect

    async def _broker_tcp_reachable(self, timeout: float = 1.0) -> bool:
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(settings.mqtt_host, settings.mqtt_port),
                timeout=timeout,
            )
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
            return True
        except Exception:  # noqa: BLE001
            return False

    async def connect(self):
        self._stopping = False
        self._loop = asyncio.get_running_loop()
        try:
            if not await self._broker_tcp_reachable(timeout=1.0):
                raise ConnectionError(f"MQTT broker unreachable at {settings.mqtt_host}:{settings.mqtt_port}")
            self._client.connect(settings.mqtt_host, settings.mqtt_port, keepalive=30)
            self._client.loop_start()
            self._loop_started = True
            for _ in range(20):
                if self._connected:
                    break
                await asyncio.sleep(0.1)
            if not self._connected:
                raise ConnectionError("MQTT broker did not acknowledge connection in time")
            logger.info("MQTT connected to %s:%s as %s", settings.mqtt_host, settings.mqtt_port, self.client_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("MQTT broker unavailable (%s); using in-process fallback bus", exc)
            self._stop_network_loop()
            self._fallback = True
            self._fallback_bus = InProcessBus.shared()
            self._connected = False
            import os
            if os.environ.get("MQTT_RETRY_BROKER", "1").lower() not in ("0", "false", "no"):
                self._start_broker_retry()

    def _start_broker_retry(self):
        if self._stopping:
            return
        if self._reconnect_task is None or self._reconnect_task.done():
            if self._loop is None:
                return
            self._reconnect_task = self._loop.create_task(
                self._retry_broker_loop(), name=f"{self.client_id}-mqtt-retry"
            )

    async def _retry_broker_loop(self):
        """If we started on the in-process fallback, keep trying the real broker."""
        try:
            while not self._stopping and self._fallback:
                await asyncio.sleep(15)
                if self._stopping or not self._fallback:
                    return
                logger.info("MQTT retrying broker %s:%s as %s",
                            settings.mqtt_host, settings.mqtt_port, self.client_id)
                try:
                    if not await self._broker_tcp_reachable(timeout=1.0):
                        raise ConnectionError("broker unreachable")
                    self._client.connect(settings.mqtt_host, settings.mqtt_port, keepalive=30)
                    self._client.loop_start()
                    self._loop_started = True
                    for _ in range(20):
                        if self._connected:
                            break
                        await asyncio.sleep(0.1)
                    if self._connected:
                        self._fallback = False
                        if self._fallback_bus is not None:
                            for topic, handlers in list(self._handlers.items()):
                                for h in list(handlers):
                                    self._fallback_bus.unsubscribe(topic, h)
                        logger.info("MQTT reconnected to broker as %s; leaving in-process fallback",
                                    self.client_id)
                        return
                    self._stop_network_loop()
                except Exception as exc:  # noqa: BLE001
                    logger.info("MQTT broker retry failed for %s: %s", self.client_id, exc)
                    self._stop_network_loop()
        except asyncio.CancelledError:
            self._stop_network_loop()
            raise

    async def disconnect(self):
        logger.info("MQTT disconnect requested for %s (fallback=%s connected=%s)",
                    self.client_id, self._fallback, self._connected)
        self._stopping = True
        self._connected = False
        if self._fallback_bus is not None:
            for topic, handlers in list(self._handlers.items()):
                for h in list(handlers):
                    self._fallback_bus.unsubscribe(topic, h)
        self._handlers.clear()
        task = self._reconnect_task
        self._reconnect_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        inflight = list(self._inflight)
        for t in inflight:
            t.cancel()
        if inflight:
            await asyncio.gather(*inflight, return_exceptions=True)
        self._inflight.clear()
        self._stop_network_loop()
        try:
            self._client.disconnect()
        except Exception:  # noqa: BLE001
            pass

    def _stop_network_loop(self):
        if self._loop_started:
            try:
                self._client.loop_stop()
            except Exception:  # noqa: BLE001
                logger.debug("MQTT loop_stop failed for %s", self.client_id, exc_info=True)
            self._loop_started = False

    def _on_connect(self, client, userdata, *args, **kwargs):
        reason = None
        if args:
            # VERSION2: (connect_flags, reason_code, properties)
            # VERSION1+MQTTv5: (flags, rc, properties)
            if len(args) >= 2:
                reason = args[1]
            else:
                reason = args[0]
        reason = kwargs.get("reason_code", kwargs.get("rc", reason))
        if _reason_failed(reason):
            self._connected = False
            logger.warning("MQTT connect rejected for %s (rc=%s)", self.client_id, reason)
            return
        self._connected = True
        logger.info("MQTT connected as %s (rc=%s); restoring %d subscription(s)",
                    self.client_id, reason, len(self._handlers))
        self._broker_subs.clear()
        for topic in list(self._handlers.keys()):
            try:
                client.subscribe(topic)
                self._broker_subs.add(topic)
                logger.info("MQTT restored subscription %s for %s", topic, self.client_id)
            except Exception as exc:  # noqa: BLE001
                logger.error("MQTT failed to restore subscription %s: %s", topic, exc)

    def _on_disconnect(self, client, userdata, *args, **kwargs):
        reason = None
        if args:
            if len(args) >= 2:
                reason = args[1]  # VERSION2 reason_code
            else:
                reason = args[0]
        reason = kwargs.get("reason_code", kwargs.get("rc", reason))
        self._connected = False
        self._broker_subs.clear()
        if self._stopping:
            logger.info("MQTT disconnected as %s after shutdown (rc=%s)", self.client_id, reason)
            return
        logger.warning("MQTT disconnected as %s (rc=%s); paho will auto-reconnect if broker returns",
                       self.client_id, reason)

    def _schedule_handler(self, handler: Handler, topic: str, payload: dict):
        if self._stopping or self._loop is None or self._loop.is_closed():
            return

        def _start(h=handler, t=topic, p=payload):
            if self._stopping or self._loop is None or self._loop.is_closed():
                return
            task = asyncio.ensure_future(h(t, p), loop=self._loop)
            self._inflight.add(task)
            task.add_done_callback(self._inflight.discard)

        try:
            self._loop.call_soon_threadsafe(_start)
        except RuntimeError:
            pass

    def _on_message(self, client, userdata, msg):
        if self._stopping:
            return
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception:  # noqa: BLE001
            payload = {"raw": msg.payload.decode("utf-8", errors="replace")}
        for topic_pattern, handlers in list(self._handlers.items()):
            if mqtt.topic_matches_sub(topic_pattern, msg.topic):
                for h in list(handlers):
                    self._schedule_handler(h, msg.topic, payload)

    async def subscribe(self, topic: str, handler: Handler):
        handlers = self._handlers.setdefault(topic, [])
        if handler not in handlers:
            handlers.append(handler)
        else:
            logger.debug("MQTT skip duplicate handler for %s as %s", topic, self.client_id)
        if self._fallback:
            assert self._fallback_bus is not None
            self._fallback_bus.subscribe(topic, handler)
        elif self._connected:
            if topic not in self._broker_subs:
                self._client.subscribe(topic)
                self._broker_subs.add(topic)
                logger.info("MQTT subscribed %s as %s", topic, self.client_id)

    async def unsubscribe(self, topic: str, handler: Handler):
        handlers = self._handlers.get(topic, [])
        if handler in handlers:
            handlers.remove(handler)
        if self._fallback and self._fallback_bus is not None:
            self._fallback_bus.unsubscribe(topic, handler)
        if not handlers:
            self._handlers.pop(topic, None)
            if topic in self._broker_subs:
                try:
                    self._client.unsubscribe(topic)
                except Exception:  # noqa: BLE001
                    pass
                self._broker_subs.discard(topic)
                logger.info("MQTT unsubscribed %s as %s", topic, self.client_id)

    async def publish(self, topic: str, payload: dict):
        data = json.dumps(payload)
        if self._fallback:
            assert self._fallback_bus is not None
            await self._fallback_bus.publish(topic, json.loads(data))
        else:
            if not self._connected:
                logger.warning("MQTT publish while disconnected (%s -> %s); message may be queued",
                               self.client_id, topic)
            self._client.publish(topic, data, qos=1)

    def is_connected(self) -> bool:
        return self._connected or self._fallback

    def connection_mode(self) -> str:
        if self._fallback:
            return "fallback-inprocess"
        if self._connected:
            return "mosquitto"
        return "disconnected"

    def simulate_broker_reconnect(self):
        """Test helper: replay disconnect then connect callbacks."""
        self._on_disconnect(self._client, None, 1)
        self._on_connect(self._client, None, {}, 0, None)


class InProcessBus:
    """Fallback pub/sub used only when no real broker is reachable, so demo
    mode still works with zero external infra."""

    _instance: "InProcessBus | None" = None

    def __init__(self):
        self._handlers: dict[str, list[Handler]] = {}

    @classmethod
    def shared(cls) -> "InProcessBus":
        if cls._instance is None:
            cls._instance = InProcessBus()
        return cls._instance

    def subscribe(self, topic: str, handler: Handler):
        handlers = self._handlers.setdefault(topic, [])
        if handler not in handlers:
            handlers.append(handler)

    def unsubscribe(self, topic: str, handler: Handler):
        handlers = self._handlers.get(topic, [])
        if handler in handlers:
            handlers.remove(handler)
        if not handlers:
            self._handlers.pop(topic, None)

    async def publish(self, topic: str, payload: dict):
        pending = []
        for pattern, handlers in list(self._handlers.items()):
            if mqtt.topic_matches_sub(pattern, topic):
                for h in list(handlers):
                    pending.append(h(topic, payload))
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
