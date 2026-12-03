"""Turns raw OCR text into the structured student-document JSON shape."""
from __future__ import annotations

import re
from typing import Any

FIELD_PATTERNS = {
    "name": r"(?:Student\s*Name|Name)\s*[:\-]\s*(.+)",
    "roll_number": r"Roll\s*Number\s*[:\-]\s*(.+)",
    "college": r"College\s*[:\-]\s*(.+)",
    "branch": r"Branch\s*[:\-]\s*(.+)",
    "year": r"Year\s*[:\-]\s*(.+)",
}


def parse_document(ocr_text: str, confidence: float) -> dict[str, Any]:
    fields: dict[str, str] = {}
    for key, pattern in FIELD_PATTERNS.items():
        m = re.search(pattern, ocr_text, re.IGNORECASE)
        if m:
            fields[key] = m.group(1).strip()

    return {
        "document_type": "student_document",
        "fields": fields,
        "confidence": confidence,
    }
