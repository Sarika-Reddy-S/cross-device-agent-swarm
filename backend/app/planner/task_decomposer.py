"""Rule-based intent understanding + task decomposition.

This is the MockProvider-backed planner (always available, no LLM required).
If an OllamaProvider is configured and available, task_planner.py will prefer
asking it to refine/validate this same task graph — the graph shape and the
downstream execution contract never change.
"""
from __future__ import annotations

import re
import uuid
from typing import Any


def _tid() -> str:
    return f"task-{uuid.uuid4().hex[:8]}"


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    """Word-boundary keyword match — plain substring matching would let
    'information' false-trigger on 'form'."""
    return any(re.search(rf"\b{re.escape(k)}\b", text) for k in keywords)


def decompose(user_request: str) -> dict[str, Any]:
    text = user_request.lower()

    wants_camera = _has_any(text, ("capture", "document", "scan", "ocr", "photo"))
    wants_mobile = _has_any(text, ("mobile", "android", "app", "form", "phone"))
    wants_web = _has_any(text, ("website", "web", "search", "browser", "online"))

    tasks: list[dict[str, Any]] = []
    last_id = None

    if wants_camera:
        tid = _tid()
        tasks.append({
            "id": tid, "agent": "camera", "action": "capture_and_extract_document",
            "depends_on": [],
        })
        last_id = tid

    if wants_web:
        tid = _tid()
        tasks.append({
            "id": tid, "agent": "laptop", "action": "search_web",
            "depends_on": [last_id] if last_id else [],
        })
        last_id = tid

    if wants_mobile:
        open_id = _tid()
        tasks.append({"id": open_id, "agent": "mobile", "action": "open_student_form",
                       "depends_on": [last_id] if last_id else []})
        fill_id = _tid()
        tasks.append({"id": fill_id, "agent": "mobile", "action": "fill_student_form",
                       "depends_on": [open_id]})
        verify_id = _tid()
        tasks.append({"id": verify_id, "agent": "mobile", "action": "verify_submission",
                       "depends_on": [fill_id]})
        last_id = verify_id

    if not tasks:
        # Fallback: at minimum run a document capture so the request produces something.
        tid = _tid()
        tasks.append({"id": tid, "agent": "camera", "action": "capture_and_extract_document",
                       "depends_on": []})

    return {"objective": user_request.strip(), "tasks": tasks}
