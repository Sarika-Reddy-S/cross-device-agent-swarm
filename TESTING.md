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
| `test_hardware_detection.py` | 18 | Camera, Android ADB, Playwright, MQTT detection & fallback |
| `test_phase1_fixes.py` | 17 | Real ADB XML/binary paths, browser actions, desktop path, LLM planner, state guards, config |

### Integration Tests (`tests/integration/`)
| File | Tests | What |
|------|-------|------|
| `test_agent_mqtt.py` | 3 | Master→Camera/Laptop/Mobile over in-process MQTT |
| `test_api_endpoints.py` | 18 | REST API, immediate `POST /tasks`, WebSocket snapshot, retry, real cancellation |
| `test_failure_recovery.py` | 12 | Camera fallback, OCR fallback, MQTT fallback, timeouts, simulator |

### E2E Tests (`tests/e2e/`)
| File | Tests | What |
|------|-------|------|
| `test_full_workflow.py` | 3 | Full document→form acceptance scenario + local-server Chromium search_web |

**Total: 89 backend tests (plus frontend `tsc -b`, `oxlint`, and `vite build`)**

---

## Verified Results

| Category | Tests | Status |
|----------|-------|--------|
| Unit | 53 | ✅ PASS |
| API & WebSocket | 18 | ✅ PASS |
| Integration (MQTT) | 3 | ✅ PASS |
| Failure/Recovery | 12 | ✅ PASS |
| E2E | 3 | ✅ PASS |
| **Backend Total** | **89** | **✅ ALL PASS (0 pending task warnings)** |
| Frontend (`tsc -b`, `oxlint`, `vite build`) | — | ✅ PASS (0 errors, 0 warnings) |

---

## What Was Tested

- **Master Agent**: async task submission (immediate ID return), LLM + rule-based planning, dependency ordering, cycle rejection, retry logic, timeout, real task cancellation, graceful shutdown & orphan cleanup
- **Camera Agent**: real webcam probe / sample fallback, OCR (mock/tesseract), image preprocessing (empty/invalid/valid bytes), document parsing
- **Laptop Agent**: full Playwright browser action dispatch (`navigate`, `open_url`, `search_web`, `click`, `type`, `select`, `read_page`, `extract_text`, `take_screenshot`, `go_back`), domain allowlist enforcement, cross-platform `DesktopAutomation`
- **Mobile Agent**: full form workflow via simulator (open→fill→submit→verify), real ADB binary-safe screenshot, UIAutomator XML field focus/tap/verify (unit-tested via mocked ADB)
- **MQTT**: in-process fallback when broker unreachable, Mosquitto live broker reachability (`validate_real_hardware.py`), clean disconnect/unsubscribe
- **API & WS**: all REST endpoints, WebSocket snapshot & live events, 422 validation errors, 404 not found, malformed JSON, cancellation guard
- **Frontend**: TypeScript compilation, `oxlint`, production Vite bundle

---

## Hardware & Environment Notes

| Component | Status |
|-----------|--------|
| OCR (`tesseract`) | ⚠️ NOT INSTALLED on host — mock OCR fallback verified |
| Camera (webcam) | ✅ REAL + VERIFIED (`index=0`, `480x640`) via `validate_real_hardware.py`; sample fallback in sandboxed tests |
| Mobile (`adb` / phone) | ⚠️ ADB 1.0.41 installed, no physical Android device attached — `MobileSimulator` & mocked-ADB unit tests verified |
| Browser (Playwright) | ✅ REAL + VERIFIED (Chromium 129) against `example.com` and local E2E HTTP server |
| MQTT (`mosquitto`) | ✅ LIVE on host (`localhost:1883`, verified outside sandbox); in-process fallback verified in sandboxed tests |
| Ollama LLM | ⚠️ NOT INSTALLED on host — LLM planner tested with mock provider; rule-based fallback active |
