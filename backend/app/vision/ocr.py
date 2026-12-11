"""OCR helper. Uses pytesseract when the tesseract binary is available on the
host; otherwise falls back to a deterministic mock extraction so the rest of
the pipeline (structuring, MQTT, verification) is still exercised.

Modes are explicit:
  REAL  — tesseract produced text from the image
  DEMO  — tesseract is not installed; canned fixture text (never labeled real)
  ERROR — tesseract was expected but failed; empty text, no student fixture
"""
from __future__ import annotations

import io
import shutil
from typing import Any

from PIL import Image

_TESSERACT_AVAILABLE = shutil.which("tesseract") is not None

if _TESSERACT_AVAILABLE:
    import pytesseract

DEMO_OCR_TEXT = (
    "Student Name: Rahul Kumar\n"
    "Roll Number: 23CS104\n"
    "College: ABC Institute of Technology\n"
    "Branch: Computer Science and Engineering\n"
    "Year: 3"
)


def tesseract_available() -> bool:
    return bool(shutil.which("tesseract"))


def run_ocr(image_bytes: bytes, *, allow_demo: bool = True) -> dict[str, Any]:
    if _TESSERACT_AVAILABLE or tesseract_available():
        try:
            import pytesseract as _tess
            img = Image.open(io.BytesIO(image_bytes))
            text = (_tess.image_to_string(img) or "").strip()
            if not text:
                return {
                    "engine": "tesseract",
                    "ocr_mode": "ERROR",
                    "text": "",
                    "confidence": 0.0,
                    "error": "tesseract produced no text; not substituting demo student data",
                }
            return {
                "engine": "tesseract",
                "ocr_mode": "REAL",
                "text": text,
                "confidence": 0.85,
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "engine": "tesseract-error",
                "ocr_mode": "ERROR",
                "text": "",
                "confidence": 0.0,
                "error": str(exc),
            }
    if not allow_demo:
        return {
            "engine": "tesseract-missing",
            "ocr_mode": "ERROR",
            "text": "",
            "confidence": 0.0,
            "error": "OCR dependency is unavailable: Tesseract OCR is not installed; refusing demo text fallback",
        }
    return {
        "engine": "mock",
        "ocr_mode": "DEMO",
        "text": DEMO_OCR_TEXT,
        "confidence": 0.94,
        "error": "OCR dependency is unavailable",
    }
