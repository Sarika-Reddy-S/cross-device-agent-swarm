"""Turns raw OCR text into structured document JSON without inventing missing fields."""
from __future__ import annotations

import re
from typing import Any

FIELD_PATTERNS = {
    "name": r"(?:Student\s*Name|Full\s*Name|Name)\s*[:\-]\s*(.+)",
    "roll_number": r"Roll\s*(?:Number|No\.?)\s*[:\-]\s*(.+)",
    "registration_number": r"(?:Registration|Reg\.?)\s*(?:Number|No\.?|ID)\s*[:\-]\s*(.+)",
    "college": r"(?:College|Institute|Institution|University)\s*[:\-]\s*(.+)",
    "branch": r"(?:Branch|Department|Dept\.?|Course)\s*[:\-]\s*(.+)",
    "year": r"Year\s*[:\-]\s*(.+)",
    "date": r"Date\s*[:\-]\s*(.+)",
}

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-()]{7,16}\d)")
_DATE_RE = re.compile(r"\b(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})\b")


def parse_document(ocr_text: str, confidence: float) -> dict[str, Any]:
    text = ocr_text or ""
    fields: dict[str, str] = {}
    for key, pattern in FIELD_PATTERNS.items():
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            val = m.group(1).strip()
            if val:
                fields[key] = val

    if "email" not in fields:
        em = _EMAIL_RE.search(text)
        if em:
            fields["email"] = em.group(0).strip()

    if "phone" not in fields:
        pm = _PHONE_RE.search(text)
        if pm:
            digits = re.sub(r"\D", "", pm.group(0))
            if 8 <= len(digits) <= 15:
                fields["phone"] = pm.group(0).strip()

    if "date" not in fields:
        dm = _DATE_RE.search(text)
        if dm:
            fields["date"] = dm.group(0).strip()

    return {
        "document_type": "student_document",
        "fields": fields,
        "confidence": confidence,
        "raw_text": text,
    }
