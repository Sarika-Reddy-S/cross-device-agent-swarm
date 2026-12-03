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
GET  /system/status              — MQTT, AI provider, DB status
GET  /agents                     — registered agent list
GET  /tasks                      — all tasks (summary)
POST /tasks                      — submit new task {"request": "..."}
GET  /tasks/{id}                 — task detail + subtasks
GET  /tasks/{id}/events          — event log for a task
POST /tasks/{id}/cancel          — cancel a running task
GET  /logs                       — global event log
WS   /ws/tasks/{id}             — live WebSocket event stream
```

---

## Demo Task (curl)

```bash
curl -X POST http://localhost:8000/tasks \
  -H "Content-Type: application/json" \
  -d "{\"request\": \"Capture the student document, extract the student name, roll number, college and branch, then enter the information into the mobile student registration form and verify the submission.\"}"
```

---

## Environment Variables (`.env`)

| Variable | Default | Purpose |
|----------|---------|---------|
| `DEMO_MODE` | `true` | Use mock OCR/vision/mobile |
| `DATABASE_URL` | `sqlite:///./agent_swarm.db` | Database file |
| `MQTT_HOST` | `localhost` | Mosquitto broker host |
| `MQTT_PORT` | `1883` | Mosquitto broker port |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama LLM endpoint |
| `CAMERA_INDEX` | `0` | Webcam device index |
| `MAX_TASK_RETRIES` | `3` | Max subtask retries |
