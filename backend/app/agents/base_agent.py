"""Shared base class for camera/laptop/mobile agents: subscribes to its task
topic, dispatches to execute_action(), publishes a structured result, and
periodically announces its status/capabilities for the Agent Registry."""
from __future__ import annotations

import abc
import asyncio
import logging
from datetime import datetime

from ..communication.mqtt_client import MQTTBus
from ..communication import topics
from ..communication.message_schema import ResultMessage, StatusMessage

logger = logging.getLogger("agent")

STATUS_OFFLINE = "OFFLINE"
STATUS_CONNECTING = "CONNECTING"
STATUS_READY = "READY"
STATUS_BUSY = "BUSY"
STATUS_ERROR = "ERROR"


class BaseAgent(abc.ABC):
    agent_type: str
    capabilities: list[str] = []

    def __init__(self, bus: MQTTBus | None, agent_id: str | None = None):
        self.bus = bus
        self.agent_id = agent_id or f"{self.agent_type}-01"
        self.status = STATUS_OFFLINE
        self.current_task: str | None = None
        self._status_task: asyncio.Task | None = None
        self._running = False
        self._work_tasks: set[asyncio.Task] = set()

    def _bus_up(self) -> bool:
        return self.bus is not None and self.bus.is_connected()

    def _idle_status(self) -> str:
        if not self._running:
            return STATUS_OFFLINE
        if self._bus_up():
            return STATUS_READY
        return STATUS_CONNECTING

    async def start(self):
        if self.bus is None:
            raise RuntimeError(f"{self.agent_id} cannot start without an MQTT bus")
        self._running = True
        self.status = STATUS_CONNECTING
        await self._publish_status()
        await self.bus.subscribe(topics.TASK_TOPICS[self.agent_type], self._on_task)
        self.status = self._idle_status()
        await self._publish_status()
        if self._status_task is None or self._status_task.done():
            self._status_task = asyncio.create_task(self._status_loop(), name=f"{self.agent_id}-status")
        logger.info("%s started status=%s", self.agent_id, self.status)

    async def stop(self):
        self._running = False
        self.status = STATUS_OFFLINE
        self.current_task = None
        if self.bus is not None:
            try:
                await self.bus.unsubscribe(topics.TASK_TOPICS[self.agent_type], self._on_task)
            except Exception:  # noqa: BLE001
                logger.debug("%s unsubscribe failed", self.agent_id, exc_info=True)
        task = self._status_task
        self._status_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        work = list(self._work_tasks)
        for t in work:
            t.cancel()
        if work:
            await asyncio.gather(*work, return_exceptions=True)
        self._work_tasks.clear()
        if self.bus is not None:
            try:
                await self._publish_status()
            except Exception:  # noqa: BLE001
                logger.debug("%s failed to publish offline status", self.agent_id, exc_info=True)
        logger.info("%s stopped", self.agent_id)

    async def _status_loop(self):
        try:
            while self._running:
                if self.status not in (STATUS_BUSY, STATUS_ERROR, STATUS_OFFLINE):
                    self.status = self._idle_status()
                await self._publish_status()
                await asyncio.sleep(10)
        except asyncio.CancelledError:
            raise

    async def _publish_status(self):
        if self.bus is None:
            return
        msg = StatusMessage(
            agent_id=self.agent_id,
            agent_type=self.agent_type,
            status=self.status,  # type: ignore[arg-type]
            capabilities=self.capabilities,
            current_task=self.current_task,
            last_seen=datetime.utcnow().isoformat() + "Z",
        )
        await self.bus.publish(topics.status_topic(self.agent_type), msg.model_dump())

    async def _on_task(self, _topic: str, payload: dict):
        target_id = payload.get("target_agent_id")
        if target_id and target_id != self.agent_id:
            return
        task_id = payload.get("task_id")
        subtask_id = payload.get("subtask_id")
        action = payload.get("action")
        self.status = STATUS_BUSY
        self.current_task = task_id
        await self._publish_status()
        msg: ResultMessage | None = None
        work_task = asyncio.create_task(
            self.execute_action(action, payload.get("payload", {})),
            name=f"{self.agent_id}-{subtask_id or action}",
        )
        self._work_tasks.add(work_task)
        try:
            result = await work_task
            msg = ResultMessage(
                task_id=task_id,
                subtask_id=subtask_id,
                agent=self.agent_type,
                agent_id=self.agent_id,
                status="completed",
                result=result,
            )
            self.status = self._idle_status()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("agent %s failed action %s", self.agent_id, action)
            msg = ResultMessage(
                task_id=task_id,
                subtask_id=subtask_id,
                agent=self.agent_type,
                agent_id=self.agent_id,
                status="failed",
                error=str(exc),
            )
            self.status = STATUS_ERROR
        finally:
            self._work_tasks.discard(work_task)
            self.current_task = None
            if self._running:
                await self._publish_status()
                if self.status == STATUS_ERROR:
                    # Publish immediate recovery to READY so Master does not reject the next task
                    self.status = self._idle_status()
                    await self._publish_status()
        if msg is not None and self.bus is not None:
            await self.bus.publish(topics.RESULT_TOPICS[self.agent_type], msg.model_dump())

    @abc.abstractmethod
    async def execute_action(self, action: str, payload: dict) -> dict:
        ...
