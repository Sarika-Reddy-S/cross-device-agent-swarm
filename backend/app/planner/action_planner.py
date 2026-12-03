"""Validates a decomposed task graph before it is allowed to execute.

Rejects unknown agents/actions and enforces the "no arbitrary shell / no
unrestricted system access" rule — the planner can only ever emit the
whitelisted (agent, action) pairs below.
"""
from __future__ import annotations

ALLOWED_ACTIONS = {
    "camera": {"capture_and_extract_document", "capture", "process", "extract"},
    "laptop": {"open_url", "search_web", "take_screenshot", "read_page", "click",
               "type", "select", "navigate", "go_back", "extract_text"},
    "mobile": {"open_student_form", "fill_student_form", "verify_submission",
               "launch_app", "tap", "type_text", "swipe", "back", "home",
               "find_element", "verify_screen", "screenshot"},
}


class PlanValidationError(Exception):
    pass


def validate_plan(plan: dict) -> dict:
    tasks = plan.get("tasks", [])
    if not tasks:
        raise PlanValidationError("Plan has no tasks")

    ids = {t["id"] for t in tasks}
    for t in tasks:
        agent = t.get("agent")
        action = t.get("action")
        if agent not in ALLOWED_ACTIONS:
            raise PlanValidationError(f"Unknown agent: {agent}")
        if action not in ALLOWED_ACTIONS[agent]:
            raise PlanValidationError(f"Action '{action}' not allowed for agent '{agent}'")
        for dep in t.get("depends_on", []):
            if dep not in ids:
                raise PlanValidationError(f"Task {t['id']} depends on unknown task {dep}")
    return plan
