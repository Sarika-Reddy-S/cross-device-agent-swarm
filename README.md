# Cross-Device Autonomous Agent Swarm

A local multi-agent system that coordinates a **Master Agent**, **Camera Agent**,
**Laptop Agent**, and **Mobile Agent** over real MQTT to carry out natural-
language tasks such as "capture this document and enter its details into an
Android form." Built as a research/student-grade prototype — real MQTT, real
OCR, real browser automation, real ADB path — with clearly-labeled
mock/simulator fallbacks anywhere hardware or a local LLM isn't present.

## Project Overview

You type a request like *"Capture the student document, extract the name,
roll number, college and branch, then enter it into the mobile student
registration form and verify the submission."* The **Master Agent** plans it
into a dependency-ordered graph of subtasks, dispatches each one over MQTT to
the right agent, retries failures with exponential backoff, verifies the
result, and returns a combined answer — all visible live on the dashboard.

## Architecture

```text
                         USER
                           |
                           v
                 +--------------------+
                 |    WEB DASHBOARD   |
                 | React + TypeScript |
                 +---------+----------+
                           |  REST + WebSocket
                           v
                 +--------------------+
                 |    MASTER AGENT    |
                 |      FastAPI       |
                 +---------+----------+
                           |
                    MQTT (Mosquitto)
                           |
          +----------------+----------------+
          |                |                |
          v                v                v
 +----------------+ +---------------+ +---------------+
 | CAMERA AGENT   | | LAPTOP AGENT  | | MOBILE AGENT  |
 | OpenCV + OCR   | | Playwright    | | ADB/Simulator |
 | Vision Provider| | Browser       | | Vision Provider|
 +----------------+ +---------------+ +---------------+
```

```mermaid
sequenceDiagram
    participant U as User
    participant M as Master Agent
    participant C as Camera Agent
    participant Mo as Mobile Agent
    U->>M: POST /tasks {request}
    M->>M: plan_task() -> validated subtask graph
    M->>C: MQTT agent/camera/tasks (capture_and_extract_document)
    C-->>M: MQTT agent/camera/results (fields, confidence)
    M->>Mo: MQTT agent/mobile/tasks (open_student_form)
    Mo-->>M: MQTT agent/mobile/results
    M->>Mo: MQTT agent/mobile/tasks (fill_student_form, fields)
    Mo-->>M: MQTT agent/mobile/results
    M->>Mo: MQTT agent/mobile/tasks (verify_submission)
    Mo-->>M: MQTT agent/mobile/results (verified: true)
    M-->>U: COMPLETED + combined result
```

Every agent only ever talks over MQTT — it can run in the same process as the
API (default, via `main.py`) or as a fully separate process/host (see
`agents/camera/run_standalone.py`, `agents/laptop/...`, `agents/mobile/...`).

## Requirements

- Python 3.11+ (tested on 3.12)
- Node.js 20+ / npm
- An MQTT broker (Mosquitto). Everything also runs with **zero external
  services**: if no broker is reachable, `MQTTBus` transparently falls back
  to an in-process pub/sub bus using the identical publish/subscribe code
  path — the whole demo still works, it's just single-process.
- Optional, for full REAL_MODE: a webcam (OpenCV `VideoCapture`), an
  Android device with USB debugging + `adb`, and [Ollama](https://ollama.com)
  running locally with a vision-capable model (e.g. `llava`) for local
  vision inference. None of these are required — every one has a working
  fallback.
- `tesseract-ocr` binary for real OCR (`sudo apt install tesseract-ocr`) —
  falls back to a deterministic mock extraction if absent.
- Playwright's Chromium binary for real browser automation
  (`playwright install chromium`) — falls back to a clearly-labeled
  `"status": "simulated"` result if the binary can't be downloaded/found,
  rather than pretending to have browsed.
- Docker + Docker Compose (optional, for containerized run).

## Installation

```bash
git clone <this-repo>
cd cross-device-agent-swarm

# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 -m playwright install chromium   # optional, for real browser automation
cp ../.env.example ../.env

# Frontend
cd ../frontend
npm install
```

## Running (local, no Docker)

```bash
# 1. MQTT broker (optional — falls back to in-process bus if skipped)
mosquitto -c mqtt/mosquitto.conf

# 2. Backend (boots DB, MQTT, and all 4 agents in-process)
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 3. Frontend
cd frontend
npm run dev          # http://localhost:5173, dev server
# or, for the production build actually tested during development:
npm run build && npx vite preview --host 0.0.0.0 --port 4173
```

- **Dashboard:** http://localhost:4173 (preview) or http://localhost:5173 (dev)
- **API:** http://localhost:8000 — interactive docs at http://localhost:8000/docs

## Running (Docker Compose)

```bash
docker compose up --build
```

Starts `mqtt` (Mosquitto), `backend` (FastAPI, port 8000), and `frontend`
(port 4173). **Note:** this repo was built and tested in a network-restricted
sandbox with no Docker daemon available, so `docker-compose.yml` and both
Dockerfiles are written and YAML-validated but **not** run end-to-end here —
validate on your machine before relying on it. Camera/webcam and `adb`/USB
access require host devices, which containers don't see by default; run the
backend on the host (not in Docker) if you need real webcam or real Android
device access, or add the appropriate `devices:`/USB passthrough.

## Demo Mode (default, zero hardware required)

`DEMO_MODE=true` in `.env` (the default). With no webcam, no Android device,
and no Ollama running, the system still runs the complete pipeline for real:

- **Camera:** uses a bundled synthetic sample document
  (`demo/sample_documents/student_document.png`) and runs **real Tesseract
  OCR** against it (not a canned OCR result) — falls back to a fixed mock
  transcript only if the `tesseract` binary itself is missing.
- **Vision:** `MockVisionProvider` — dashboard shows `AI Provider: Mock,
  Reason: local model unavailable`, never silently pretends to be real.
- **Mobile:** the full `MobileSimulator` state machine (home → app → form →
  success), rendered on the dashboard as a clearly-labeled simulated device.
- **Laptop:** real Playwright code path; if the Chromium binary can't be
  reached, returns `{"status": "simulated", "reason": "..."}` explicitly —
  it never claims to have actually browsed.

The dashboard shows a **DEMO MODE** banner whenever `demo_mode` is true.

## Real Hardware Mode

Set `DEMO_MODE=false` in `.env`, then:

- **Webcam:** set `CAMERA_INDEX` to your device index; `CameraAgent` will
  capture real frames via OpenCV instead of the sample image.
- **Android device:** connect over USB with debugging enabled; `adb devices`
  must list it. `MobileAgent`/`AndroidAutomation` auto-detects a real device
  and switches off the simulator automatically.
- **Ollama:** run `ollama serve` and `ollama pull llava` (or your vision
  model of choice), set `OLLAMA_VISION_MODEL`; `LLMProvider`/`VisionProvider`
  will detect it's reachable and switch off the mock automatically.
- **Browser:** run `python -m playwright install chromium` where network
  access allows it.

No task-protocol changes are needed switching modes — the Master Agent and
MQTT contract are identical; only the concrete provider/automation
implementation underneath changes.

## API Documentation

Full interactive docs: `GET /docs` (Swagger UI) once the backend is running.

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness check |
| GET | `/system/status` | MQTT/AI/vision/DB status + performance metrics |
| GET | `/agents` | Agent registry (status, capabilities, last seen) |
| GET | `/agents/{agent_id}` | Single agent |
| POST | `/tasks` | `{"request": "..."}` → plans, executes, returns the completed task |
| GET | `/tasks` | List tasks |
| GET | `/tasks/{task_id}` | Task + subtasks + result |
| POST | `/tasks/{task_id}/cancel` | Cancel a task |
| POST | `/tasks/{task_id}/retry` | Re-run the same request |
| GET | `/tasks/{task_id}/events` | Event log for a task |
| GET | `/tasks/{task_id}/subtasks` | Subtasks only |
| POST | `/camera/capture` | Direct camera-agent call (bypasses Master) |
| POST | `/camera/process` | Upload an image directly for OCR/extraction |
| GET | `/mobile/devices` | `adb devices` result / simulator mode flag |
| POST | `/mobile/connect` | Attempt device connection |
| GET | `/mobile/simulator/state` | Current simulated Android screen/state |
| GET | `/laptop/status` | Whether Playwright is installed |
| GET | `/logs` | Recent structured log/event entries |
| WS | `/ws/tasks/{task_id}` | Live event stream for one task |

## MQTT Topics

```text
agent/master/tasks      agent/master/results
agent/camera/tasks      agent/camera/results
agent/laptop/tasks      agent/laptop/results
agent/mobile/tasks      agent/mobile/results
agent/+/status          (StatusMessage, published every 10s per agent)
```

All messages are structured JSON (`TaskMessage` / `ResultMessage` /
`StatusMessage` in `backend/app/communication/message_schema.py`) with a
unique `message_id`, a correlating `task_id`/`subtask_id`, `timestamp`,
`status`, `error`, and `retry_count`.

## Testing

```bash
cd backend
pytest tests/ -v
```

**Actual result from this build (24/24 passing):**

```text
tests/e2e/test_full_workflow.py::test_document_to_mobile_form_full_acceptance_scenario PASSED
tests/e2e/test_full_workflow.py::test_document_only_workflow PASSED
tests/e2e/test_full_workflow.py::test_document_to_website_workflow PASSED
tests/integration/test_agent_mqtt.py::test_master_to_camera_over_mqtt PASSED
tests/integration/test_agent_mqtt.py::test_master_to_laptop_over_mqtt PASSED
tests/integration/test_agent_mqtt.py::test_master_to_mobile_over_mqtt PASSED
tests/unit/test_agent_registry.py (1 test) PASSED
tests/unit/test_message_schema.py (3 tests) PASSED
tests/unit/test_ocr_and_parser.py (2 tests) PASSED
tests/unit/test_task_planner.py (7 tests) PASSED
tests/unit/test_verification_logic.py (5 tests) PASSED
======================= 24 passed in ~6s =======================
```

The e2e tests run the exact final-acceptance-test scenario from spec §38,
fully without physical hardware, over the same `MQTTBus` code path used
against a real broker. Integration tests were additionally run manually
against a **real Mosquitto broker** (not just the fallback bus) via the live
`POST /tasks` endpoint — see Test Results below.

Known cosmetic-only warnings on teardown: pending `_status_loop()` asyncio
tasks and a `RuntimeError: Event loop is closed` from paho's background
thread after the test event loop closes. These don't affect assertions or
pass/fail status; a production hardening pass would add explicit
`agent.stop()`/task-cancellation on shutdown.

## Troubleshooting

| Symptom | Cause / Fix |
|---|---|
| `system/status` shows `mqtt.mode: fallback-inprocess` | No Mosquitto broker reachable at `MQTT_HOST:MQTT_PORT`; system still works single-process. Start `mosquitto -c mqtt/mosquitto.conf` for real cross-process MQTT. |
| Camera agent returns `"source": "sample"` instead of `"webcam"` | No webcam at `CAMERA_INDEX`, or `DEMO_MODE=true`. Set `DEMO_MODE=false` and a valid index. |
| Laptop agent returns `"status": "simulated"` | Playwright's Chromium binary isn't installed/reachable. Run `python -m playwright install chromium` with unrestricted network access. |
| Mobile agent always simulated | No device listed by `adb devices`. Enable USB debugging and authorize the host. |
| `ai_provider`/`vision_provider` show `mock` | Ollama isn't reachable at `OLLAMA_BASE_URL`, or `DEMO_MODE=true`. Run `ollama serve` and set `DEMO_MODE=false`. |
| Tests fail with a DB lock / stale rows | Delete `backend/test_agent_swarm.db` and re-run; tests use an isolated SQLite file (`conftest.py`) separate from the dev server's `agent_swarm.db`. |

## Rules Followed

No task-specific logic is hardcoded into the Master Agent (it only executes
the validated, agent-agnostic subtask graph produced by the planner);
actions are restricted to an allowlist in `planner/action_planner.py`
(no arbitrary shell execution from a plan); browser automation is restricted
to a domain allowlist in `automation/browser.py`; every task/subtask has a
unique id; every agent status-reports every 10s; every action produces a
structured result; every failure is logged to the `events` table and
dashboard; retries use exponential backoff (1s/2s/4s) capped at
`MAX_TASK_RETRIES`; secrets live only in `.env` (never committed — see
`.env.example`).

## Known Limitations (honest, not tested-and-passing)

- **Frontend was built and served, and manually verified to load and reach
  the live API** (`/agents`, `/system/status` respond through the browser
  origin), but I did not perform full interactive UI testing of every page
  in this sandbox (no browser automation tool available here). The pages,
  types, and API calls compile and the backend endpoints they call are all
  individually tested and passing.
- **Docker Compose was YAML-validated but not run** — no Docker daemon in
  this sandbox. Backend and frontend were run and tested directly instead.
- **Playwright real browser automation** could not be exercised end-to-end
  here because Chromium's binary download is blocked by this sandbox's
  network egress allowlist. The code path is real Playwright automation
  with DOM screenshots/selectors; it falls back to a labeled `"simulated"`
  result rather than crashing or lying about success. It should work with
  a real browser wherever `playwright install chromium` can reach its CDN.
- **Real webcam / real Android device / real Ollama** were not available in
  this sandbox, so those specific hardware paths are implemented but
  untested against real hardware — only their simulator/mock counterparts
  were exercised.
- **PaddleOCR** was not installed (Tesseract was used instead, per the "OCR
  using PaddleOCR **or** Tesseract" spec wording) — Tesseract was already
  present and gave clean real OCR results on the sample document.
- The rule-based `task_decomposer.py` is intentionally simple (keyword +
  word-boundary matching, not an LLM) since it's the always-available
  `MockProvider` path; `LLMProvider`/`OllamaProvider` is wired up and ready
  to refine plans once a local model is reachable, but that refinement
  step isn't implemented — today Ollama is only used for vision, not
  planning.
