"""Post-action verification. Picks the most reliable available signal:
an explicit 'verified'/'status' field from the agent result (DOM state,
simulator screen state, OCR confidence) is trusted first; otherwise falls
back to a confidence-threshold heuristic."""
from __future__ import annotations

CONFIDENCE_THRESHOLD = 0.5


def verify_result(
    agent: str,
    action: str,
    result: dict,
    *,
    require_real: bool = False,
) -> tuple[bool, str]:
    if not isinstance(result, dict) or not result:
        return False, "empty result; refusing to assume success"

    if result.get("status") in ("failed", "blocked", "unavailable", "error", "not_found", "cancelled"):
        return False, result.get("error") or result.get("reason") or f"action reported {result.get('status')} status"

    if require_real:
        if result.get("status") == "simulated" or result.get("mode") in ("demo", "simulated") or result.get("ocr_mode") == "DEMO":
            return False, "real hardware/execution required; refusing demo or simulated result"

    if action == "find_file" and not (result.get("file_path") and result.get("matches")):
        return False, "find_file returned no matching file path"

    if action == "verify_submission" and "verified" not in result:
        return False, "no verification evidence; refusing to assume success"

    if "verified" in result:
        ok = bool(result["verified"])
        return ok, "explicit verified flag" if ok else "explicit verified flag was false"

    if "confidence" in result:
        ok = result["confidence"] >= CONFIDENCE_THRESHOLD
        return ok, f"confidence {result['confidence']} vs threshold {CONFIDENCE_THRESHOLD}"

    if result.get("status") in ("completed", "simulated"):
        return True, f"status={result.get('status')}"

    if action == "verify_submission":
        return False, "no verification evidence; refusing to assume success"
    return True, "result payload present"
