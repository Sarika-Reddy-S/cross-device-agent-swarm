"""Post-action verification.

Success requires proof the requested operation ran, plus provenance that
matches the execution mode. A non-empty payload is not proof. Simulated
results may pass only when they are explicitly labelled DEMO or SIMULATED
and the caller is not requiring real hardware.
"""
from __future__ import annotations

CONFIDENCE_THRESHOLD = 0.5

_FAILED_STATUSES = {"failed", "blocked", "unavailable", "error", "not_found", "cancelled"}
_EVIDENCE_KEYS = (
    "url", "title", "screenshot", "file_path", "matches", "fields", "text",
    "form_fields", "fields_entered", "device", "screen", "typed", "query",
)


def _demo_execution(execution: str) -> bool:
    return execution in {"DEMO", "SIMULATED", "DEMO/SIMULATED"}


def _is_simulated(result: dict) -> bool:
    mode = str(result.get("mode") or "").lower()
    execution = str(result.get("execution_mode") or "").upper()
    ocr = str(result.get("ocr_mode") or "").upper()
    source = str(result.get("source") or "").lower()
    status = str(result.get("status") or "").lower()
    engine = str(result.get("ocr_engine") or result.get("engine") or "").lower()
    identity = str(result.get("capture_identity") or "").upper()
    return (
        status == "simulated"
        or mode in {"demo", "simulated"}
        or _demo_execution(execution)
        or ocr == "DEMO"
        or source == "sample"
        or engine == "mock"
        or identity == "DEMO/SIMULATED"
    )


def _claims_physical(result: dict) -> bool:
    mode = str(result.get("mode") or "").lower()
    execution = str(result.get("execution_mode") or "").upper()
    source = str(result.get("source") or "").lower()
    identity = str(result.get("capture_identity") or "").upper()
    return (
        mode == "real"
        or execution == "REAL"
        or source in {"webcam", "uploaded"}
        or identity == "REAL_WEBCAM"
    )


def _explicitly_labelled_simulation(result: dict) -> bool:
    mode = str(result.get("mode") or "").lower()
    execution = str(result.get("execution_mode") or "").upper()
    ocr = str(result.get("ocr_mode") or "").upper()
    status = str(result.get("status") or "").lower()
    identity = str(result.get("capture_identity") or "").upper()
    return (
        status == "simulated"
        or mode in {"demo", "simulated"}
        or _demo_execution(execution)
        or ocr == "DEMO"
        or identity == "DEMO/SIMULATED"
    )


def _has_evidence(result: dict) -> bool:
    for key in _EVIDENCE_KEYS:
        value = result.get(key)
        if value not in (None, "", [], {}):
            return True
    return False


def verify_result(
    agent: str,
    action: str,
    result: dict,
    *,
    require_real: bool = False,
) -> tuple[bool, str]:
    if not isinstance(result, dict) or not result:
        return False, "empty result; refusing to assume success"

    if result.get("status") in _FAILED_STATUSES:
        return False, result.get("error") or result.get("reason") or f"action reported {result.get('status')} status"

    simulated = _is_simulated(result)
    if simulated and _claims_physical(result):
        return False, "simulated execution misrepresented as physical hardware"

    if require_real and simulated:
        return False, "real hardware/execution required; refusing demo or simulated result"

    if action == "find_file" and not (result.get("file_path") and result.get("matches")):
        return False, "find_file returned no matching file path"

    if action == "read_file" and not (result.get("file_path") and (result.get("text") or result.get("fields"))):
        return False, "read_file returned no file path or content"

    if action in ("write_file", "create_file") and not result.get("file_path"):
        return False, f"{action} returned no target file_path"

    if action == "move_file" and not (result.get("destination") or result.get("file_path")):
        return False, "move_file returned no destination path"

    if action == "list_dir" and not isinstance(result.get("entries"), list):
        return False, "list_dir returned no directory entries list"

    if action in ("desktop_screenshot", "take_screenshot") and not result.get("screenshot"):
        return False, f"{action} returned no screenshot path"

    if action == "fill_student_form" and not (result.get("fields_entered") or result.get("form_fields")):
        return False, "fill_student_form returned no entered form fields"

    if action == "verify_submission" and "verified" not in result:
        return False, "no verification evidence; refusing to assume success"

    if "verified" in result and not bool(result["verified"]):
        return False, "explicit verified flag was false"

    if simulated:
        if not _explicitly_labelled_simulation(result):
            return False, "simulated execution was not explicitly identified as DEMO or SIMULATED"
        if "confidence" in result and result["confidence"] < CONFIDENCE_THRESHOLD:
            return False, f"confidence {result['confidence']} vs threshold {CONFIDENCE_THRESHOLD}"
        return True, "DEMO/SIMULATED execution"

    if action == "find_file":
        if result.get("status") != "completed" and result.get("verified") is not True:
            return False, "find_file did not report a completed operation"
        return True, "find_file returned a matching path"

    if "verified" in result:
        return True, "explicit verified flag"

    if agent == "camera" or action == "capture_and_extract_document":
        physical = (
            result.get("source") in ("webcam", "uploaded")
            and str(result.get("mode") or "").lower() == "real"
            and str(result.get("ocr_mode") or "").upper() == "REAL"
            and (result.get("text") or result.get("fields"))
        )
        if not physical:
            return False, "camera result has no proof the requested capture was performed"
        if "confidence" in result and result["confidence"] < CONFIDENCE_THRESHOLD:
            return False, f"confidence {result['confidence']} vs threshold {CONFIDENCE_THRESHOLD}"
        return True, "physical capture and OCR succeeded"

    if result.get("status") == "completed" and _has_evidence(result):
        if str(result.get("mode") or "").lower() == "real" or str(result.get("execution_mode") or "").upper() == "REAL":
            return True, "physical operation completed with execution evidence"
        return True, "operation completed with execution evidence"

    if "confidence" in result:
        return False, "confidence without execution provenance; refusing to assume success"

    return False, "no execution evidence; refusing to assume success"
