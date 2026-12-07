"""Post-action verification. Picks the most reliable available signal:
an explicit 'verified'/'status' field from the agent result (DOM state,
simulator screen state, OCR confidence) is trusted first; otherwise falls
back to a confidence-threshold heuristic."""
from __future__ import annotations

CONFIDENCE_THRESHOLD = 0.5


def verify_result(agent: str, action: str, result: dict) -> tuple[bool, str]:
    if action == "verify_submission" and "verified" not in result:
        return False, "no verification evidence; refusing to assume success"

    if "verified" in result:
        ok = bool(result["verified"])
        return ok, "explicit verified flag" if ok else "explicit verified flag was false"

    if result.get("status") in ("failed", "blocked", "unavailable"):
        return False, result.get("error") or result.get("reason") or f"action reported {result.get('status')} status"

    if "confidence" in result:
        ok = result["confidence"] >= CONFIDENCE_THRESHOLD
        return ok, f"confidence {result['confidence']} vs threshold {CONFIDENCE_THRESHOLD}"

    if result.get("status") in ("completed", "simulated"):
        return True, f"status={result.get('status')}"

    if action == "verify_submission":
        return False, "no verification evidence; refusing to assume success"
    if result:
        return True, "result payload present"
    return False, "empty result; refusing to assume success"
