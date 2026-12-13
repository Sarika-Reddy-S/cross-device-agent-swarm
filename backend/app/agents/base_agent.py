
"""Shared base class for camera/laptop/mobile agents: subscribes to its task
topic, dispatches to execute_action(), publishes a structured result, and
periodically announces its status/capabilities for the Agent Registry.
"""
from __future__ import annotations

import abc
import asyncio
from collections import OrderedDict
import logging
import time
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

DEFAULT_DEDUP_MAX_ENTRIES = 512
DEFAULT_DEDUP_TTL_SECONDS = 3600.0


class BaseAgent(abc.ABC):
    agent_type: str
    capabilities: list[str] = []

    def __init__(
        self,
        bus: MQTTBus | None,
        agent_id: str | None = None,
        *,
        dedup_max_entries: int = DEFAULT_DEDUP_MAX_ENTRIES,
        dedup_ttl_seconds: float = DEFAULT_DEDUP_TTL_SECONDS,
    ):
        self.bus = bus
        self.agent_id = agent_id or f"{self.agent_type}-01"
        self.status = STATUS_OFFLINE
        self.current_task: str | None = None
        self._status_task: asyncio.Task | None = None
        self._running = False
        self._stopping = False

        self._work_tasks: set[asyncio.Task] = set()
        self._active_work_task: asyncio.Task | None = None
        self._active_dispatch_id: str | None = None
        self._active_task_key: tuple[str, str | None, int] | None = None
        self._cancel_requested: bool = False

        self._recent_tasks: OrderedDict[
            tuple[str, str | None, int], float
        ] = OrderedDict()

        self._dedup_max_entries = max(1, int(dedup_max_entries))
        self._dedup_ttl_seconds = max(0.0, float(dedup_ttl_seconds))

    def _bus_up(self) -> bool:
        return self.bus is not None and self.bus.is_connected()

    def _idle_status(self) -> str:
        if not self._running:
            return STATUS_OFFLINE
        if self._bus_up():
            return STATUS_READY
        return STATUS_CONNECTING

    def _prune_recent_tasks(self, now: float | None = None):
        current = time.monotonic() if now is None else now

        while self._recent_tasks:
            _key, recorded_at = next(iter(self._recent_tasks.items()))

            if (current - recorded_at) > self._dedup_ttl_seconds:
                self._recent_tasks.popitem(last=False)
            else:
                break

    def _record_recent_task(self, key: tuple[str, str | None, int]):
        now = time.monotonic()
        self._prune_recent_tasks(now)

        if key in self._recent_tasks:
            self._recent_tasks.move_to_end(key)
        else:
            while len(self._recent_tasks) >= self._dedup_max_entries:
                self._recent_tasks.popitem(last=False)

        self._recent_tasks[key] = now

    async def start(self):
        if self.bus is None:
            raise RuntimeError(
                f"{self.agent_id} cannot start without an MQTT bus"
            )

        self._stopping = False
        self._running = True
        self.status = STATUS_CONNECTING

        await self._publish_status()

        await self.bus.subscribe(
            topics.TASK_TOPICS[self.agent_type],
            self._on_task,
        )

        await self.bus.subscribe(
            topics.CANCEL_TOPICS[self.agent_type],
            self._on_cancel,
        )

        self.status = self._idle_status()
        await self._publish_status()

        if self._status_task is None or self._status_task.done():
            self._status_task = asyncio.create_task(
                self._status_loop(),
                name=f"{self.agent_id}-status",
            )

        logger.info("%s started status=%s", self.agent_id, self.status)

    async def stop(self):
        self._stopping = True
        self._running = False
        self.status = STATUS_OFFLINE
        self.current_task = None

        if self.bus is not None:
            try:
                await self.bus.unsubscribe(
                    topics.TASK_TOPICS[self.agent_type],
                    self._on_task,
                )

                await self.bus.unsubscribe(
                    topics.CANCEL_TOPICS[self.agent_type],
                    self._on_cancel,
                )

            except Exception:  # noqa: BLE001
                logger.debug(
                    "%s unsubscribe failed",
                    self.agent_id,
                    exc_info=True,
                )

        status_task = self._status_task
        self._status_task = None

        if status_task is not None and not status_task.done():
            status_task.cancel()

            try:
                await status_task
            except asyncio.CancelledError:
                pass

        work = list(self._work_tasks)

        for task in work:
            task.cancel()

        if work:
            await asyncio.gather(*work, return_exceptions=True)

        self._work_tasks.clear()
        self._active_work_task = None
        self._active_dispatch_id = None
        self._active_task_key = None

        if self.bus is not None:
            try:
                await self._publish_status()
            except Exception:  # noqa: BLE001
                logger.debug(
                    "%s failed to publish offline status",
                    self.agent_id,
                    exc_info=True,
                )

        logger.info("%s stopped", self.agent_id)

    async def _status_loop(self):
        try:
            while self._running:
                if (
                    self._active_task_key is None
                    and not self._work_tasks
                    and self.status not in (
                        STATUS_BUSY,
                        STATUS_ERROR,
                        STATUS_OFFLINE,
                    )
                ):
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

        await self.bus.publish(
            topics.status_topic(self.agent_type),
            msg.model_dump(),
        )

    async def _on_task(self, _topic: str, payload: dict):
        if self._stopping:
            return

        target_id = payload.get("target_agent_id")

        if not isinstance(target_id, str) or not target_id.strip():
            logger.warning(
                "%s rejecting task %s/%s: missing or invalid target_agent_id=%r",
                self.agent_id,
                payload.get("task_id"),
                payload.get("subtask_id"),
                target_id,
            )
            return

        if target_id != self.agent_id:
            logger.debug(
                "%s ignoring task %s addressed to %s",
                self.agent_id,
                payload.get("task_id"),
                target_id,
            )
            return

        task_id = payload.get("task_id")
        subtask_id = payload.get("subtask_id")
        dispatch_id = payload.get("dispatch_id")
        action = payload.get("action")

        try:
            retry_count = int(payload.get("retry_count") or 0)
        except (TypeError, ValueError):
            retry_count = 0

        dedup_key = (
            str(task_id or ""),
            str(subtask_id) if subtask_id is not None else None,
            retry_count,
        )

        self._prune_recent_tasks()

        if self._active_task_key == dedup_key:
            logger.info(
                "%s ignoring duplicate in-flight task %s",
                self.agent_id,
                dedup_key,
            )
            return

        if dedup_key in self._recent_tasks:
            logger.info(
                "%s ignoring duplicate completed task %s",
                self.agent_id,
                dedup_key,
            )
            return

        if (
            self._active_task_key is not None
            or self.status == STATUS_BUSY
            or self._work_tasks
        ):
            logger.warning(
                "%s rejecting task %s/%s while busy with %s",
                self.agent_id,
                task_id,
                subtask_id,
                self.current_task,
            )

            if self.bus is not None and task_id is not None:
                busy_msg = ResultMessage(
                    dispatch_id=dispatch_id,
                    task_id=task_id,
                    subtask_id=subtask_id,
                    agent=self.agent_type,
                    agent_id=self.agent_id,
                    status="failed",
                    error=(
                        f"Agent {self.agent_id} is busy "
                        f"with task {self.current_task}"
                    ),
                )

                await self.bus.publish(
                    topics.RESULT_TOPICS[self.agent_type],
                    busy_msg.model_dump(),
                )

            return

        # Claim the worker synchronously before any await.
        self._active_task_key = dedup_key
        self._active_dispatch_id = dispatch_id
        self._cancel_requested = False
        self.status = STATUS_BUSY
        self.current_task = task_id

        work_task: asyncio.Task | None = None
        msg: ResultMessage | None = None

        try:
            await self._publish_status()

            work_task = asyncio.create_task(
                self.execute_action(action, payload.get("payload", {})),
                name=f"{self.agent_id}-{subtask_id or action}",
            )

            self._active_work_task = work_task
            self._work_tasks.add(work_task)

            result = await work_task

            self._record_recent_task(dedup_key)

            msg = ResultMessage(
                dispatch_id=dispatch_id,
                task_id=task_id,
                subtask_id=subtask_id,
                agent=self.agent_type,
                agent_id=self.agent_id,
                status="completed",
                result=result,
            )

            self.status = self._idle_status()

        except asyncio.CancelledError:
            self._record_recent_task(dedup_key)
            if self._cancel_requested and not self._stopping:
                logger.info(
                    "%s subtask %s/%s cancelled by master",
                    self.agent_id,
                    task_id,
                    subtask_id,
                )
                msg = ResultMessage(
                    dispatch_id=dispatch_id,
                    task_id=task_id,
                    subtask_id=subtask_id,
                    agent=self.agent_type,
                    agent_id=self.agent_id,
                    status="failed",
                    error="cancelled by user",
                )
                self.status = self._idle_status()
            else:
                raise

        except Exception as exc:  # noqa: BLE001
            self._record_recent_task(dedup_key)

            logger.exception(
                "agent %s failed action %s",
                self.agent_id,
                action,
            )

            msg = ResultMessage(
                dispatch_id=dispatch_id,
                task_id=task_id,
                subtask_id=subtask_id,
                agent=self.agent_type,
                agent_id=self.agent_id,
                status="failed",
                error=str(exc),
            )

            self.status = STATUS_ERROR

        finally:
            if work_task is not None:
                self._work_tasks.discard(work_task)

            if self._active_work_task is work_task:
                self._active_work_task = None
                self._active_task_key = None
                self._active_dispatch_id = None
                self._cancel_requested = False
                self.current_task = None

            if self._running:
                if self.status == STATUS_BUSY:
                    self.status = self._idle_status()

                await self._publish_status()

                if self.status == STATUS_ERROR:
                    # Recover immediately so Master can dispatch the next task.
                    self.status = self._idle_status()
                    await self._publish_status()

        if msg is not None and self.bus is not None:
            await self.bus.publish(
                topics.RESULT_TOPICS[self.agent_type],
                msg.model_dump(),
            )

    async def _on_cancel(self, _topic: str, payload: dict):
        """Cancel only the active task attempt addressed to this worker."""
        if self._stopping:
            return

        target_id = payload.get("target_agent_id")
        task_id = payload.get("task_id")
        subtask_id = payload.get("subtask_id")
        dispatch_id = payload.get("dispatch_id")

        if target_id != self.agent_id:
            return

        if not isinstance(task_id, str) or not task_id.strip():
            return

        if not isinstance(dispatch_id, str) or not dispatch_id.strip():
            return

        active_key = self._active_task_key

        if active_key is None:
            return

        if active_key[0] != task_id or active_key[1] != subtask_id:
            return

        if self._active_dispatch_id != dispatch_id:
            logger.info(
                "%s ignoring stale cancellation for %s/%s",
                self.agent_id,
                task_id,
                subtask_id,
            )
            return

        work_task = self._active_work_task

        if work_task is None or work_task.done():
            return

        logger.info(
            "%s cancelling task=%s subtask=%s dispatch=%s",
            self.agent_id,
            task_id,
            subtask_id,
            dispatch_id,
        )

        self._cancel_requested = True
        work_task.cancel()

    @abc.abstractmethod
    async def execute_action(self, action: str, payload: dict) -> dict:
        ...
