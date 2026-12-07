"""Validates a decomposed task graph before it is allowed to execute.

Rejects unknown agents/actions and enforces the "no arbitrary shell / no
unrestricted system access" rule — the planner can only ever emit the
whitelisted (agent, action) pairs below.
"""
from __future__ import annotations

ALLOWED_ACTIONS = {
    "camera": {"capture_and_extract_document", "capture", "process", "extract"},
    "laptop": {
        "open_url", "search_web", "take_screenshot", "screenshot", "read_page",
        "click", "type", "select", "navigate", "go_back", "extract_text",
        "find_file", "read_file",
        "desktop_screenshot", "desktop_click", "desktop_type",
    },
    "mobile": {
        "open_student_form", "fill_student_form", "verify_submission",
        "launch_app", "tap", "type_text", "swipe", "back", "home",
        "find_element", "verify_screen", "screenshot",
    },
}


class PlanValidationError(Exception):
    pass


def validate_plan(plan: dict) -> dict:
    if not isinstance(plan, dict):
        raise PlanValidationError("Plan must be a JSON object")
    tasks = plan.get("tasks", [])
    if not isinstance(tasks, list) or not tasks:
        raise PlanValidationError("Plan has no tasks")

    ids = set()
    for t in tasks:
        if not isinstance(t, dict) or not t.get("id"):
            raise PlanValidationError("Each task must have an 'id'")
        if t["id"] in ids:
            raise PlanValidationError(f"Duplicate task id: {t['id']}")
        ids.add(t["id"])

    deps_map: dict[str, list[str]] = {}
    for t in tasks:
        agent = t.get("agent")
        action = t.get("action")
        if agent not in ALLOWED_ACTIONS:
            raise PlanValidationError(f"Unknown agent: {agent}")
        if action not in ALLOWED_ACTIONS[agent]:
            raise PlanValidationError(f"Action '{action}' not allowed for agent '{agent}'")
        deps = t.get("depends_on", [])
        if not isinstance(deps, list):
            raise PlanValidationError(f"Task {t['id']} depends_on must be a list")
        for dep in deps:
            if dep not in ids:
                raise PlanValidationError(f"Task {t['id']} depends on unknown task {dep}")
        deps_map[t["id"]] = list(deps)

    # Detect dependency cycles
    visiting: set[str] = set()
    visited: set[str] = set()

    def _dfs(node: str):
        if node in visiting:
            raise PlanValidationError(f"Dependency cycle detected involving '{node}'")
        if node in visited:
            return
        visiting.add(node)
        for dep in deps_map.get(node, []):
            _dfs(dep)
        visiting.remove(node)
        visited.add(node)

    for tid in ids:
        _dfs(tid)

    return plan
