"""Master Agent: plans a user request, dispatches subtasks over MQTT in
dependency order, collects results, retries failures with exponential
backoff, verifies important actions, and combines everything into a final
response.

State machine per task: CREATED -> PLANNING -> RUNNING -> (WAITING while
subtasks run) -> VERIFYING -> COMPLETED | FAILED. RETRYING is entered
per-subtask, not the whole task.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import time
import uuid

from ..communication.mqtt_client import MQTTBus
from ..communication import topics
from ..communication.message_schema import TaskMessage, StatusMessage
from ..planner.task_planner import plan_task_async
from ..planner.action_planner import PlanValidationError, is_action_supported
from ..services import task_service, execution_service, agent_service
from ..services.event_bus import event_bus
from ..services.verification_service import verify_result
from ..config import settings
from .base_agent import STATUS_BUSY, STATUS_CONNECTING, STATUS_OFFLINE, STATUS_READY

logger = logging.getLogger("master")

RETRY_BACKOFF = [1, 2, 4]  # seconds, matches MAX_TASK_RETRIES=3
REQUIRED_STUDENT_FIELDS = ("name", "roll_number", "college", "branch")


@dataclass
class PendingExecution:
    """Tracks the single active dispatch attempt for a subtask."""

    task_id: str
    subtask_id: str
    agent_type: str
    agent_id: str
    dispatch_id: str
    event: asyncio.Event


class MasterAgent:
    agent_type = "master"

    def __init__(self, bus: MQTTBus):
        self.bus = bus
        self.agent_id = "master-01"
        self.status = STATUS_OFFLINE
        # subtask_id -> PendingExecution for the currently active attempt
        self._pending: dict[str, PendingExecution] = {}
        self._pending_by_task: dict[str, set[str]] = {}
        # dispatch_id -> validated ResultMessage payload
        self._last_result: dict[str, dict] = {}
        self._exec_ids: dict[str, str] = {}
        self._bg_tasks: set[asyncio.Task] = set()
        self._task_runners: dict[str, asyncio.Task] = {}
        self._cancelled_tasks: set[str] = set()
        self._agent_statuses: dict[str, dict[str, str]] = {
            agent_type: {} for agent_type in ("camera", "laptop", "mobile")
        }
        self._agent_last_seen: dict[str, dict[str, float]] = {
            agent_type: {} for agent_type in ("camera", "laptop", "mobile")
        }
        self._agent_capabilities: dict[str, dict[str, list[str]]] = {
            agent_type: {} for agent_type in ("camera", "laptop", "mobile")
        }
        self._reserved_instances: dict[str, set[str]] = {}
        self._subtask_workers: dict[str, dict[str, str]] = {}
        self._running = False

    def _idle_status(self) -> str:
        if not self._running:
            return STATUS_OFFLINE
        if self.bus is not None and self.bus.is_connected():
            return STATUS_READY
        return STATUS_CONNECTING

    async def start(self):
        self._running = True
        self.status = STATUS_CONNECTING
        await self._publish_status()
        for agent_type in ("camera", "laptop", "mobile"):
            await self.bus.subscribe(topics.RESULT_TOPICS[agent_type], self._on_result)
            await self.bus.subscribe(topics.status_topic(agent_type), self._on_status)
        self.status = self._idle_status()
        await self._publish_status()
        logger.info("master agent started status=%s", self.status)

    async def stop(self):
        self._running = False
        self.status = STATUS_OFFLINE
        for tid in list(self._task_runners.keys()):
            self._cancelled_tasks.add(tid)
            for sid in list(self._pending_by_task.get(tid, ())):
                pending_exec = self._pending.get(sid)
                if pending_exec is not None:
                    pending_exec.event.set()
        pending = list(self._bg_tasks)
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._bg_tasks.clear()
        self._task_runners.clear()
        self._pending.clear()
        self._pending_by_task.clear()
        self._last_result.clear()
        self._reserved_instances.clear()
        self._subtask_workers.clear()
        task_service.fail_orphaned_tasks("interrupted by server shutdown")
        if self.bus is not None:
            for agent_type in ("camera", "laptop", "mobile"):
                try:
                    await self.bus.unsubscribe(topics.RESULT_TOPICS[agent_type], self._on_result)
                    await self.bus.unsubscribe(topics.status_topic(agent_type), self._on_status)
                except Exception:  # noqa: BLE001
                    logger.debug("master unsubscribe failed", exc_info=True)
        logger.info("master agent stopped")

    async def _publish_status(self):
        if self.bus is None:
            return
        msg = StatusMessage(
            agent_id=self.agent_id,
            agent_type=self.agent_type,
            status=self.status,  # type: ignore[arg-type]
            capabilities=["plan", "dispatch", "verify"],
            current_task=None,
        )
        await self.bus.publish(topics.status_topic("master"), msg.model_dump())

    def spawn(self, coro, *, task_id: str | None = None) -> asyncio.Task:
        task = asyncio.create_task(coro, name=f"master-execute-{task_id or 'task'}")
        self._bg_tasks.add(task)
        if task_id:
            self._task_runners[task_id] = task

        def _done(t: asyncio.Task):
            self._bg_tasks.discard(t)
            if task_id and self._task_runners.get(task_id) is t:
                self._task_runners.pop(task_id, None)

        task.add_done_callback(_done)
        return task

    async def _on_status(self, _topic: str, payload: dict):
        agent_type = payload.get("agent_type")
        agent_id = payload.get("agent_id")
        status = payload.get("status")
        if agent_type and agent_id and status:
            self._agent_statuses.setdefault(agent_type, {})[agent_id] = status
            self._agent_last_seen.setdefault(agent_type, {})[agent_id] = time.monotonic()
            caps = payload.get("capabilities")
            if isinstance(caps, list):
                self._agent_capabilities.setdefault(agent_type, {})[agent_id] = list(caps)
        agent_service.upsert_status(payload)

    def _effective_instances(self, agent_type: str) -> dict[str, str]:
        """Return instance -> status for agent_type, expiring stale heartbeats."""
        raw = self._agent_statuses.get(agent_type, {})
        seen_map = self._agent_last_seen.get(agent_type, {})
        now = time.monotonic()
        timeout = agent_service.OFFLINE_TIMEOUT_SECONDS
        out: dict[str, str] = {}
        for aid, st in raw.items():
            last = seen_map.get(aid)
            if last is not None and (now - last) > timeout and st not in agent_service.OFFLINE_STATUSES:
                out[aid] = STATUS_OFFLINE
            else:
                out[aid] = st
        return out

    def _select_agent_instance(
        self,
        agent_type: str,
        action: str | None = None,
        preferred_agent_id: str | None = None,
    ) -> str | None:
        """Select a single READY, unreserved agent_id for instance-specific dispatch.

        Never selects BUSY, OFFLINE, ERROR, CONNECTING, or already-reserved workers
        under the single-task-per-worker policy. Prefers ``preferred_agent_id``
        when supplied (e.g. local filesystem follow-ups) and capability-matches
        against ``self._agent_capabilities``.
        """
        instances = self._effective_instances(agent_type)
        if not instances:
            return None
        reserved = self._reserved_instances.get(agent_type, set())
        caps_map = self._agent_capabilities.get(agent_type, {})

        eligible_ids = [
            aid for aid, st in instances.items()
            if st in ("READY", "online") and aid not in reserved
        ]
        if not eligible_ids:
            return None

        if preferred_agent_id and preferred_agent_id in eligible_ids:
            return preferred_agent_id

        if action:
            capable = [
                aid for aid in eligible_ids
                if action in (caps_map.get(aid) or [])
            ]
            if capable:
                return capable[0]

        return eligible_ids[0]

    def _current_agent_statuses(self) -> dict[str, str]:
        """Summarize live status per agent_type (separate from intent selection)."""
        summary: dict[str, str] = {}
        healthy = {"READY", "BUSY", "online", "CONNECTING"}
        for agent_type in list(self._agent_statuses.keys()):
            vals = list(self._effective_instances(agent_type).values())
            if any(v in healthy for v in vals):
                summary[agent_type] = next(v for v in vals if v in healthy)
            elif vals:
                summary[agent_type] = vals[0]
        return summary

    def _unavailable_required_agents(self, plan: dict) -> list[tuple[str, str]]:
        """Check availability of agents strictly required by the plan.

        Runs only when MasterAgent is actively running on the bus so isolated
        unit tests calling run_task() without start() still behave as expected.
        """
        if not self._running:
            return []

        eligible = {"READY", "online"}
        required_types = sorted({t["agent"] for t in plan["tasks"]})
        unavailable: list[tuple[str, str]] = []

        for agent_type in required_types:
            instances = self._effective_instances(agent_type)
            reserved = self._reserved_instances.get(agent_type, set())
            if any(st in eligible and aid not in reserved for aid, st in instances.items()):
                continue
            if any(st in ("BUSY", "busy") or aid in reserved for aid, st in instances.items()):
                state = STATUS_BUSY
            elif instances:
                state = next(iter(instances.values()))
            else:
                state = STATUS_OFFLINE
            unavailable.append((agent_type, state))
        return unavailable

    async def _on_result(self, _topic: str, payload: dict):
        subtask_id = payload.get("subtask_id")
        if not isinstance(subtask_id, str) or not subtask_id.strip():
            logger.warning("Ignoring result with missing or invalid subtask_id=%r", subtask_id)
            return
        pending = self._pending.get(subtask_id)
        if pending is None:
            return

        task_id = payload.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip() or task_id != pending.task_id:
            logger.warning(
                "Ignoring result for subtask %s with mismatched task_id=%r (expected %r)",
                subtask_id,
                task_id,
                pending.task_id,
            )
            return

        actual_agent_id = payload.get("agent_id")
        if not isinstance(actual_agent_id, str) or not actual_agent_id.strip():
            logger.warning(
                "Ignoring result for task %s/%s: missing or empty agent_id",
                task_id,
                subtask_id,
            )
            return
        if actual_agent_id != pending.agent_id:
            logger.warning(
                "Ignoring result for task %s/%s from unexpected agent_id=%s (expected %s)",
                task_id,
                subtask_id,
                actual_agent_id,
                pending.agent_id,
            )
            return

        dispatch_id = payload.get("dispatch_id")
        if not isinstance(dispatch_id, str) or not dispatch_id.strip():
            logger.warning(
                "Ignoring result for task %s/%s from %s: missing or empty dispatch_id",
                task_id,
                subtask_id,
                actual_agent_id,
            )
            return
        if dispatch_id != pending.dispatch_id:
            logger.warning(
                "Ignoring obsolete/mismatched dispatch result for task %s/%s from %s: "
                "dispatch_id=%s (expected %s)",
                task_id,
                subtask_id,
                actual_agent_id,
                dispatch_id,
                pending.dispatch_id,
            )
            return

        self._last_result[pending.dispatch_id] = payload
        pending.event.set()

    def _is_cancelled(self, task_id: str) -> bool:
        if task_id in self._cancelled_tasks:
            return True
        t = task_service.get_task(task_id)
        return bool(t and t.get("status") == "CANCELLED")


    async def cancel_task(self, task_id: str) -> dict | None:
        """Cancel a task locally and request cancellation from active workers."""
        task = task_service.get_task(task_id)

        if not task:
            return None

        if task["status"] in ("COMPLETED", "FAILED", "CANCELLED"):
            return task

        self._cancelled_tasks.add(task_id)

        # Snapshot active dispatches before cancelling the runner.
        active_dispatches = [
            self._pending[sid]
            for sid in list(self._pending_by_task.get(task_id, ()))
            if sid in self._pending
            and self._pending[sid].task_id == task_id
        ]

        # First notify the actual workers over MQTT.
        for pending_exec in active_dispatches:
            cancel_topic = topics.CANCEL_TOPICS.get(
                pending_exec.agent_type
            )

            if not cancel_topic:
                logger.warning(
                    "No cancellation topic for agent type %s",
                    pending_exec.agent_type,
                )
                continue

            cancel_payload = {
                "task_id": pending_exec.task_id,
                "subtask_id": pending_exec.subtask_id,
                "dispatch_id": pending_exec.dispatch_id,
                "target_agent_id": pending_exec.agent_id,
            }

            try:
                await self.bus.publish(
                    cancel_topic,
                    cancel_payload,
                )

                logger.info(
                    "Published cancellation for task=%s subtask=%s "
                    "agent=%s dispatch=%s",
                    pending_exec.task_id,
                    pending_exec.subtask_id,
                    pending_exec.agent_id,
                    pending_exec.dispatch_id,
                )

            except Exception:
                logger.exception(
                    "Failed to publish cancellation to worker %s",
                    pending_exec.agent_id,
                )

        # Update task and subtask records.
        task_service.update_task_status(
            task_id,
            "CANCELLED",
            error="cancelled by user",
        )

        task_service.cancel_pending_subtasks(
            task_id,
            error="cancelled by user",
        )

        # Wake any coroutines waiting for worker results.
        for pending_exec in active_dispatches:
            pending_exec.event.set()

        # Stop the Master Agent's local orchestration.
        runner = self._task_runners.get(task_id)

        if runner is not None and not runner.done():
            runner.cancel()

        await event_bus.emit(
            task_id,
            "master",
            "task_cancelled",
            "task cancellation requested from active workers",
            level="WARN",
        )

        return task_service.get_task(task_id)

    async def run_task(self, user_request: str) -> dict:
        """Create + execute to completion (used by tests and internal callers)."""
        task = task_service.create_task(user_request)
        runner = asyncio.current_task()
        if runner is not None:
            self._task_runners[task.id] = runner
        try:
            await self._execute_task(task.id)
        finally:
            if self._task_runners.get(task.id) is runner:
                self._task_runners.pop(task.id, None)
        return task_service.get_task(task.id)

    def begin_task(self, user_request: str) -> dict:
        """Create the task row immediately and execute in the background."""
        task = task_service.create_task(user_request)
        self.spawn(self._guarded_execute(task.id), task_id=task.id)
        return task_service.get_task(task.id)

    def begin_existing(self, task_id: str) -> dict:
        self.spawn(self._guarded_execute(task_id), task_id=task_id)
        return task_service.get_task(task_id)

    async def _guarded_execute(self, task_id: str):
        try:
            await self._execute_task(task_id)
        except asyncio.CancelledError:
            task_service.cancel_pending_subtasks(task_id, error="cancelled by user")
            task_service.update_task_status(task_id, "CANCELLED", error="cancelled by user")
            self.status = self._idle_status()
        except Exception as exc:  # noqa: BLE001
            logger.exception("background execution failed for %s", task_id)
            task_service.update_task_status(task_id, "FAILED", error=str(exc))
            await event_bus.emit(task_id, "master", "task_failed", str(exc), level="ERROR")
            self.status = self._idle_status()

    async def _execute_task(self, task_id: str) -> dict:
        task = task_service.get_task(task_id)
        if not task:
            raise RuntimeError(f"task {task_id} not found")
        if self._is_cancelled(task_id):
            task_service.cancel_pending_subtasks(task_id)
            return task_service.get_task(task_id)

        user_request = task["user_request"]
        self.status = STATUS_BUSY
        await event_bus.emit(task_id, "master", "task_created", "task created")

        try:
            plan = await plan_task_async(
                user_request,
                agent_statuses=self._current_agent_statuses() or None,
            )
        except PlanValidationError as exc:
            task_service.update_task_status(task_id, "FAILED", error=str(exc))
            await event_bus.emit(task_id, "master", "planning_failed", str(exc), level="ERROR")
            self.status = self._idle_status()
            return task_service.get_task(task_id)

        unavailable = self._unavailable_required_agents(plan)
        if unavailable:
            detail = ", ".join(f"{agent} ({state})" for agent, state in unavailable)
            err = f"Required agent(s) unavailable: {detail}"
            task_service.update_task_status(task_id, "FAILED", error=err)
            await event_bus.emit(task_id, "master", "agent_unavailable", err, level="ERROR")
            self.status = self._idle_status()
            return task_service.get_task(task_id)

        if self._is_cancelled(task_id):
            task_service.cancel_pending_subtasks(task_id)
            self.status = self._idle_status()
            return task_service.get_task(task_id)

        task_service.create_subtasks(task_id, plan)
        planner_provider = plan.get("planner_provider", "unknown")
        planner_detail = f"decomposed into {len(plan['tasks'])} subtask(s) via {planner_provider}"
        if plan.get("planner_fallback_reason"):
            planner_detail += f" ({plan['planner_fallback_reason']})"
        await event_bus.emit(task_id, "master", "planning_complete", planner_detail)

        if self._is_cancelled(task_id):
            task_service.cancel_pending_subtasks(task_id)
            self.status = self._idle_status()
            return task_service.get_task(task_id)

        task_service.update_task_status(task_id, "RUNNING")
        subtasks = {t["id"]: t for t in plan["tasks"]}
        completed: set[str] = set()
        failed = False
        cancelled = False

        try:
            while len(completed) < len(subtasks) and not failed and not cancelled:
                if self._is_cancelled(task_id):
                    cancelled = True
                    break
                ready = [
                    t for tid, t in subtasks.items()
                    if tid not in completed and all(dep in completed for dep in t.get("depends_on", []))
                ]
                if not ready:
                    failed = True
                    task_service.update_task_status(task_id, "FAILED", error="Dependency deadlock")
                    break

                results = await asyncio.gather(*[self._run_subtask(task_id, t) for t in ready])
                if self._is_cancelled(task_id):
                    cancelled = True
                    break
                for tid, ok in zip([t["id"] for t in ready], results):
                    if ok:
                        completed.add(tid)
                    else:
                        failed = True

            if cancelled or self._is_cancelled(task_id):
                task_service.cancel_pending_subtasks(task_id)
                task_service.update_task_status(task_id, "CANCELLED", error="cancelled by user")
            elif failed:
                task_snapshot = task_service.get_task(task_id) or {}
                subtask_errors = [
                    s.get("error")
                    for s in task_snapshot.get("subtasks", [])
                    if s.get("status") == "FAILED" and s.get("error")
                ]
                if len(subtask_errors) == 1:
                    err_msg = subtask_errors[0]
                elif subtask_errors:
                    err_msg = "one or more subtasks failed: " + "; ".join(subtask_errors)
                else:
                    err_msg = "one or more subtasks failed"
                task_service.update_task_status(task_id, "FAILED", error=err_msg)
                await event_bus.emit(task_id, "master", "task_failed", err_msg, level="ERROR")
            else:
                task_service.update_task_status(task_id, "VERIFYING")
                await event_bus.emit(task_id, "master", "verifying", "verifying final state")
                if self._is_cancelled(task_id):
                    task_service.cancel_pending_subtasks(task_id)
                    task_service.update_task_status(task_id, "CANCELLED", error="cancelled by user")
                else:
                    final_result = self._combine_results(task_id, subtasks)
                    final_result["planner_provider"] = plan.get("planner_provider", "unknown")
                    if plan.get("planner_model"):
                        final_result["planner_model"] = plan["planner_model"]
                    if plan.get("planner_fallback_reason"):
                        final_result["planner_fallback_reason"] = plan["planner_fallback_reason"]
                    if task_service.update_task_status(task_id, "COMPLETED", result=final_result):
                        await event_bus.emit(task_id, "master", "task_completed", "task completed successfully")
        except asyncio.CancelledError:
            task_service.cancel_pending_subtasks(task_id)
            task_service.update_task_status(task_id, "CANCELLED", error="cancelled by user")
            self.status = self._idle_status()
            raise
        finally:
            self._pending_by_task.pop(task_id, None)
            self._subtask_workers.pop(task_id, None)
            self._cancelled_tasks.discard(task_id)
            self.status = self._idle_status()

        return task_service.get_task(task_id)

    async def _run_subtask(self, task_id: str, subtask: dict) -> bool:
        subtask_id = subtask["id"]
        agent = subtask["agent"]
        action = subtask["action"]
        if not is_action_supported(agent, action):
            err = f"Unsupported action '{action}' for agent '{agent}'"
            task_service.update_subtask(subtask_id, status="FAILED", error=err)
            await event_bus.emit(task_id, agent, "subtask_failed", err, level="ERROR")
            return False
        if self._is_cancelled(task_id):
            task_service.update_subtask(subtask_id, status="CANCELLED", error="cancelled by user")
            return False

        payload = self._build_payload(subtask, task_id)

        if payload.get("extraction_failed"):
            error = payload.get("error") or "extraction failed"
            task_service.update_subtask(subtask_id, status="FAILED", input=payload, error=error)
            await event_bus.emit(task_id, agent, "subtask_failed", error, level="ERROR")
            return False

        preferred_worker: str | None = None
        if agent == "laptop" and action in ("read_file", "move_file"):
            task_workers = self._subtask_workers.get(task_id, {})
            for dep_id in subtask.get("depends_on", []):
                if dep_id in task_workers:
                    preferred_worker = task_workers[dep_id]
                    break

        task_service.update_subtask(subtask_id, status="RUNNING", input=payload)
        await event_bus.emit(task_id, agent, "subtask_started", f"{agent}: {action}")
        self._pending_by_task.setdefault(task_id, set()).add(subtask_id)

        try:
            for attempt in range(settings.max_task_retries + 1):
                if self._is_cancelled(task_id):
                    task_service.update_subtask(subtask_id, status="CANCELLED", error="cancelled by user")
                    return False

                target_agent_id = self._select_agent_instance(
                    agent, action=action, preferred_agent_id=preferred_worker
                )
                if not target_agent_id:
                    instances = self._effective_instances(agent)
                    reserved = self._reserved_instances.get(agent, set())
                    if any(st in ("BUSY", "busy") or aid in reserved for aid, st in instances.items()):
                        err = f"No READY {agent} worker available (all instances BUSY)"
                    else:
                        err = f"No READY {agent} worker available"
                    logger.warning("Refusing dispatch for %s:%s (%s)", agent, action, err)
                    task_service.update_subtask(subtask_id, status="FAILED", error=err)
                    await event_bus.emit(task_id, agent, "agent_unavailable", err, level="ERROR")
                    return False

                exec_id = execution_service.start_execution(task_id, subtask_id, agent, action)
                dispatch_id = str(uuid.uuid4())
                ev = asyncio.Event()
                pending_exec = PendingExecution(
                    task_id=task_id,
                    subtask_id=subtask_id,
                    agent_type=agent,
                    agent_id=target_agent_id,
                    dispatch_id=dispatch_id,
                    event=ev,
                )
                self._pending[subtask_id] = pending_exec
                self._reserved_instances.setdefault(agent, set()).add(target_agent_id)

                msg = TaskMessage(
                    dispatch_id=dispatch_id,
                    task_id=task_id,
                    subtask_id=subtask_id,
                    source_agent="master",
                    target_agent=agent,
                    target_agent_id=target_agent_id,
                    action=action,
                    payload=payload,
                    retry_count=attempt,
                )
                result_msg: dict = {}
                try:
                    await self.bus.publish(topics.TASK_TOPICS[agent], msg.model_dump())
                    await asyncio.wait_for(ev.wait(), timeout=25)
                    result_msg = self._last_result.pop(dispatch_id, {})
                except asyncio.CancelledError:
                    execution_service.finish_execution(exec_id, "cancelled")
                    raise
                except asyncio.TimeoutError:
                    execution_service.finish_execution(exec_id, "failed")
                    if self._is_cancelled(task_id):
                        task_service.update_subtask(subtask_id, status="CANCELLED", error="cancelled by user")
                        return False
                    await event_bus.emit(task_id, agent, "subtask_timeout",
                                         f"{agent}:{action} timed out (attempt {attempt+1})", level="WARN")
                    if attempt < settings.max_task_retries:
                        task_service.update_subtask(subtask_id, status="RETRYING", retry_count=str(attempt + 1))
                        await asyncio.sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)])
                        continue
                    task_service.update_subtask(subtask_id, status="FAILED", error="timeout")
                    return False
                except Exception as exc:  # noqa: BLE001
                    execution_service.finish_execution(exec_id, "failed")
                    task_service.update_subtask(subtask_id, status="FAILED", error=str(exc))
                    await event_bus.emit(task_id, agent, "subtask_failed", f"{agent}:{action} failed: {exc}",
                                         level="ERROR")
                    return False
                finally:
                    if self._pending.get(subtask_id) is pending_exec:
                        self._pending.pop(subtask_id, None)
                    self._last_result.pop(dispatch_id, None)
                    reserved_set = self._reserved_instances.get(agent)
                    if reserved_set is not None:
                        reserved_set.discard(target_agent_id)
                        if not reserved_set:
                            self._reserved_instances.pop(agent, None)

                if self._is_cancelled(task_id):
                    execution_service.finish_execution(exec_id, "cancelled")
                    task_service.update_subtask(subtask_id, status="CANCELLED", error="cancelled by user")
                    return False

                status = result_msg.get("status")

                if status == "completed":
                    execution_service.finish_execution(exec_id, "completed")
                    require_real = bool(payload.get("require_real")) or (not settings.demo_mode)
                    verified, reason = verify_result(
                        agent, action, result_msg.get("result", {}), require_real=require_real
                    )
                    if verified:
                        self._subtask_workers.setdefault(task_id, {})[subtask_id] = target_agent_id
                        task_service.update_subtask(subtask_id, status="COMPLETED", output=result_msg.get("result"))
                        await event_bus.emit(task_id, agent, "subtask_completed",
                                             f"{agent}:{action} completed ({reason})")
                        return True
                    await event_bus.emit(task_id, agent, "verification_failed",
                                         f"{agent}:{action} failed verification ({reason})", level="WARN")
                    if not result_msg.get("error"):
                        result_msg["error"] = reason
                    nested = result_msg.get("result")
                    if isinstance(nested, dict) and not nested.get("error"):
                        nested["error"] = reason
                    status = "failed"  # fall through to retry logic

                execution_service.finish_execution(exec_id, "failed")
                error = result_msg.get("error") or (result_msg.get("result") or {}).get("error") or "unknown error"
                non_retryable = any(
                    marker in error.lower()
                    for marker in (
                        "refusing demo",
                        "refusing simulator",
                        "refusing to assume success",
                        "webcam access failed",
                        "adb is unavailable",
                        "ocr dependency is unavailable",
                        "no physical android device",
                        "multiple android devices",
                        "unauthorized",
                        "misrepresented as physical",
                        "real hardware/execution required",
                        "no connected webcam",
                        "no connected android",
                        "no file matching",
                        "file not found",
                        "unsupported action",
                        "url not in allowlist",
                        "element not found",
                        "not found on connected device",
                        "cancelled by user",
                    )
                )
                if not non_retryable and attempt < settings.max_task_retries and not self._is_cancelled(task_id):
                    task_service.update_subtask(subtask_id, status="RETRYING", retry_count=str(attempt + 1),
                                                 error=error)
                    await event_bus.emit(task_id, agent, "subtask_retry",
                                         f"{agent}:{action} failed, retrying ({error})", level="WARN")
                    await asyncio.sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)])
                    continue

                if self._is_cancelled(task_id):
                    task_service.update_subtask(subtask_id, status="CANCELLED", error="cancelled by user")
                else:
                    task_service.update_subtask(subtask_id, status="FAILED", error=error)
                    await event_bus.emit(task_id, agent, "subtask_failed", f"{agent}:{action} failed: {error}",
                                         level="ERROR")
                return False
        finally:
            pending_exec = self._pending.get(subtask_id)
            if pending_exec is not None and pending_exec.task_id == task_id:
                self._pending.pop(subtask_id, None)
                self._last_result.pop(pending_exec.dispatch_id, None)
            if task_id in self._pending_by_task:
                self._pending_by_task[task_id].discard(subtask_id)

        return False

    def _build_payload(self, subtask: dict, task_id: str) -> dict:
        """Wires planner parameters and upstream OCR/file outputs into downstream payloads.

        For fill_student_form: accepts fields from inline planner payload,
        camera OCR output, or laptop read_file output; missing fields report failure.
        For laptop actions (read_file, search_web): passes upstream file_path or fields.
        """
        action = subtask["action"]
        agent = subtask["agent"]
        base_payload = dict(subtask.get("payload") or {})

        task = task_service.get_task(task_id)
        camera_output = None
        laptop_file_path = None
        laptop_fields: dict = {}
        if task:
            for s in task["subtasks"]:
                out = s.get("output") or {}
                if s["agent"] == "camera" and out and camera_output is None:
                    camera_output = out
                if s["agent"] == "laptop" and out:
                    if s["action"] == "find_file" and out.get("file_path"):
                        laptop_file_path = out["file_path"]
                    if isinstance(out.get("fields"), dict) and out["fields"]:
                        laptop_fields = out["fields"]

        inline_fields = base_payload.get("fields") if isinstance(base_payload.get("fields"), dict) else {}
        fields = (camera_output or {}).get("fields") or laptop_fields or inline_fields or {}

        if action == "fill_student_form":
            missing = [k for k in REQUIRED_STUDENT_FIELDS if not fields.get(k)]
            if missing:
                return {
                    "fields": {},
                    "extraction_failed": True,
                    "error": (
                        f"No extracted student fields from camera OCR, file, or prompt (missing {missing}). "
                        "Refusing to substitute hardcoded student data."
                    ),
                    "ocr_mode": (camera_output or {}).get("ocr_mode"),
                }
            traced = {k: fields[k] for k in REQUIRED_STUDENT_FIELDS}
            extra = {k: v for k, v in fields.items() if k not in traced}
            traced.update(extra)
            out_payload = {
                **base_payload,
                "fields": traced,
                "source_task_id": task_id,
            }
            if camera_output:
                out_payload["ocr_mode"] = camera_output.get("ocr_mode")
                out_payload["ocr_engine"] = camera_output.get("ocr_engine")
            return out_payload

        if agent == "laptop":
            if action == "read_file":
                raw_fp = base_payload.get("file_path") or base_payload.get("path") or ""
                if (not raw_fp or ("{{" in str(raw_fp) and "}}" in str(raw_fp))) and laptop_file_path:
                    base_payload["file_path"] = laptop_file_path
                elif raw_fp and "{{" in str(raw_fp) and "}}" in str(raw_fp):
                    base_payload.pop("file_path", None)
                    base_payload.pop("path", None)
            if fields:
                base_payload.setdefault("extracted_fields", dict(fields))
            if action == "search_web" and not base_payload.get("query"):
                query = (
                    fields.get("college")
                    or fields.get("name")
                    or (task or {}).get("user_request")
                    or ""
                ).strip()
                if query:
                    base_payload["query"] = query

        return base_payload

    def _combine_results(self, task_id: str, subtasks: dict) -> dict:
        task = task_service.get_task(task_id)
        summary = {s["agent"] + ":" + s["action"]: s["output"] for s in task["subtasks"]}
        agents_executed: list[str] = []
        extracted = {}
        file_path = None
        for s in task["subtasks"]:
            if s["agent"] not in agents_executed:
                agents_executed.append(s["agent"])
            out = s.get("output") or {}
            if s["agent"] == "camera" and out and not extracted:
                extracted = out.get("fields") or {}
            if s["agent"] == "laptop" and out:
                if out.get("file_path") and file_path is None:
                    file_path = out["file_path"]
                if not extracted and isinstance(out.get("fields"), dict):
                    extracted = out["fields"]
        combined = {
            "summary": summary,
            "agents_executed": agents_executed,
            "subtask_count": len(subtasks),
            "extracted_fields": extracted,
        }
        if file_path:
            combined["file_path"] = file_path
        return combined
