# Cross-Device Autonomous Agent Swarm — Testing Guide

## Test Command

```bat
test.bat
```

Or:
```bat
cd backend
..\.venv\Scripts\python -m pytest tests/ -v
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

### Integration Tests (`tests/integration/`)
| File | Tests | What |
|------|-------|------|
| `test_agent_mqtt.py` | 3 | Master→Camera/Laptop/Mobile over in-process MQTT |
| `test_api_endpoints.py` | 15 | Every REST API endpoint (success + error cases) |
| `test_failure_recovery.py` | 12 | Camera fallback, OCR fallback, MQTT fallback, timeouts, simulator |

### E2E Tests (`tests/e2e/`)
| File | Tests | What |
|------|-------|------|
| `test_full_workflow.py` | 3 | Full document→form acceptance scenario |

**Total: 51 tests**

---

## Expected Results

| Category | Tests | Status |
|----------|-------|--------|
| Unit | 18 | ✅ PASS |
| API | 15 | ✅ PASS |
| Integration (MQTT) | 3 | ✅ PASS |
| Failure/Recovery | 12 | ✅ PASS |
| E2E | 3 | ✅ PASS |
| **Total** | **51** | **✅ ALL PASS** |

---

## What Was Tested

- **Master Agent**: task creation, planning, decomposition, dependency ordering, retry logic, timeout, failure, completion
- **Camera Agent**: capture (sample fallback), OCR (mock/tesseract), image preprocessing (empty/invalid/valid bytes), document parsing
- **Laptop Agent**: browser automation (simulated when Playwright binaries absent)
- **Mobile Agent**: full form workflow via simulator (open→fill→submit→verify), back/home navigation, submit failure on missing fields
- **MQTT**: in-process fallback when broker unreachable, publish/subscribe routing, topic matching
- **API**: all REST endpoints, 422 validation errors, 404 not found, malformed JSON
- **Database**: task creation, retrieval, event logging, agent registration
- **E2E**: complete `document → OCR → master → mobile form → verification` workflow

---

## Known Hardware Limitations

| Component | Status |
|-----------|--------|
| OCR (mock) | ✅ DEMO PASS — Tesseract not installed on this machine |
| Camera (sample) | ✅ DEMO PASS — uses bundled sample document image |
| Mobile (simulator) | ✅ DEMO PASS — ADB/Android device not connected |
| Browser (simulated) | ✅ DEMO PASS — Playwright browser binaries not installed |
| MQTT (mosquitto) | ✅ LIVE — Mosquitto broker running on localhost:1883 |
| Ollama LLM | ⚠️ NOT TESTED — `DEMO_MODE=true` bypasses Ollama |
| Physical webcam | ⚠️ NOT TESTED — no webcam index 0 available in this environment |
| Physical Android device | ⚠️ NOT TESTED — no ADB device connected |
