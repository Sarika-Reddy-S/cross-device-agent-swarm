# Cross-Device Autonomous Agent Swarm — Run Instructions

## Quick Start (one command)

```bat
start.bat
```

Opens backend and frontend in separate windows automatically.

---

## Normal Startup (Windows PowerShell)

**Backend:**
```powershell
cd D:\cross-device-agent-swarm\backend
..\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```

**Frontend:**
```powershell
cd D:\cross-device-agent-swarm\frontend
npm run dev
```

**Optional — Start Ollama & verify model:**
```powershell
ollama list
# Expected: qwen2.5-coder:1.5b (pull with: ollama pull qwen2.5-coder:1.5b)
```

**Optional — Start Mosquitto MQTT broker:**
```powershell
cd D:\cross-device-agent-swarm
& "C:\Program Files\mosquitto\mosquitto.exe" -c mqtt\mosquitto.conf -v
```

---

## URLs

| Service | URL |
|---------|-----|
| **Frontend Dashboard** | http://localhost:5173 |
| **Backend API** | http://localhost:8000 |
| **API Docs (Swagger)** | http://localhost:8000/docs |
| **Health Check** | http://localhost:8000/health |
| **System Status** | http://localhost:8000/system/status |

---

## Test

```bat
test.bat
```

Or manually:
```bat
cd backend
..\.venv\Scripts\python -m pytest tests/ -v
```

---

## Frontend Build (production)

```bat
cd frontend
npm run build
```

Output in `frontend/dist/`.

---

## Key API Endpoints

```
GET  /health                     — liveness probe
GET  /system/status              — MQTT, AI provider, DB status, metrics + last_ocr
GET  /system/hardware            — live hardware detection snapshot
GET  /agents                     — registered agent list
GET  /tasks                      — all tasks (summary)
POST /tasks                      — submit new task {"request": "..."} (returns task ID immediately)
GET  /tasks/{id}                 — task detail + subtasks
GET  /tasks/{id}/events          — event log for a task
POST /tasks/{id}/cancel          — cancel a running task and its subtasks
POST /tasks/{id}/retry           — re-run a task asynchronously
GET  /logs                       — global event log
WS   /ws/tasks/{id}              — live WebSocket event stream
```

---

## Demo Task (curl)

```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d "{\"request\": \"Capture the student document, extract the student name, roll number, college and branch, then enter the information into the mobile student registration form and verify the submission.\"}"
```

`POST /tasks` returns the new task immediately (`status: "CREATED"`) with its `id`. Poll `GET /tasks/{id}` or connect to `WS /ws/tasks/{id}` for live execution progress.

---

## Environment Variables (`.env`)

`backend/app/config.py` loads the repository-root `.env` automatically regardless of whether Uvicorn is launched from the project root or `backend/`. Environment variables override `.env`.

| Variable | Default | Purpose |
|----------|---------|---------|
| `DEPLOYMENT_MODE` | `combined` | `combined` (Master + 3 local workers) or `master_only` (Master + API only) |
| `DEMO_MODE` | `false` | Set `false` for real Ollama/hardware detection; `true` allows simulated fallbacks |
| `DATABASE_URL` | `sqlite:///./agent_swarm.db` | Database file (relative SQLite paths resolve under `backend/`) |
| `MQTT_HOST` | `localhost` | Mosquitto broker host or LAN IP |
| `MQTT_PORT` | `1883` | Mosquitto broker port (1–65535) |
| `MQTT_STRICT` | `false` | When `true`, fail instead of falling back to `InProcessBus` |
| `AGENT_ID` | `` | Unique worker ID for standalone runners (defaults to `<type>-01`) |
| `MQTT_CLIENT_ID` | `` | Unique MQTT client ID (defaults to `swarm-<AGENT_ID>` for standalone workers, `backend` for FastAPI) |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama LLM/vision endpoint |
| `OLLAMA_MODEL` | `qwen2.5-coder:1.5b` | Ollama text/planning model |
| `OLLAMA_VISION_MODEL` | `llava` | Ollama vision model |
| `CAMERA_INDEX` | `auto` | Webcam device index or `auto` |
| `ANDROID_DEVICE_ID` | `` | Required target serial when multiple Android devices are connected |
| `ADB_PATH` | `` | Optional explicit path to `adb.exe` |
| `TESSERACT_PATH` | `` | Optional explicit path to `tesseract.exe` |
| `BROWSER_HEADLESS` | `true` | Run Playwright Chromium headless |
| `MAX_TASK_RETRIES` | `3` | Max subtask retries |

---

## Distributed Deployment (Master-only + Standalone Workers)

### MQTT Broker Address by Deployment Location

| Component Location | `MQTT_HOST` | `MQTT_PORT` | Notes |
|---|---|---|---|
| **Backend inside Docker** (`docker-compose.yml`) | `mqtt` | `1883` | Already set in `docker-compose.yml` to reach the `mqtt` service on the Docker network |
| **Worker on the host machine** (same machine as Mosquitto / Docker) | `localhost` (or `127.0.0.1`) | `1883` | Connects through host-published port `1883:1883` |
| **Worker on a separate computer** | `<MASTER_LAN_IP>` | `1883` | Use the LAN IP or hostname of Computer 1 (hosting Mosquitto); allow TCP `1883` in Windows Firewall |

### Windows Firewall & Networking Requirements (Multi-Computer LAN)

1. Mosquitto must listen on all interfaces (`mqtt/mosquitto.conf` already sets `listener 1883 0.0.0.0` and `allow_anonymous true`).
2. On **Computer 1** (hosting Mosquitto + FastAPI Master), allow inbound TCP `1883` (and `8000` if remote dashboards/clients call the API) in Windows Defender Firewall (run PowerShell as Administrator):
   ```powershell
   New-NetFirewallRule -DisplayName "Mosquitto MQTT 1883" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow
   New-NetFirewallRule -DisplayName "Swarm Backend API 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
   ```
3. Note that `.env` defaults `MQTT_HOST=localhost`. Always set `$env:MQTT_HOST="<MASTER_LAN_IP>"` and `$env:MQTT_STRICT="true"` on remote workers so they override `.env` and never silently fall back to `InProcessBus`.

### Reproducible Three-Computer Windows PowerShell Procedure

#### Computer 1 — Mosquitto Broker + Master Agent (`master_only`)

Find Computer 1's LAN IPv4 address (`ipconfig`), then start Mosquitto and the Master-only backend in two PowerShell terminals:

**Terminal 1 (Mosquitto broker):**
```powershell
cd D:\cross-device-agent-swarm
& "C:\Program Files\mosquitto\mosquitto.exe" -c mqtt\mosquitto.conf -v
```
*(Or via Docker Compose for Mosquitto only: `docker compose up mqtt`.)*

**Terminal 2 (Master-only FastAPI + Master Agent):**
```powershell
cd D:\cross-device-agent-swarm\backend
$env:DEPLOYMENT_MODE="master_only"
$env:MQTT_STRICT="true"
$env:MQTT_HOST="localhost"
$env:MQTT_PORT="1883"
$env:MQTT_CLIENT_ID="master-backend"
..\.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```

Verify Computer 1 health:
```powershell
Invoke-RestMethod http://localhost:8000/system/status
```
Confirm `deployment_mode` is `"master_only"`, `mqtt.connected` is `True`, and `mqtt.mode` is `"mosquitto"`.

#### Computer 2 — Standalone Laptop Worker (`laptop-01`)

Replace `<MASTER_LAN_IP>` with Computer 1's LAN IPv4 address:
```powershell
cd D:\cross-device-agent-swarm\backend
$env:AGENT_ID="laptop-01"
$env:MQTT_CLIENT_ID="swarm-laptop-01"
$env:MQTT_HOST="<MASTER_LAN_IP>"
$env:MQTT_PORT="1883"
$env:MQTT_STRICT="true"
..\.venv\Scripts\python.exe ..\agents\laptop\run_standalone.py
```

#### Computer 3 — Standalone Laptop Worker (`laptop-02`)

```powershell
cd D:\cross-device-agent-swarm\backend
$env:AGENT_ID="laptop-02"
$env:MQTT_CLIENT_ID="swarm-laptop-02"
$env:MQTT_HOST="<MASTER_LAN_IP>"
$env:MQTT_PORT="1883"
$env:MQTT_STRICT="true"
..\.venv\Scripts\python.exe ..\agents\laptop\run_standalone.py
```

#### Optional Standalone Camera & Mobile Workers (PowerShell)

**Camera worker (`camera-01`):**
```powershell
cd D:\cross-device-agent-swarm\backend
$env:AGENT_ID="camera-01"
$env:MQTT_CLIENT_ID="swarm-camera-01"
$env:MQTT_HOST="<MASTER_LAN_IP>"
$env:MQTT_PORT="1883"
$env:MQTT_STRICT="true"
..\.venv\Scripts\python.exe ..\agents\camera\run_standalone.py
```

**Mobile worker (`mobile-01`):**
```powershell
cd D:\cross-device-agent-swarm\backend
$env:AGENT_ID="mobile-01"
$env:MQTT_CLIENT_ID="swarm-mobile-01"
$env:MQTT_HOST="<MASTER_LAN_IP>"
$env:MQTT_PORT="1883"
$env:MQTT_STRICT="true"
..\.venv\Scripts\python.exe ..\agents\mobile\run_standalone.py
```

#### Verify Discovery & Dispatch from Computer 1

```powershell
# Confirm both laptop-01 and laptop-02 registered with status READY
Invoke-RestMethod http://localhost:8000/agents

# Dispatch a laptop task through the Master
$body = @{ request = "Find a particular resume in my desktop and return its exact file path." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/tasks -ContentType "application/json" -Body $body
```
