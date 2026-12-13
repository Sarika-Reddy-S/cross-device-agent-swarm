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

## Real Hardware & Production Mode (Default `.env`)

`.env` is configured with `DEMO_MODE=false` and `OLLAMA_MODEL=qwen2.5-coder:1.5b`:

- **Ollama LLM Planner:** `OllamaProvider` verifies connectivity (`GET /api/tags`) and checks that `OLLAMA_MODEL` (`qwen2.5-coder:1.5b`) is installed. If Ollama or the model is unavailable, `MockProvider` + deterministic rule-based decomposition (`task_decomposer.py`) act as an explicit fallback (never silently pretending to be Ollama).
- **Webcam & OCR:** `CAMERA_INDEX=auto` probes indexes `0..5`. With `DEMO_MODE=false`, `CameraAgent` captures actual webcam frames, applies OpenCV preprocessing (grayscale, denoise, CLAHE contrast, conditional adaptive thresholding), and runs Tesseract OCR (`TESSERACT_PATH` or `PATH` / standard Windows install locations). Missing webcam or Tesseract fails explicitly without fake demo data.
- **Android device:** Connect over USB with debugging enabled (`adb devices`). When multiple devices are attached, set `ANDROID_DEVICE_ID` (or pass `device_id`) — ambiguous multi-device dispatch is rejected rather than guessing `devices[0]`.
- **Browser:** Playwright Chromium automation with domain allowlist and before/after screenshots (served via `GET /screenshots/{filename}`).

Set `DEMO_MODE=true` in `.env` (or environment) to allow simulated camera/mobile fallbacks when hardware is absent.

## API Documentation

Full interactive docs: `GET /docs` (Swagger UI) once the backend is running.

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness check |
| GET | `/system/status` | MQTT/AI/vision/DB status + performance metrics (`last_ocr`) |
| GET | `/system/hardware` | Live hardware detection snapshot (camera, desktop, mobile, MQTT, master) |
| GET | `/agents` | Agent registry (status, capabilities, last seen, device mode) |
| GET | `/agents/{agent_id}` | Single agent |
| POST | `/tasks` | `{"request": "..."}` → creates task, returns ID immediately, executes asynchronously |
| GET | `/tasks` | List tasks |
| GET | `/tasks/{task_id}` | Task + subtasks + extracted fields + verification + result |
| POST | `/tasks/{task_id}/cancel` | Cancel an active task and its pending/running subtasks |
| POST | `/tasks/{task_id}/retry` | Re-run the same request asynchronously |
| GET | `/tasks/{task_id}/events` | Event log for a task |
| GET | `/tasks/{task_id}/subtasks` | Subtasks only |
| POST | `/camera/capture` | Direct camera-agent call (bypasses Master) |
| POST | `/camera/process` | Upload an image directly for OCR/extraction |
| GET | `/mobile/devices` | `adb devices` result / simulator mode flag |
| POST | `/mobile/connect` | Attempt device connection |
| GET | `/mobile/simulator/state` | Current simulated Android screen/state |
| GET | `/laptop/status` | Whether Playwright is installed |
| GET | `/camera/status` | Cached camera probe mode and index |
| GET | `/screenshots/{filename}` | Serve captured camera/browser/desktop images safely |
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
..\.venv\Scripts\python.exe -m pytest tests/ -v
```

**Verified result (89/89 passing, 0 pending async task warnings):**

- `tests/e2e/test_full_workflow.py` (3 tests) — PASSED
- `tests/integration/test_agent_mqtt.py` (3 tests) — PASSED
- `tests/integration/test_api_endpoints.py` (18 tests) — PASSED
- `tests/integration/test_failure_recovery.py` (12 tests) — PASSED
- `tests/unit/test_agent_registry.py` (1 test) — PASSED
- `tests/unit/test_hardware_detection.py` (18 tests) — PASSED
- `tests/unit/test_message_schema.py` (3 tests) — PASSED
- `tests/unit/test_ocr_and_parser.py` (2 tests) — PASSED
- `tests/unit/test_phase1_fixes.py` (17 tests) — PASSED
- `tests/unit/test_task_planner.py` (7 tests) — PASSED
- `tests/unit/test_verification_logic.py` (5 tests) — PASSED

Frontend verification (`cd frontend`):
- `npx tsc -b --noEmit` — PASSED (0 errors)
- `npm run lint` (`oxlint`) — PASSED (0 warnings, 0 errors)
- `npm run build` (`vite build`) — PASSED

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

## Known Limitations (verified honestly)

- **Docker Compose (`docker-compose.yml` & Dockerfiles)** were updated (fixing the
  `/app/demo` mount and build-time `VITE_API_URL` arg) and validated via YAML
  parsing, but `docker compose up --build` could not be executed in this
  environment (`docker compose` CLI subcommand / daemon unavailable).
- **Physical Android device** was not attached on USB (`adb` 1.0.41 is installed
  at `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe`), so real-device ADB
  execution paths (`screencap`, `uiautomator` XML focus/tap/verify) were
  verified via mocked unit tests while end-to-end flows exercised `MobileSimulator`.
- **Tesseract OCR and Ollama** binaries are not installed on this host, so OCR
  and LLM/vision planning fell back to their deterministic mock/rule-based
  providers during live runs (`plan_task_async` with `OllamaProvider` was
  unit-tested with a mock `LLMProvider`).
- **Playwright real browser automation** was verified against `https://example.com`
  (via `validate_real_hardware.py` outside sandbox) and against a local HTTP
  search page inside `test_document_to_website_workflow`.
- **Interactive browser UI clicking** was not run manually across every tab,
  though `tsc -b`, `oxlint`, `vite build`, backend API/WS endpoints, and CORS
  live server startup/shutdown were all verified.
