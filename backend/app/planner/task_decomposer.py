"""Rule-based and LLM-assisted intent understanding + task decomposition.

Deterministic rule-based decomposition (decompose) is always available as a
zero-dependency fallback. When an Ollama LLMProvider is enabled and reachable,
task_planner.plan_task_async() uses decompose_with_llm() and validates the
resulting graph against ALLOWED_ACTIONS before falling back to decompose() on
any malformed or unsafe output.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from .action_planner import ALLOWED_ACTIONS, PlanValidationError, validate_plan
from ..llm.llm_provider import LLMProvider, extract_json_object

logger = logging.getLogger("planner.decomposer")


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


def _build_llm_prompt(user_request: str) -> tuple[str, str]:
    allowed_spec = {agent: sorted(actions) for agent, actions in ALLOWED_ACTIONS.items()}
    system = (
        "You are a task planner for a cross-device agent swarm.\n"
        "Decompose the user's request into a dependency-ordered DAG of subtasks.\n"
        "You MUST ONLY use agents and actions from this allowlist:\n"
        f"{json.dumps(allowed_spec, indent=2)}\n"
        "Never invent shell commands, unknown agents, or unlisted actions.\n"
        "Respond with ONLY valid JSON matching:\n"
        '{"objective": "...", "tasks": [{"id": "t1", "agent": "camera|laptop|mobile", '
        '"action": "<allowed_action>", "depends_on": [], "payload": {}}]}'
    )
    prompt = f"User request: {user_request.strip()}"
    return prompt, system


def parse_llm_plan(raw_text: str, user_request: str) -> dict[str, Any]:
    """Parse, sanitize, and strictly validate an LLM-generated task plan."""
    parsed = extract_json_object(raw_text)
    raw_tasks = parsed.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise PlanValidationError("LLM plan missing non-empty 'tasks' list")

    sanitized_tasks: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_tasks, start=1):
        if not isinstance(item, dict):
            raise PlanValidationError("Each task in LLM plan must be an object")
        tid = str(item.get("id") or f"t{idx}").strip()
        agent = str(item.get("agent") or "").strip().lower()
        action = str(item.get("action") or "").strip()
        deps = item.get("depends_on", [])
        if deps is None:
            deps = []
        if not isinstance(deps, list):
            raise PlanValidationError(f"Task '{tid}' depends_on must be a list")
        payload = item.get("payload")
        if payload is not None and not isinstance(payload, dict):
            payload = {}
        sanitized: dict[str, Any] = {
            "id": tid,
            "agent": agent,
            "action": action,
            "depends_on": [str(d) for d in deps],
        }
        if payload:
            sanitized["payload"] = payload
        sanitized_tasks.append(sanitized)

    plan = {
        "objective": str(parsed.get("objective") or user_request.strip()),
        "tasks": sanitized_tasks,
    }
    return validate_plan(plan)


async def decompose_with_llm(user_request: str, llm: LLMProvider) -> dict[str, Any]:
    prompt, system = _build_llm_prompt(user_request)
    raw = await llm.complete(prompt, system=system)
    return parse_llm_plan(raw, user_request)
