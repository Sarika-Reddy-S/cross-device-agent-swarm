# Cross-Device Autonomous Agent Swarm — Testing Guide

## Test Commands (Windows PowerShell)

```powershell
cd D:\cross-device-agent-swarm\backend
..\.venv\Scripts\python.exe -m pytest -v
```

Or using `test.bat`:
```bat
test.bat
```

Compile check:
```powershell
cd D:\cross-device-agent-swarm\backend
..\.venv\Scripts\python.exe -m compileall -q app tests
```

Frontend checks:
```powershell
cd D:\cross-device-agent-swarm\frontend
npx tsc -b --noEmit
npm run lint
npm run build
```

---

## Test Categories

### Unit Tests (`tests/unit/`)
| File | Tests | What |
|------|-------|------|
| `test_task_planner.py` | 7 | Task decomposition, plan validation, dependency ordering |
| `test_message_schema.py` | 3 | MQTT message creation, serialization, defaults |
| `test_ocr_and_parser.py` | 2 | Document field extraction, missing field handling |
| `test_verification_logic.py` | 5 | Result verification heuristics |
| `test_agent_registry.py` | 1 | Agent upsert and listing |
| `test_hardware_detection.py` | 18 | Camera, Android ADB, Playwright, MQTT detection & fallback |
| `test_phase1_fixes.py` | 17 | Real ADB XML/binary paths, browser actions, desktop path, LLM planner, state guards, config |
| `test_intelligent_agent_selection.py` | 24 | Selective agent dispatch, desktop search, real-hardware guards, offline isolation |
| `test_demo_real_webcam_capture.py` | 7 | DEMO/SIMULATED vs REAL_WEBCAM provenance & anti-spoofing guards |
| `test_audit_repairs.py` | 17 | Ollama model check, prompt sanitization, unique subtask IDs, OCR confidence/errors, desktop file ops, Android multi-device selection, central action registry |

### Integration Tests (`tests/integration/`)
| File | Tests | What |
|------|-------|------|
| `test_agent_mqtt.py` | 3 | Master→Camera/Laptop/Mobile over in-process MQTT |
| `test_api_endpoints.py` | 18 | REST API, immediate `POST /tasks`, WebSocket snapshot, retry, cancellation |
| `test_failure_recovery.py` | 12 | Camera fallback, OCR fallback, MQTT fallback, timeouts, simulator |
| `test_distributed_dispatch.py` | 12 | `combined` vs `master_only`, worker identity, duplicate delivery, stale retry rejection, cleanup |
| `test_real_mosquitto_multiprocess.py` | 2 | Live Mosquitto broker + multi-process Master & standalone workers |
| `test_swarm_coordination.py` | 6 | Multi-instance dispatch, error recovery, heartbeat expiry, hybrid LLM/vision |
| `test_audit_e2e.py` | 7 | Audit Scenarios A–I + `/screenshots/{filename}` path safety |

### E2E Tests (`tests/e2e/`)
| File | Tests | What |
|------|-------|------|
| `test_full_workflow.py` | 3 | Full document→form acceptance scenario + local-server Chromium `search_web` |

---

## Hardware & Environment Notes

| Component | Host Status |
|-----------|-------------|
| Ollama LLM | `qwen2.5-coder:1.5b` live on `http://localhost:11434` (`DEMO_MODE=false`) |
| Ollama Vision | `llava` not installed on host — `MockVisionProvider` fallback reported honestly |
| OCR (`tesseract`) | `tesseract.exe` not installed on host — real OCR mocked in unit tests; real runs fail honestly without fake data when `DEMO_MODE=false` |
| Camera (webcam) | Webcam detected at `index=0` (`480x640`) outside sandbox; sample fallback in sandboxed tests (`DEMO_MODE=true` in `conftest.py`) |
| Mobile (`adb` / phone) | ADB 1.0.41 installed, no physical Android device attached — `MobileSimulator` & mocked-ADB unit tests verified |
| Browser (Playwright) | Chromium verified against `https://example.com` and local E2E HTTP server |
| MQTT (`mosquitto`) | Mosquitto live on `localhost:1883` outside sandbox; `InProcessBus` & spawned Mosquitto multiprocess tests verified |
