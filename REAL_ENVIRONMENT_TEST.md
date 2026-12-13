# Real Environment Validation Report

## Summary

The Cross-Device Autonomous Agent Swarm was audited, repaired, and validated against both the sandboxed automated test suite and the real Windows host environment:

- **Configuration:** `.env` updated to `DEMO_MODE=false` and `OLLAMA_MODEL=qwen2.5-coder:1.5b`.
- **Ollama LLM Integration:** Live `qwen2.5-coder:1.5b` at `http://localhost:11434` verified end-to-end with FastAPI `MasterAgent`, generating validated plans over live Mosquitto and reporting `planner_provider="ollama"`.
- **MQTT Broker:** Mosquitto live on `localhost:1883` verified outside sandbox, plus multi-process Mosquitto integration tests verified inside pytest.
- **Webcam & Browser:** Real webcam (`index=0`, `480x640`) and Playwright Chromium (`https://example.com`) verified outside sandbox via `scripts/validate_real_hardware.py` and live FastAPI `TestClient`.
- **Honest Failure Handling:** Without `tesseract.exe` installed on the Windows host, real webcam OCR fails explicitly (`tesseract-missing`) rather than fabricating student data. Without a physical Android device attached via USB, multi-device/unauthorized/missing-device rules are verified via mocked ADB unit tests while `MobileSimulator` runs in `DEMO_MODE=true` tests.

---

## Component Inspection & Validation Matrix

| Component | Environment Detected | Real / Fallback Status | Verification Performed | Result | Limitation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Ollama LLM** | `ollama` running on `http://localhost:11434` with `qwen2.5-coder:1.5b` | **REAL + VERIFIED** | Checked `/api/tags` model verification + ran live `MasterAgent` tasks over Mosquitto | **PASSED**: Generates valid JSON DAGs, assigns unique subtask IDs, falls back to `MockProvider` if unreachable | `llava` vision model not installed (`vision_provider` falls back to `mock` honestly) |
| **Camera** | OpenCV 5.0.0; webcam at `index=0` (`480x640`) | **REAL + VERIFIED** (host) / **DEMO** (sandbox) | Ran `scripts/validate_real_hardware.py` + live `/tasks` webcam capture | **PASSED**: Captured real frame (`real_camera_validation_*.png`) outside sandbox; sample fallback in sandboxed tests | Physical webcam inaccessible inside sandboxed test runs |
| **OCR** | `pytesseract` installed; `tesseract.exe` absent on host | **UNAVAILABLE ON HOST** | Checked `PATH` & Windows install dirs; tested `run_ocr` with mocked `pytesseract` | **PASSED (Unit + Honest Error)**: Refuses demo text fallback in `DEMO_MODE=false` | Install Tesseract OCR for Windows to run real OCR on captured images |
| **Laptop Browser** | Playwright + Chromium installed | **REAL + VERIFIED** | `validate_real_hardware.py` + live `Open https://example.com in browser.` via Ollama/Mosquitto | **PASSED**: Navigated, captured before/after screenshots, served via `/screenshots/{filename}` | External sites outside `ALLOWED_DOMAINS` are blocked by design |
| **Android (ADB)** | `adb.exe` 1.0.41 found; 0 devices attached | **UNAVAILABLE** (no phone attached) | `adb devices` via `validate_real_hardware.py` + mocked ADB multi-device/XML unit tests | **PASSED (Mocked ADB + Simulator)**: Ambiguous/missing/unauthorized device errors enforced | No physical Android phone connected over USB |
| **MQTT Broker** | Mosquitto running on `localhost:1883` | **REAL + VERIFIED** | Live FastAPI + `validate_real_hardware.py` + `test_real_mosquitto_multiprocess.py` | **PASSED**: Cross-process Mosquitto pub/sub and `InProcessBus` fallback both verified | Sandbox isolates host `localhost:1883`, so sandboxed unit tests use `InProcessBus` or spawn a local test broker |
| **Database** | SQLite 3 (WAL mode) | **REAL + VERIFIED** | Task/subtask/event/agent CRUD, unique subtask IDs, state guards | **PASSED** | None |
