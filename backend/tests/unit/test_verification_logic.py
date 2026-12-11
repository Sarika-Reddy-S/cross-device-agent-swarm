from app.services.verification_service import verify_result


def test_explicit_verified_true_wins():
    ok, reason = verify_result("mobile", "verify_submission", {"verified": True})
    assert ok is True


def test_explicit_verified_false():
    ok, reason = verify_result("mobile", "verify_submission", {"verified": False})
    assert ok is False


def test_failed_status_is_not_verified():
    ok, _ = verify_result("laptop", "search_web", {"status": "failed", "error": "boom"})
    assert ok is False


def test_confidence_threshold():
    base = {
        "source": "webcam",
        "mode": "real",
        "ocr_mode": "REAL",
        "text": "Student Name: Jane",
    }
    ok, _ = verify_result("camera", "capture_and_extract_document", {**base, "confidence": 0.9})
    assert ok is True
    ok, _ = verify_result("camera", "capture_and_extract_document", {**base, "confidence": 0.1})
    assert ok is False
    # Bare confidence without execution provenance must be rejected
    ok, _ = verify_result("camera", "capture_and_extract_document", {"confidence": 0.9})
    assert ok is False


def test_simulated_status_is_accepted():
    ok, _ = verify_result("laptop", "search_web", {"status": "simulated"})
    assert ok is True
