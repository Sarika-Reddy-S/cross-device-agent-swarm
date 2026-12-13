"""Tests for distributed deployment modes, unique worker identities,
strict MQTT configuration, safe instance-specific dispatch, and duplicate protection."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.agents.base_agent import BaseAgent, STATUS_BUSY, STATUS_OFFLINE, STATUS_READY
from app.agents.camera_agent import CameraAgent
from app.agents.laptop_agent import LaptopAgent
from app.agents.master_agent import MasterAgent, PendingExecution
from app.agents.mobile_agent import MobileAgent
from app.agents.standalone import resolve_worker_config
from app.communication import topics
from app.communication.message_schema import ResultMessage, TaskMessage
from app.communication.mqtt_client import InProcessBus, MQTTBus
from app.config import Settings
from app.database import init_db
from app.services import agent_service, task_service


@pytest.fixture(autouse=True)
def _reset_bus():
    InProcessBus._instance = None
    yield
    InProcessBus._instance = None


# ── 1 & 2. Deployment modes (combined vs master_only) ────────────────────────

def test_combined_mode_starts_three_default_agents(monkeypatch):
    from app import main as main_mod

    monkeypatch.setattr(main_mod.settings, "deployment_mode", "combined")
    monkeypatch.setattr(main_mod.settings, "mqtt_strict", False)

    with TestClient(main_mod.app, raise_server_exceptions=True) as client:
        assert main_mod.app_state["deployment_mode"] == "combined"
        local_agents = main_mod.app_state["agents"]
        assert [(a.agent_type, a.agent_id) for a in local_agents] == [
            ("camera", "camera-01"),
            ("laptop", "laptop-01"),
            ("mobile", "mobile-01"),
        ]
        status = client.get("/system/status").json()
        assert status["deployment_mode"] == "combined"


def test_master_only_mode_starts_without_local_workers_and_serves_remote_worker(monkeypatch):
    from app import main as main_mod

    monkeypatch.setattr(main_mod.settings, "deployment_mode", "master_only")
    monkeypatch.setattr(main_mod.settings, "mqtt_strict", False)

    with TestClient(main_mod.app, raise_server_exceptions=True) as client:
        assert main_mod.app_state["deployment_mode"] == "master_only"
        assert main_mod.app_state["master_agent"] is not None
        assert main_mod.app_state["agents"] == []

        status = client.get("/system/status").json()
        assert status["deployment_mode"] == "master_only"



@pytest.mark.asyncio
async def test_master_only_dispatches_to_remote_standalone_worker_over_bus():
    """Master with zero local workers dispatches to an independently started remote worker."""
    init_db()

    master_bus = MQTTBus(client_id="master-remote-test")
    worker_bus = MQTTBus(client_id="swarm-laptop-remote")

    await master_bus.connect()
    await worker_bus.connect()

    master = MasterAgent(master_bus)
    remote_laptop = LaptopAgent(worker_bus, agent_id="laptop-remote-01")

    await master.start()
    await remote_laptop.start()

    try:
        # Wait until the master receives the remote worker's READY status.
        deadline = asyncio.get_running_loop().time() + 5

        while asyncio.get_running_loop().time() < deadline:
            status = master._effective_instances("laptop").get(
                "laptop-remote-01"
            )
            if status == STATUS_READY:
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError(
                "Master did not receive READY status from laptop-remote-01"
            )

        # Track whether the remote worker actually executes the browser action.
        browser_execute = AsyncMock(
            return_value={
                "status": "completed",
                "title": "Search",
                "url": "https://example.com",
            }
        )

        with patch.object(
            remote_laptop.browser,
            "execute",
            new=browser_execute,
        ):
            result = await master.run_task(
                "Search the website for ABC college."
            )

        print("REMOTE TASK RESULT:", result)
        print("REMOTE BROWSER EXECUTION COUNT:", browser_execute.await_count)

        # Verify task completion.
        assert result["status"] == "COMPLETED"
        assert result["subtasks"][0]["agent"] == "laptop"

        # Verify actual remote worker execution.
        browser_execute.assert_awaited_once()

        # Verify the worker returns to READY after execution.
        assert remote_laptop.status == STATUS_READY
        assert remote_laptop.current_task is None

    finally:
        await remote_laptop.stop()
        await master.stop()
        await worker_bus.disconnect()
        await master_bus.disconnect()

# ── 3 & 4. Unique configurable worker identity & validation ──────────────────

def test_standalone_worker_identity_defaults_and_env_configuration(monkeypatch):
    # Defaults preserve <type>-01 and derive stable swarm-<agent_id> client IDs.
    monkeypatch.delenv("AGENT_ID", raising=False)
    monkeypatch.delenv("MQTT_CLIENT_ID", raising=False)
    monkeypatch.delenv("MQTT_HOST", raising=False)
    monkeypatch.delenv("MQTT_PORT", raising=False)
    monkeypatch.delenv("MQTT_STRICT", raising=False)

    cam_default = resolve_worker_config("camera")
    assert cam_default.agent_id == "camera-01"
    assert cam_default.mqtt_client_id == "swarm-camera-01"
    assert cam_default.mqtt_host == "localhost"
    assert cam_default.mqtt_port == 1883
    assert cam_default.mqtt_strict is False

    # Configured identities for two separate laptop instances.
    monkeypatch.setenv("AGENT_ID", "laptop-01")
    monkeypatch.setenv("MQTT_CLIENT_ID", "swarm-laptop-01")
    monkeypatch.setenv("MQTT_HOST", "broker.lan.local")
    monkeypatch.setenv("MQTT_PORT", "1884")
    monkeypatch.setenv("MQTT_STRICT", "true")
    cfg1 = resolve_worker_config("laptop")

    monkeypatch.setenv("AGENT_ID", "laptop-02")
    monkeypatch.setenv("MQTT_CLIENT_ID", "swarm-laptop-02")
    cfg2 = resolve_worker_config("laptop")

    assert cfg1.agent_id == "laptop-01"
    assert cfg1.mqtt_client_id == "swarm-laptop-01"
    assert cfg1.mqtt_host == "broker.lan.local"
    assert cfg1.mqtt_port == 1884
    assert cfg1.mqtt_strict is True

    assert cfg2.agent_id == "laptop-02"
    assert cfg2.mqtt_client_id == "swarm-laptop-02"
    assert cfg1.agent_id != cfg2.agent_id
    assert cfg1.mqtt_client_id != cfg2.mqtt_client_id


def test_worker_identity_and_settings_validation(monkeypatch):
    with pytest.raises(ValueError):
        Settings(deployment_mode="invalid_mode")
    with pytest.raises(ValueError):
        Settings(mqtt_host="   ")
    with pytest.raises(ValueError):
        Settings(agent_id="bad/id+#")

    s = Settings(deployment_mode="master-only", mqtt_strict="true", mqtt_host="10.0.0.5")
    assert s.deployment_mode == "master_only"
    assert s.mqtt_strict is True
    assert s.mqtt_host == "10.0.0.5"

    monkeypatch.setenv("AGENT_ID", "bad id with spaces")
    with pytest.raises(ValueError):
        resolve_worker_config("laptop")

    monkeypatch.setenv("AGENT_ID", "laptop-03")
    monkeypatch.setenv("MQTT_PORT", "70000")
    with pytest.raises(ValueError):
        resolve_worker_config("laptop")


# ── 5, 6, 10. Instance-specific targeting & rejection of missing target ──────
@pytest.mark.asyncio
async def test_task_addressed_to_laptop_01_is_ignored_by_laptop_02_and_retains_agent_id():
    init_db()
    bus1 = MQTTBus(client_id="swarm-laptop-01")
    bus2 = MQTTBus(client_id="swarm-laptop-02")
    await bus1.connect()
    await bus2.connect()

    laptop1 = LaptopAgent(bus1, agent_id="laptop-01")
    laptop2 = LaptopAgent(bus2, agent_id="laptop-02")

    seen_statuses: list[dict] = []
    seen_results: list[dict] = []
    result_received = asyncio.Event()

    async def on_status(_t, payload):
        seen_statuses.append(payload)

    async def on_result(_t, payload):
        seen_results.append(payload)
        result_received.set()

    await bus1.subscribe(topics.status_topic("laptop"), on_status)
    await bus1.subscribe(topics.RESULT_TOPICS["laptop"], on_result)

    await laptop1.start()
    await laptop2.start()

    try:
        exec1 = AsyncMock(
            return_value={"status": "completed", "url": "https://example.com"}
        )
        exec2 = AsyncMock(
            return_value={"status": "completed", "url": "https://example.com"}
        )

        laptop1.execute_action = exec1
        laptop2.execute_action = exec2

        msg = TaskMessage(
            task_id="t-target-1",
            subtask_id="s-target-1",
            source_agent="master",
            target_agent="laptop",
            target_agent_id="laptop-01",
            action="open_url",
            payload={"url": "https://example.com"},
        )

        await bus1.publish(
            topics.TASK_TOPICS["laptop"],
            msg.model_dump(),
        )

        # Wait until the worker publishes its result over MQTT.
        await asyncio.wait_for(result_received.wait(), timeout=5)

        # Only laptop-01 should execute the task.
        assert exec1.await_count == 1
        assert exec2.await_count == 0

        # Verify the result belongs to laptop-01.
        assert len(seen_results) == 1
        assert seen_results[0]["subtask_id"] == "s-target-1"
        assert seen_results[0]["agent_id"] == "laptop-01"
        assert seen_results[0]["status"] == "completed"

        # Both workers should remain ready after processing.
        assert laptop1.status == STATUS_READY
        assert laptop2.status == STATUS_READY
        assert laptop1.current_task is None
        assert laptop2.current_task is None

        # Verify both worker identities were reported.
        status_ids = {s["agent_id"] for s in seen_statuses}
        assert {"laptop-01", "laptop-02"}.issubset(status_ids)

        # Verify the registry tracks both worker instances separately.
        agent_service.upsert_status(
            next(s for s in seen_statuses if s["agent_id"] == "laptop-01")
        )
        agent_service.upsert_status(
            next(s for s in seen_statuses if s["agent_id"] == "laptop-02")
        )

        reg_ids = {a["id"] for a in agent_service.list_agents()}
        assert {"laptop-01", "laptop-02"}.issubset(reg_ids)

    finally:
        await laptop2.stop()
        await laptop1.stop()
        await bus2.disconnect()
        await bus1.disconnect()

@pytest.mark.asyncio
async def test_task_without_target_agent_id_is_rejected_by_all_workers():
    bus = MQTTBus(client_id="test-missing-target")
    await bus.connect()
    laptop1 = LaptopAgent(bus, agent_id="laptop-01")
    laptop2 = LaptopAgent(bus, agent_id="laptop-02")
    await laptop1.start()
    await laptop2.start()

    results: list[dict] = []

    async def on_result(_t, payload):
        results.append(payload)

    await bus.subscribe(topics.RESULT_TOPICS["laptop"], on_result)

    try:
        exec1 = AsyncMock(return_value={"status": "completed"})
        exec2 = AsyncMock(return_value={"status": "completed"})
        laptop1.execute_action = exec1  # type: ignore[method-assign]
        laptop2.execute_action = exec2  # type: ignore[method-assign]

        for bad_target in (None, "", "   "):
            msg = TaskMessage(
                task_id="t-no-target",
                subtask_id="s-no-target",
                source_agent="master",
                target_agent="laptop",
                target_agent_id=bad_target,
                action="open_url",
                payload={"url": "https://example.com"},
            )
            await bus.publish(topics.TASK_TOPICS["laptop"], msg.model_dump())

        assert exec1.await_count == 0
        assert exec2.await_count == 0
        assert results == []
        assert laptop1.status == STATUS_READY
        assert laptop2.status == STATUS_READY
    finally:
        await laptop2.stop()
        await laptop1.stop()
        await bus.disconnect()


# ── 7 & 8. Master safe dispatch & BUSY worker policy ─────────────────────────

@pytest.mark.asyncio
async def test_master_does_not_dispatch_when_no_eligible_worker_or_only_busy():
    init_db()
    bus = MQTTBus(client_id="master-no-worker")
    await bus.connect()
    master = MasterAgent(bus)
    await master.start()

    published_tasks: list[dict] = []

    async def spy_publish(topic, payload):
        if topic in topics.TASK_TOPICS.values():
            published_tasks.append({"topic": topic, "payload": payload})
        return await orig_publish(topic, payload)

    orig_publish = bus.publish

    try:
        # Case A: No camera workers at all
        with patch.object(bus, "publish", side_effect=spy_publish):
            res_none = await master.run_task("Capture the document.")
        assert res_none["status"] == "FAILED"
        assert "unavailable" in (res_none.get("error") or "").lower()
        assert published_tasks == []

        # Case B: Only camera worker is BUSY -> must NOT be selected or dispatched to
        master._agent_statuses = {"camera": {"camera-01": STATUS_BUSY}}
        master._agent_last_seen = {"camera": {"camera-01": 1e12}}
        assert master._select_agent_instance("camera") is None

        with patch.object(bus, "publish", side_effect=spy_publish):
            res_busy = await master.run_task("Capture the document.")
        assert res_busy["status"] == "FAILED"
        assert "BUSY" in (res_busy.get("error") or "")
        assert published_tasks == []

        # Case C: Direct _run_subtask guard when worker disappears mid-task
        master._agent_statuses = {"camera": {"camera-01": STATUS_OFFLINE}}
        master._running = False  # bypass pre-check to test _run_subtask directly
        with patch.object(bus, "publish", side_effect=spy_publish):
            res_mid = await master.run_task("Capture the document.")
        assert res_mid["status"] == "FAILED"
        assert published_tasks == []
    finally:
        await master.stop()
        await bus.disconnect()


# ── 9. Duplicate execution protection, reconnect, bounding, cancellation ──────

@pytest.mark.asyncio
async def test_duplicate_task_delivery_does_not_execute_twice_including_inflight_and_reconnect():
    class _SlowAgent(BaseAgent):
        agent_type = "laptop"
        capabilities = ["open_url"]

        def __init__(self, bus, agent_id):
            super().__init__(
                bus,
                agent_id=agent_id,
                dedup_max_entries=3,
                dedup_ttl_seconds=60.0,
            )
            self.calls: list[dict] = []
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def execute_action(self, action: str, payload: dict) -> dict:
            self.calls.append({"action": action, "payload": payload})
            self.started.set()
            await self.release.wait()
            return {"status": "completed"}

    bus = MQTTBus(client_id="test-dedup")
    await bus.connect()

    agent = _SlowAgent(bus, agent_id="laptop-01")
    await agent.start()

    results: list[dict] = []

    other_failed_result = asyncio.Event()
    dup_result_received = asyncio.Event()

    async def on_result(_t, msg):
        results.append(msg)

        if msg.get("task_id") == "t-dup":
            dup_result_received.set()

        if (
            msg.get("task_id") == "t-other"
            and msg.get("status") == "failed"
        ):
            other_failed_result.set()

    await bus.subscribe(topics.RESULT_TOPICS["laptop"], on_result)

    try:
        task_payload = TaskMessage(
            task_id="t-dup",
            subtask_id="s-dup",
            source_agent="master",
            target_agent="laptop",
            target_agent_id="laptop-01",
            action="open_url",
            payload={"url": "https://example.com"},
        ).model_dump()

        # 1. Start original task.
        first = asyncio.create_task(
            agent._on_task(topics.LAPTOP_TASKS, task_payload)
        )

        await asyncio.wait_for(agent.started.wait(), timeout=3.0)

        assert agent.status == STATUS_BUSY
        assert agent.current_task == "t-dup"

        # 2. Deliver duplicate while original is still executing.
        await agent._on_task(
            topics.LAPTOP_TASKS,
            dict(task_payload),
        )

        assert len(agent.calls) == 1
        assert agent.status == STATUS_BUSY
        assert agent.current_task == "t-dup"

        # 3. Deliver a different task while agent is busy.
        other_payload = TaskMessage(
            task_id="t-other",
            subtask_id="s-other",
            source_agent="master",
            target_agent="laptop",
            target_agent_id="laptop-01",
            action="open_url",
            payload={"url": "https://example.com"},
        ).model_dump()

        await agent._on_task(
            topics.LAPTOP_TASKS,
            other_payload,
        )

        assert len(agent.calls) == 1
        assert agent.status == STATUS_BUSY
        assert agent.current_task == "t-dup"

        # Wait for rejected task's failure result.
        await asyncio.wait_for(
            other_failed_result.wait(),
            timeout=3.0,
        )

        assert any(
            r["task_id"] == "t-other" and r["status"] == "failed"
            for r in results
        )

        # 4. Allow original task to finish.
        agent.release.set()

        await asyncio.wait_for(first, timeout=3.0)

        assert agent.status == STATUS_READY
        assert agent.current_task is None
        assert len(agent.calls) == 1

        # IMPORTANT:
        # Wait for MQTT to deliver the ORIGINAL task's result.
        await asyncio.wait_for(
            dup_result_received.wait(),
            timeout=3.0,
        )

        # Exactly one result for the original task.
        assert len([
            r for r in results
            if r["task_id"] == "t-dup"
        ]) == 1

        # 5. Simulate broker reconnect.
        bus.simulate_broker_reconnect()

        # Deliver the same completed task again.
        await agent._on_task(
            topics.LAPTOP_TASKS,
            dict(task_payload),
        )

        assert len(agent.calls) == 1

        assert len([
            r for r in results
            if r["task_id"] == "t-dup"
        ]) == 1

        # 6. Legitimate retry (retry_count=1) is allowed.
        retry_payload = {
            **task_payload,
            "retry_count": 1,
        }

        await agent._on_task(
            topics.LAPTOP_TASKS,
            retry_payload,
        )

        assert len(agent.calls) == 2

        # 7. Verify bounded dedup cache.
        for idx in range(3):
            p = {
                **task_payload,
                "task_id": f"t-bound-{idx}",
                "subtask_id": f"s-bound-{idx}",
            }

            await agent._on_task(
                topics.LAPTOP_TASKS,
                p,
            )

        assert len(agent._recent_tasks) == 3

    finally:
        # Prevent the slow task from remaining blocked.
        agent.release.set()

        await agent.stop()
        await bus.disconnect()

@pytest.mark.asyncio
async def test_duplicate_cache_expires_after_ttl_and_cancellation_preserved():
    class _CancelAgent(BaseAgent):
        agent_type = "laptop"
        capabilities = ["open_url"]

        def __init__(self, bus, agent_id):
            super().__init__(bus, agent_id=agent_id, dedup_max_entries=10, dedup_ttl_seconds=0.05)
            self.calls = 0

        async def execute_action(self, action: str, payload: dict) -> dict:
            self.calls += 1
            if payload.get("sleep"):
                await asyncio.sleep(5)
            return {"status": "completed"}

    bus = MQTTBus(client_id="test-ttl-cancel")
    await bus.connect()
    agent = _CancelAgent(bus, agent_id="laptop-01")
    await agent.start()
    try:
        p1 = TaskMessage(
            task_id="t-ttl",
            subtask_id="s-ttl",
            source_agent="master",
            target_agent="laptop",
            target_agent_id="laptop-01",
            action="open_url",
            payload={},
        ).model_dump()
        await agent._on_task(topics.LAPTOP_TASKS, p1)
        assert agent.calls == 1

        await asyncio.sleep(0.08)
        await agent._on_task(topics.LAPTOP_TASKS, p1)
        assert agent.calls == 2  # expired after TTL

        # Cancellation via stop() cancels running work cleanly.
        p2 = {**p1, "task_id": "t-cancel", "subtask_id": "s-cancel", "payload": {"sleep": True}}
        running = asyncio.create_task(agent._on_task(topics.LAPTOP_TASKS, p2))
        await asyncio.sleep(0.05)
        await agent.stop()
        with pytest.raises(asyncio.CancelledError):
            await running
        assert agent.status == STATUS_OFFLINE
        assert agent.current_task is None
        assert agent._active_task_key is None
    finally:
        await bus.disconnect()


# ── 12. Strict MQTT mode vs fallback demo mode ───────────────────────────────

@pytest.mark.asyncio
async def test_strict_mqtt_fails_clearly_when_broker_unreachable():
    bus = MQTTBus(client_id="strict-test", host="127.0.0.1", port=19998, strict=True)
    with pytest.raises(ConnectionError, match="Strict MQTT mode"):
        await bus.connect()
    assert bus.is_connected() is False
    assert bus.connection_mode() == "disconnected"
    assert bus._fallback is False
    await bus.disconnect()


# ── 13. Strict Result Validation, Retry Dispatch IDs, and Cleanup ────────────

@pytest.mark.asyncio
async def test_master_rejects_results_with_missing_or_mismatched_identity_and_dispatch_id():
    """Master _on_result rejects missing agent_id, wrong agent_id, wrong task_id, and wrong dispatch_id."""
    bus = MQTTBus(client_id="master-strict-result")
    await bus.connect()
    master = MasterAgent(bus)
    try:
        ev = asyncio.Event()
        master._pending["sub-1"] = PendingExecution(
            task_id="task-1",
            subtask_id="sub-1",
            agent_type="laptop",
            agent_id="laptop-01",
            dispatch_id="disp-1",
            event=ev,
        )

        # 1. Missing or empty agent_id -> rejected
        for bad_agent in (None, "", "   "):
            await master._on_result(
                topics.LAPTOP_RESULTS,
                {
                    "task_id": "task-1",
                    "subtask_id": "sub-1",
                    "agent": "laptop",
                    "agent_id": bad_agent,
                    "dispatch_id": "disp-1",
                    "status": "completed",
                    "result": {"ok": True},
                },
            )
            assert not ev.is_set()
            assert "disp-1" not in master._last_result

        # 2. Incorrect agent_id -> rejected
        await master._on_result(
            topics.LAPTOP_RESULTS,
            {
                "task_id": "task-1",
                "subtask_id": "sub-1",
                "agent": "laptop",
                "agent_id": "laptop-02",
                "dispatch_id": "disp-1",
                "status": "completed",
                "result": {"ok": True},
            },
        )
        assert not ev.is_set()

        # 3. Incorrect task_id -> rejected
        await master._on_result(
            topics.LAPTOP_RESULTS,
            {
                "task_id": "task-wrong",
                "subtask_id": "sub-1",
                "agent": "laptop",
                "agent_id": "laptop-01",
                "dispatch_id": "disp-1",
                "status": "completed",
                "result": {"ok": True},
            },
        )
        assert not ev.is_set()

        # 4. Missing or incorrect dispatch_id -> rejected
        for bad_disp in (None, "", "disp-obsolete"):
            await master._on_result(
                topics.LAPTOP_RESULTS,
                {
                    "task_id": "task-1",
                    "subtask_id": "sub-1",
                    "agent": "laptop",
                    "agent_id": "laptop-01",
                    "dispatch_id": bad_disp,
                    "status": "completed",
                    "result": {"ok": True},
                },
            )
            assert not ev.is_set()

        # 5. Exact match -> accepted
        valid = ResultMessage(
            dispatch_id="disp-1",
            task_id="task-1",
            subtask_id="sub-1",
            agent="laptop",
            agent_id="laptop-01",
            status="completed",
            result={"ok": True},
        ).model_dump()
        await master._on_result(topics.LAPTOP_RESULTS, valid)
        assert ev.is_set()
        assert master._last_result["disp-1"]["agent_id"] == "laptop-01"
    finally:
        await master.stop()
        await bus.disconnect()


@pytest.mark.asyncio
async def test_late_result_from_previous_attempt_rejected_and_retry_same_worker_succeeds():
    """Retry generates a new dispatch_id, assigns same worker, and rejects late results from attempt 0."""
    init_db()
    bus = MQTTBus(client_id="master-retry-dispatch-id")
    await bus.connect()
    print("\n========== MQTT TEST DIAGNOSTICS ==========")
    print("Connection mode:", bus.connection_mode())
    print("MQTT connected:", bus.is_connected())
    print("MQTT host:", bus._mqtt_host())
    print("MQTT port:", bus._mqtt_port())
    print("Fallback enabled:", bus._fallback)
    master = MasterAgent(bus)
    laptop = LaptopAgent(bus, agent_id="laptop-01")
    await master.start()
    await laptop.start()

    print("\n========== IMMEDIATE STATUS CHECK ==========")
    print("Laptop local status:", laptop.status)
    print("Master registry immediately:", master._agent_statuses.get("laptop", {}))

    await asyncio.sleep(0.5)

    print("\n========== STATUS CHECK AFTER 500ms ==========")
    print("Master registry after delay:", master._agent_statuses.get("laptop", {}))
    print("Effective laptop instances:", master._effective_instances("laptop"))
    print("\n========== MQTT SUBSCRIPTION DIAGNOSTICS ==========")
    print("Registered handler topics:", list(bus._handlers.keys()))
    print("Broker subscriptions:", bus._broker_subs)
    print("MQTT loop started:", bus._loop_started)
    print("Async event loop captured:", bus._loop is not None)
    print("Master laptop status registry:", master._agent_statuses.get("laptop", {}))
    print("\n========== AGENT STARTUP DIAGNOSTICS ==========")
    print("Master status:", master.status)
    print("Laptop status:", laptop.status)
    print("Master agent statuses:", master._current_agent_statuses())
    print("Effective laptop instances:", master._effective_instances("laptop"))
    published_dispatches: list[dict] = []
    orig_publish = bus.publish

    async def spy_publish(topic, payload):
        if topic == topics.LAPTOP_TASKS:
            published_dispatches.append(dict(payload))
            if len(published_dispatches) == 1:
                # Simulate attempt 0 timing out (do not deliver to worker yet).
                return None
            if len(published_dispatches) == 2:
                # Inject a late result from attempt 0 (same worker laptop-01!) while attempt 1 is pending.
                attempt0 = published_dispatches[0]
                await orig_publish(
                    topics.LAPTOP_RESULTS,
                    ResultMessage(
                        dispatch_id=attempt0["dispatch_id"],
                        task_id=attempt0["task_id"],
                        subtask_id=attempt0["subtask_id"],
                        agent="laptop",
                        agent_id="laptop-01",
                        status="completed",
                        result={"status": "completed", "stale": True},
                    ).model_dump(),
                )
        return await orig_publish(topic, payload)

    async def fast_wait_for(coro, timeout):
        if len(published_dispatches) == 1:
            coro.close()
            raise asyncio.TimeoutError()
        return await orig_wait_for(coro, timeout)

    orig_wait_for = asyncio.wait_for

    try:
        with patch.object(bus, "publish", side_effect=spy_publish), \
             patch("app.agents.master_agent.asyncio.wait_for", side_effect=fast_wait_for), \
             patch("app.agents.master_agent.RETRY_BACKOFF", [0, 0, 0]), \
             patch.object(
                 laptop.browser,
                 "execute",
                 new=AsyncMock(return_value={"status": "completed", "title": "Fresh", "url": "https://example.com"}),
             ):
            res = await master.run_task("Open https://example.com in browser.")
            print("\n========== TASK FAILURE DETAILS ==========")
            print("Task status:", res.get("status"))
            print("Task error:", res.get("error"))
            print("Subtasks:", res.get("subtasks"))
            print("Published dispatch count:", len(published_dispatches))
        assert res["status"] == "COMPLETED"
        assert len(published_dispatches) == 2
        assert published_dispatches[0]["target_agent_id"] == "laptop-01"
        assert published_dispatches[1]["target_agent_id"] == "laptop-01"
        assert published_dispatches[0]["dispatch_id"] != published_dispatches[1]["dispatch_id"]
        assert res["subtasks"][0]["output"].get("stale") is None
        assert res["subtasks"][0]["output"]["title"] == "Fresh"
        assert master._pending == {}
        assert master._reserved_instances == {}
        assert master._last_result == {}
        assert master._pending_by_task == {}
    finally:
        await laptop.stop()
        await master.stop()
        await bus.disconnect()



@pytest.mark.asyncio
async def test_reservation_and_pending_cleanup_on_timeout_failure_publish_error_and_cancellation():
    """Verify no stale pending entries, reservations, or results remain after failures and cancellation."""
    init_db()

    bus = MQTTBus(client_id="master-cleanup-audit")
    await bus.connect()

    master = MasterAgent(bus)
    await master.start()

    try:
        # 1. Timeout exhaustion leaves zero pending entries or reservations.
        master._agent_statuses = {
            "camera": {"camera-01": STATUS_READY}
        }
        master._agent_last_seen = {
            "camera": {"camera-01": 1e12}
        }

        async def fast_timeout(coro, timeout):
            coro.close()
            raise asyncio.TimeoutError()

        with patch("app.agents.master_agent.settings") as ms, \
             patch(
                 "app.agents.master_agent.asyncio.wait_for",
                 side_effect=fast_timeout
             ):
            ms.max_task_retries = 0
            ms.demo_mode = True

            res_timeout = await master.run_task(
                "Capture the document."
            )

        assert res_timeout["status"] == "FAILED"
        assert master._pending == {}
        assert master._reserved_instances == {}
        assert master._last_result == {}
        assert master._pending_by_task == {}

        # Start the camera worker.
        cam = CameraAgent(bus, agent_id="camera-01")
        await cam.start()

        async def wait_for_camera_ready():
            """Wait until the master receives the camera worker's READY status."""
            deadline = asyncio.get_running_loop().time() + 5

            while asyncio.get_running_loop().time() < deadline:
                instances = master._effective_instances("camera")

                if instances.get("camera-01") == STATUS_READY:
                    return

                await asyncio.sleep(0.05)

            raise AssertionError(
                "Master did not receive camera-01 READY status. "
                f"Current statuses: {master._agent_statuses}"
            )

        try:
            # Wait for the real worker status to reach the master.
            await wait_for_camera_ready()

            # 2. Worker-reported failure cleans pending entries and reservations.
            with patch("app.agents.master_agent.settings") as ms, \
                 patch.object(
                     cam,
                     "execute_action",
                     side_effect=RuntimeError(
                         "refusing demo hardware error"
                     )
                 ):
                ms.max_task_retries = 0
                ms.demo_mode = True

                res_fail = await master.run_task(
                    "Capture the document."
                )

            assert res_fail["status"] == "FAILED"
            assert master._pending == {}
            assert master._reserved_instances == {}
            assert master._last_result == {}
            assert master._pending_by_task == {}

            # Wait for the worker's READY status after the failure.
            await wait_for_camera_ready()

            # 3. MQTT publish exception cleans pending entries and reservations.
            orig_pub = bus.publish

            async def boom_publish(topic, payload):
                if topic == topics.CAMERA_TASKS:
                    raise RuntimeError("broker write failed")

                return await orig_pub(topic, payload)

            with patch.object(
                bus,
                "publish",
                side_effect=boom_publish
            ):
                res_pub_err = await master.run_task(
                    "Capture the document."
                )

            assert res_pub_err["status"] == "FAILED"
            assert master._pending == {}
            assert master._reserved_instances == {}
            assert master._last_result == {}
            assert master._pending_by_task == {}

            # Wait for READY before attempting the next dispatch.
            await wait_for_camera_ready()

            # 4. Task cancellation cleans pending entries and reservations.
            started = asyncio.Event()

            async def slow_cam(_action, _payload):
                started.set()
                await asyncio.sleep(5)
                return {}

            with patch.object(
                cam,
                "execute_action",
                side_effect=slow_cam
            ):
                created = master.begin_task(
                    "Capture the document."
                )

                await asyncio.wait_for(
                    started.wait(),
                    timeout=5
                )

                assert master._reserved_instances.get(
                    "camera"
                ) == {"camera-01"}

                cancelled = await master.cancel_task(
                    created["id"]
                )

                assert cancelled is not None
                assert cancelled["status"] == "CANCELLED"

                await asyncio.sleep(0.05)

            assert master._pending == {}
            assert master._reserved_instances == {}
            assert master._last_result == {}
            assert master._pending_by_task == {}

            # 5. Master shutdown while a task is running cleans everything.
            started.clear()

            await wait_for_camera_ready()

            with patch.object(
                cam,
                "execute_action",
                side_effect=slow_cam
            ):
                master.begin_task(
                    "Capture the document."
                )

                await asyncio.wait_for(
                    started.wait(),
                    timeout=5
                )

                assert master._reserved_instances.get(
                    "camera"
                ) == {"camera-01"}

                await master.stop()

            assert master._pending == {}
            assert master._reserved_instances == {}
            assert master._last_result == {}
            assert master._pending_by_task == {}

        finally:
            await cam.stop()

    finally:
        await master.stop()
        await bus.disconnect()
