"""Real Mosquitto + multi-process integration tests.

Exercises actual TCP communication through a live `mosquitto` broker process
with separate OS processes for the Master-only FastAPI server and two
standalone Laptop workers (`laptop-01` and `laptop-02`).
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.agents.laptop_agent import LaptopAgent
from app.agents.master_agent import MasterAgent
from app.communication import topics
from app.communication.message_schema import ResultMessage, TaskMessage
from app.communication.mqtt_client import MQTTBus
from app.database import init_db

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
LAPTOP_RUNNER = REPO_ROOT / "agents" / "laptop" / "run_standalone.py"


def _find_mosquitto() -> str | None:
    found = shutil.which("mosquitto")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\mosquitto\mosquitto.exe",
        r"C:\Program Files (x86)\mosquitto\mosquitto.exe",
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_tcp(host: str, port: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def _stop_proc(proc: subprocess.Popen | None):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


@pytest.fixture()
def real_mosquitto(tmp_path):
    exe = _find_mosquitto()
    if not exe:
        pytest.skip("mosquitto binary not installed")

    port = _free_port()
    conf = tmp_path / "mosquitto_test.conf"
    conf.write_text(
        f"listener {port} 127.0.0.1\n"
        "allow_anonymous true\n"
        "persistence false\n"
        "log_dest stdout\n",
        encoding="utf-8",
    )
    proc = subprocess.Popen(
        [exe, "-c", str(conf)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        if not _wait_for_tcp("127.0.0.1", port, timeout=10.0):
            out = proc.stdout.read() if proc.stdout else ""
            pytest.fail(f"mosquitto failed to listen on 127.0.0.1:{port}: {out}")
        yield port
    finally:
        _stop_proc(proc)


@pytest.mark.asyncio
async def test_real_mosquitto_master_only_and_two_standalone_laptop_processes(real_mosquitto, tmp_path):
    mosq_port = real_mosquitto
    api_port = _free_port()
    db_file = tmp_path / "master_real_mqtt.db"

    home1 = tmp_path / "home_laptop_01"
    desktop1 = home1 / "Desktop"
    desktop1.mkdir(parents=True)
    (desktop1 / "alpha_doc.txt").write_text("alpha content", encoding="utf-8")

    home2 = tmp_path / "home_laptop_02"
    desktop2 = home2 / "Desktop"
    desktop2.mkdir(parents=True)
    (desktop2 / "beta_doc.txt").write_text("beta content", encoding="utf-8")

    base_env = os.environ.copy()
    base_env.update({
        "MQTT_HOST": "127.0.0.1",
        "MQTT_PORT": str(mosq_port),
        "MQTT_STRICT": "true",
        "DEMO_MODE": "true",
        "PYTHONUNBUFFERED": "1",
    })

    master_env = dict(base_env)
    master_env.update({
        "DEPLOYMENT_MODE": "master_only",
        "MQTT_CLIENT_ID": "master-real-proc",
        "DATABASE_URL": f"sqlite:///{db_file.as_posix()}",
    })

    worker1_env = dict(base_env)
    worker1_env.update({
        "AGENT_ID": "laptop-01",
        "MQTT_CLIENT_ID": "swarm-laptop-01",
        "USERPROFILE": str(home1),
        "HOME": str(home1),
    })

    worker2_env = dict(base_env)
    worker2_env.update({
        "AGENT_ID": "laptop-02",
        "MQTT_CLIENT_ID": "swarm-laptop-02",
        "USERPROFILE": str(home2),
        "HOME": str(home2),
    })

    master_proc = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "app.main:app",
            "--host", "127.0.0.1", "--port", str(api_port),
        ],
        cwd=str(BACKEND_DIR),
        env=master_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    worker1_proc = subprocess.Popen(
        [sys.executable, str(LAPTOP_RUNNER)],
        cwd=str(BACKEND_DIR),
        env=worker1_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    worker2_proc = subprocess.Popen(
        [sys.executable, str(LAPTOP_RUNNER)],
        cwd=str(BACKEND_DIR),
        env=worker2_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    probe_bus = MQTTBus(
        client_id="real-mqtt-probe",
        host="127.0.0.1",
        port=mosq_port,
        strict=True,
    )

    try:
        assert _wait_for_tcp("127.0.0.1", api_port, timeout=15.0), "Master API failed to start"
        assert worker1_proc.poll() is None, "laptop-01 exited early"
        assert worker2_proc.poll() is None, "laptop-02 exited early"

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{api_port}", timeout=10.0) as client:
            status_resp = await client.get("/system/status")
            assert status_resp.status_code == 200
            status_body = status_resp.json()
            assert status_body["deployment_mode"] == "master_only"
            assert status_body["mqtt"]["connected"] is True
            assert status_body["mqtt"]["mode"] == "mosquitto"

            # 1. Start laptop-01 discovery and execute a full REST -> Master -> Mosquitto -> laptop-01 task.
            discovered: dict[str, dict] = {}
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                agents_resp = await client.get("/agents")
                assert agents_resp.status_code == 200
                discovered = {a["id"]: a for a in agents_resp.json()}
                if (
                    discovered.get("laptop-01", {}).get("status") == "READY"
                    and discovered.get("laptop-02", {}).get("status") == "READY"
                ):
                    break
                await asyncio.sleep(0.25)

            assert discovered.get("laptop-01", {}).get("status") == "READY", f"agents={discovered}"
            assert discovered.get("laptop-02", {}).get("status") == "READY", f"agents={discovered}"

            # 2. Verify targeted task delivery over real Mosquitto hits only the addressed worker.
            await probe_bus.connect()
            assert probe_bus.connection_mode() == "mosquitto"
            results_for_probe: list[dict] = []
            got_two = asyncio.Event()

            async def on_laptop_result(_topic, payload):
                if payload.get("task_id") in ("probe-task-2", "probe-task-1"):
                    results_for_probe.append(payload)
                    if len(results_for_probe) >= 2:
                        got_two.set()

            await probe_bus.subscribe(topics.RESULT_TOPICS["laptop"], on_laptop_result)

            msg2 = TaskMessage(
                task_id="probe-task-2",
                subtask_id="probe-sub-2",
                dispatch_id="probe-disp-2",
                source_agent="master",
                target_agent="laptop",
                target_agent_id="laptop-02",
                action="find_file",
                payload={"query": "beta_doc.txt", "scope": "desktop"},
            )
            msg1 = TaskMessage(
                task_id="probe-task-1",
                subtask_id="probe-sub-1",
                dispatch_id="probe-disp-1",
                source_agent="master",
                target_agent="laptop",
                target_agent_id="laptop-01",
                action="find_file",
                payload={"query": "alpha_doc.txt", "scope": "desktop"},
            )
            await probe_bus.publish(topics.LAPTOP_TASKS, msg2.model_dump())
            await probe_bus.publish(topics.LAPTOP_TASKS, msg1.model_dump())
            await asyncio.wait_for(got_two.wait(), timeout=10.0)

            by_task = {r["task_id"]: r for r in results_for_probe}
            assert by_task["probe-task-2"]["agent_id"] == "laptop-02"
            assert by_task["probe-task-2"]["subtask_id"] == "probe-sub-2"
            assert by_task["probe-task-2"]["dispatch_id"] == "probe-disp-2"
            assert by_task["probe-task-2"]["result"]["file_path"].endswith("beta_doc.txt")

            assert by_task["probe-task-1"]["agent_id"] == "laptop-01"
            assert by_task["probe-task-1"]["subtask_id"] == "probe-sub-1"
            assert by_task["probe-task-1"]["dispatch_id"] == "probe-disp-1"
            assert by_task["probe-task-1"]["result"]["file_path"].endswith("alpha_doc.txt")

            # 3. Stop laptop-01 and announce its OFFLINE status so Master routes REST task to laptop-02.
            _stop_proc(worker1_proc)
            await probe_bus.publish(
                topics.status_topic("laptop"),
                {"agent_id": "laptop-01", "agent_type": "laptop", "status": "OFFLINE", "capabilities": []},
            )
            await asyncio.sleep(0.2)

            create_beta = await client.post(
                "/tasks",
                json={"request": "Find beta_doc.txt on my desktop and return its exact file path."},
            )
            assert create_beta.status_code == 200
            task_id = create_beta.json()["id"]

            final_task = None
            t_deadline = time.monotonic() + 15.0
            while time.monotonic() < t_deadline:
                t_resp = await client.get(f"/tasks/{task_id}")
                assert t_resp.status_code == 200
                body = t_resp.json()
                if body["status"] in ("COMPLETED", "FAILED", "CANCELLED"):
                    final_task = body
                    break
                await asyncio.sleep(0.2)
            assert final_task is not None
            assert final_task["status"] == "COMPLETED"
            assert final_task["result"]["file_path"].endswith("beta_doc.txt")
    finally:
        await probe_bus.disconnect()
        _stop_proc(worker2_proc)
        _stop_proc(worker1_proc)
        _stop_proc(master_proc)


@pytest.mark.asyncio
async def test_real_mosquitto_reconnect_dedup_and_stale_retry_rejection(real_mosquitto):
    """Over real Mosquitto: reconnect preserves dedup & subscriptions; stale retry dispatch_id is rejected."""
    init_db()
    mosq_port = real_mosquitto

    master_bus = MQTTBus(client_id="real-master-reconn", host="127.0.0.1", port=mosq_port, strict=True)
    worker_bus = MQTTBus(client_id="real-laptop-01", host="127.0.0.1", port=mosq_port, strict=True)
    rogue_bus = MQTTBus(client_id="real-stale-sender", host="127.0.0.1", port=mosq_port, strict=True)

    await master_bus.connect()
    await worker_bus.connect()
    await rogue_bus.connect()

    assert master_bus.connection_mode() == "mosquitto"
    assert worker_bus.connection_mode() == "mosquitto"

    master = MasterAgent(master_bus)
    laptop = LaptopAgent(worker_bus, agent_id="laptop-01")
    await master.start()
    await laptop.start()

    try:
        # Allow initial Mosquitto status message delivery to reach Master.
        for _ in range(30):
            if master._agent_statuses.get("laptop", {}).get("laptop-01") == "READY":
                break
            await asyncio.sleep(0.1)
        assert master._agent_statuses["laptop"]["laptop-01"] == "READY"

        # 1. Duplicate delivery after worker reconnect over real Mosquitto must not re-execute.
        exec_calls: list[str] = []

        async def tracked_exec(action, payload):
            exec_calls.append(f"{action}:{payload.get('url')}")
            return {"status": "completed", "title": "OK", "url": payload.get("url", "https://example.com")}

        with patch.object(laptop, "execute_action", side_effect=tracked_exec):
            dup_msg = TaskMessage(
                task_id="real-dup-task",
                subtask_id="real-dup-sub",
                dispatch_id="real-dup-disp",
                source_agent="master",
                target_agent="laptop",
                target_agent_id="laptop-01",
                action="open_url",
                payload={"url": "https://example.com"},
            )
            await rogue_bus.publish(topics.LAPTOP_TASKS, dup_msg.model_dump())
            for _ in range(30):
                if len(exec_calls) == 1:
                    break
                await asyncio.sleep(0.1)
            assert len(exec_calls) == 1

            # Disconnect and reconnect worker to real Mosquitto, then replay the same message.
            await worker_bus.disconnect()
            worker_bus = MQTTBus(client_id="real-laptop-01", host="127.0.0.1", port=mosq_port, strict=True)
            await worker_bus.connect()
            laptop.bus = worker_bus
            await worker_bus.subscribe(topics.TASK_TOPICS["laptop"], laptop._on_task)

            await rogue_bus.publish(topics.LAPTOP_TASKS, dup_msg.model_dump())
            await asyncio.sleep(0.4)
            assert len(exec_calls) == 1

        # 2. Timeout + retry over real Mosquitto rejects obsolete attempt dispatch_id.
        dispatched: list[dict] = []
        orig_publish = master_bus.publish

        async def intercept_master_publish(topic, payload):
            if topic == topics.LAPTOP_TASKS:
                dispatched.append(dict(payload))
                if len(dispatched) == 1:
                    return None  # drop attempt 0 on the wire so it times out
                if len(dispatched) == 2:
                    # Send stale result for attempt 0 over real Mosquitto while attempt 1 runs.
                    attempt0 = dispatched[0]
                    await rogue_bus.publish(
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

        orig_wait_for = asyncio.wait_for

        async def fast_timeout_first(coro, timeout):
            if len(dispatched) == 1:
                coro.close()
                raise asyncio.TimeoutError()
            return await orig_wait_for(coro, timeout)

        with patch.object(master_bus, "publish", side_effect=intercept_master_publish), \
             patch("app.agents.master_agent.asyncio.wait_for", side_effect=fast_timeout_first), \
             patch("app.agents.master_agent.RETRY_BACKOFF", [0, 0, 0]), \
             patch.object(
                 laptop.browser,
                 "execute",
                 new=AsyncMock(return_value={"status": "completed", "title": "LiveMQTT", "url": "https://example.com"}),
             ):
            res = await master.run_task("Open https://example.com in browser.")

        assert res["status"] == "COMPLETED"
        assert len(dispatched) == 2
        assert dispatched[0]["dispatch_id"] != dispatched[1]["dispatch_id"]
        assert res["subtasks"][0]["output"].get("stale") is None
        assert res["subtasks"][0]["output"]["title"] == "LiveMQTT"
        assert master._pending == {}
        assert master._reserved_instances == {}
    finally:
        await laptop.stop()
        await master.stop()
        await rogue_bus.disconnect()
        await worker_bus.disconnect()
        await master_bus.disconnect()
