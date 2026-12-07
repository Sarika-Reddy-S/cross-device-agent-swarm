# Cross-Device Autonomous Agent Swarm — Run Instructions

## Quick Start (one command)

```bat
start.bat
```

Opens backend and frontend in separate windows automatically.

---

## Normal Startup (manual)

**Backend:**
```bat
cd backend
..\\.venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**Frontend:**
```bat
cd frontend
npm run dev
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
| `DEMO_MODE` | `true` | Prefer mock LLM/vision fallbacks when local models/hardware are absent |
| `DATABASE_URL` | `sqlite:///./agent_swarm.db` | Database file (relative SQLite paths resolve under `backend/`) |
| `MQTT_HOST` | `localhost` | Mosquitto broker host |
| `MQTT_PORT` | `1883` | Mosquitto broker port (1–65535) |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama LLM/vision endpoint |
| `OLLAMA_MODEL` | `qwen2.5` | Ollama text/planning model |
| `OLLAMA_VISION_MODEL` | `llava` | Ollama vision model |
| `CAMERA_INDEX` | `auto` | Webcam device index or `auto` |
| `ADB_PATH` | `` | Optional explicit path to `adb.exe` |
| `BROWSER_HEADLESS` | `true` | Run Playwright Chromium headless |
| `MAX_TASK_RETRIES` | `3` | Max subtask retries |
