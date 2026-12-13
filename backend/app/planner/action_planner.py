"""Central action-to-agent capability registry and plan DAG validator.

Every supported action has a single canonical definition specifying its owning
agent, expected payload keys, expected result fields, and verification rule.
The planner, Master Agent, and worker capabilities all reference this registry.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ActionSpec:
    agent: str
    action: str
    required_payload: tuple[str, ...] = ()
    optional_payload: tuple[str, ...] = ()
    result_fields: tuple[str, ...] = ()
    verification_rule: str = "completed status with execution evidence"


ACTION_SPECS: tuple[ActionSpec, ...] = (
    # Camera Agent actions
    ActionSpec(
        agent="camera",
        action="capture_and_extract_document",
        optional_payload=("image_base64", "require_real", "require_real_ocr", "require_student_fields", "save_image", "save_path", "lang"),
        result_fields=("text", "fields", "confidence", "ocr_engine", "ocr_mode", "source", "mode", "execution_mode", "capture_identity"),
        verification_rule="Real webcam/upload + real OCR text/fields (or explicit DEMO/SIMULATED when permitted)",
    ),
    ActionSpec(
        agent="camera",
        action="capture",
        optional_payload=("image_base64", "require_real", "require_real_ocr", "require_student_fields", "save_image", "save_path", "lang"),
        result_fields=("text", "fields", "confidence", "ocr_engine", "ocr_mode", "source"),
        verification_rule="Real webcam capture or explicitly labelled demo capture",
    ),
    ActionSpec(
        agent="camera",
        action="process",
        optional_payload=("image_base64", "require_real", "require_real_ocr", "require_student_fields", "lang"),
        result_fields=("text", "fields", "confidence", "ocr_engine", "ocr_mode"),
        verification_rule="Valid OCR output from processed image",
    ),
    ActionSpec(
        agent="camera",
        action="extract",
        optional_payload=("image_base64", "require_real", "require_real_ocr", "require_student_fields", "lang"),
        result_fields=("text", "fields", "confidence", "ocr_engine", "ocr_mode"),
        verification_rule="Non-empty extracted text/fields",
    ),

    # Laptop Agent — Desktop & Local Filesystem actions
    ActionSpec(
        agent="laptop",
        action="find_file",
        required_payload=("query",),
        optional_payload=("filename", "pattern", "scope", "directory", "path"),
        result_fields=("file_path", "matches", "searched_dirs", "verified"),
        verification_rule="At least one matching existing file path returned",
    ),
    ActionSpec(
        agent="laptop",
        action="read_file",
        optional_payload=("file_path", "path", "query", "filename", "scope", "directory"),
        result_fields=("file_path", "text", "fields", "verified"),
        verification_rule="Existing file read with content and exact absolute path",
    ),
    ActionSpec(
        agent="laptop",
        action="write_file",
        required_payload=("file_path", "content"),
        optional_payload=("path", "overwrite", "append", "directory"),
        result_fields=("file_path", "bytes_written", "verified"),
        verification_rule="Target file exists after write",
    ),
    ActionSpec(
        agent="laptop",
        action="create_file",
        required_payload=("file_path",),
        optional_payload=("path", "content", "directory", "overwrite"),
        result_fields=("file_path", "bytes_written", "verified"),
        verification_rule="Target file exists after creation",
    ),
    ActionSpec(
        agent="laptop",
        action="list_dir",
        optional_payload=("directory", "path", "scope"),
        result_fields=("directory", "entries", "count", "verified"),
        verification_rule="Existing directory listed cleanly",
    ),
    ActionSpec(
        agent="laptop",
        action="move_file",
        required_payload=("source", "destination"),
        optional_payload=("overwrite",),
        result_fields=("source", "destination", "file_path", "verified"),
        verification_rule="Destination file exists after move",
    ),
    ActionSpec(
        agent="laptop",
        action="desktop_screenshot",
        optional_payload=("directory",),
        result_fields=("screenshot", "saved_to"),
        verification_rule="Screenshot file created and non-empty",
    ),
    ActionSpec(
        agent="laptop",
        action="desktop_click",
        required_payload=("x", "y"),
        result_fields=("x", "y"),
        verification_rule="Click executed at numeric coordinates",
    ),
    ActionSpec(
        agent="laptop",
        action="desktop_type",
        required_payload=("text",),
        result_fields=("typed_length",),
        verification_rule="Non-empty text typed",
    ),

    # Laptop Agent — Browser automation actions
    ActionSpec(
        agent="laptop",
        action="open_url",
        optional_payload=("url", "require_real", "timeout_ms"),
        result_fields=("url", "title", "before_screenshot", "after_screenshot"),
        verification_rule="Allowlisted URL loaded (or explicit simulated status when browser absent)",
    ),
    ActionSpec(
        agent="laptop",
        action="navigate",
        required_payload=("url",),
        optional_payload=("require_real", "timeout_ms"),
        result_fields=("url", "title", "before_screenshot", "after_screenshot"),
        verification_rule="Allowlisted URL navigated",
    ),
    ActionSpec(
        agent="laptop",
        action="search_web",
        optional_payload=("query", "url", "selector", "require_real", "timeout_ms"),
        result_fields=("query", "url", "title", "text", "before_screenshot", "after_screenshot"),
        verification_rule="Search executed and results text/URL returned",
    ),
    ActionSpec(
        agent="laptop",
        action="take_screenshot",
        optional_payload=("url", "require_real", "timeout_ms"),
        result_fields=("screenshot", "url", "title"),
        verification_rule="Browser screenshot captured",
    ),
    ActionSpec(
        agent="laptop",
        action="screenshot",
        optional_payload=("url", "require_real", "timeout_ms"),
        result_fields=("screenshot", "url", "title"),
        verification_rule="Browser screenshot captured",
    ),
    ActionSpec(
        agent="laptop",
        action="read_page",
        optional_payload=("url", "selector", "require_real", "timeout_ms"),
        result_fields=("url", "title", "text"),
        verification_rule="Page text extracted",
    ),
    ActionSpec(
        agent="laptop",
        action="extract_text",
        optional_payload=("url", "selector", "require_real", "timeout_ms"),
        result_fields=("url", "title", "text"),
        verification_rule="DOM text extracted",
    ),
    ActionSpec(
        agent="laptop",
        action="click",
        optional_payload=("selector", "text", "url", "require_real", "timeout_ms"),
        result_fields=("clicked", "url", "title"),
        verification_rule="Element clicked",
    ),
    ActionSpec(
        agent="laptop",
        action="type",
        required_payload=("selector", "text"),
        optional_payload=("submit", "url", "require_real", "timeout_ms"),
        result_fields=("typed", "selector", "url"),
        verification_rule="Text entered into DOM selector",
    ),
    ActionSpec(
        agent="laptop",
        action="select",
        required_payload=("selector",),
        optional_payload=("value", "label", "url", "require_real", "timeout_ms"),
        result_fields=("selected", "url"),
        verification_rule="Dropdown option selected",
    ),
    ActionSpec(
        agent="laptop",
        action="go_back",
        optional_payload=("require_real", "timeout_ms"),
        result_fields=("url", "title"),
        verification_rule="Navigated back in browser history",
    ),

    # Mobile Agent — Android ADB / Simulator actions
    ActionSpec(
        agent="mobile",
        action="open_student_form",
        optional_payload=("package", "activity", "app_name", "device_id", "require_real"),
        result_fields=("device", "screen", "mode"),
        verification_rule="Student registration app/form opened",
    ),
    ActionSpec(
        agent="mobile",
        action="fill_student_form",
        optional_payload=("fields", "name", "roll_number", "college", "branch", "year", "device_id", "require_real"),
        result_fields=("fields_entered", "form_fields", "submit", "mode"),
        verification_rule="Required student fields entered and submit tapped",
    ),
    ActionSpec(
        agent="mobile",
        action="verify_submission",
        optional_payload=("device_id", "require_real"),
        result_fields=("verified", "form_fields", "screen", "screenshot"),
        verification_rule="UI state shows confirmation/success screen",
    ),
    ActionSpec(
        agent="mobile",
        action="launch_app",
        optional_payload=("package", "activity", "app_name", "device_id", "require_real"),
        result_fields=("device", "package", "screen", "mode"),
        verification_rule="Application launched",
    ),
    ActionSpec(
        agent="mobile",
        action="tap",
        optional_payload=("target", "selector", "x", "y", "device_id", "require_real"),
        result_fields=("device", "coords", "screen", "mode"),
        verification_rule="Tap performed on UI target or coordinates",
    ),
    ActionSpec(
        agent="mobile",
        action="type_text",
        required_payload=("text",),
        optional_payload=("field", "selector", "x", "y", "device_id", "require_real"),
        result_fields=("device", "field", "text", "form_fields", "mode"),
        verification_rule="Text entered into target UI field",
    ),
    ActionSpec(
        agent="mobile",
        action="swipe",
        optional_payload=("x1", "y1", "x2", "y2", "device_id", "require_real"),
        result_fields=("device", "screen", "mode"),
        verification_rule="Swipe gesture performed",
    ),
    ActionSpec(
        agent="mobile",
        action="back",
        optional_payload=("device_id", "require_real"),
        result_fields=("device", "screen", "mode"),
        verification_rule="Back navigation performed",
    ),
    ActionSpec(
        agent="mobile",
        action="home",
        optional_payload=("device_id", "require_real"),
        result_fields=("device", "screen", "mode"),
        verification_rule="Home navigation performed",
    ),
    ActionSpec(
        agent="mobile",
        action="find_element",
        required_payload=("selector",),
        optional_payload=("device_id", "require_real"),
        result_fields=("found", "node", "device", "mode"),
        verification_rule="UI hierarchy checked for selector",
    ),
    ActionSpec(
        agent="mobile",
        action="verify_screen",
        optional_payload=("device_id", "require_real"),
        result_fields=("verified", "screen", "form_fields", "screenshot", "mode"),
        verification_rule="Screen state verified",
    ),
    ActionSpec(
        agent="mobile",
        action="screenshot",
        optional_payload=("device_id", "require_real"),
        result_fields=("screenshot", "device", "screen", "mode"),
        verification_rule="Mobile screenshot or state captured",
    ),
)

ACTION_REGISTRY: dict[tuple[str, str], ActionSpec] = {
    (spec.agent, spec.action): spec for spec in ACTION_SPECS
}

ALLOWED_ACTIONS: dict[str, set[str]] = {}
for _spec in ACTION_SPECS:
    ALLOWED_ACTIONS.setdefault(_spec.agent, set()).add(_spec.action)


def get_action_spec(agent: str, action: str) -> ActionSpec | None:
    return ACTION_REGISTRY.get((agent, action))


def is_action_supported(agent: str, action: str) -> bool:
    return (agent, action) in ACTION_REGISTRY


class PlanValidationError(Exception):
    pass


def validate_plan(plan: dict) -> dict:
    if not isinstance(plan, dict):
        raise PlanValidationError("Plan must be a JSON object")
    tasks = plan.get("tasks", [])
    if not isinstance(tasks, list) or not tasks:
        raise PlanValidationError("Plan has no tasks")

    ids: set[str] = set()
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
        payload = t.get("payload")
        if payload is not None and not isinstance(payload, dict):
            raise PlanValidationError(f"Task {t['id']} payload must be an object")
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
