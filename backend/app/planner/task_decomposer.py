"""Rule-based and LLM-assisted intent understanding + selective task decomposition.

Deterministic rule-based decomposition (decompose) is always available as a
zero-dependency fallback. When an Ollama LLMProvider is enabled and reachable,
task_planner.plan_task_async() uses decompose_with_llm() and validates the
resulting graph against ALLOWED_ACTIONS before falling back to decompose() on
any malformed or unsafe output.

CRITICAL: Only agents genuinely required by the user's intent are included in
the plan. Unrelated agents are never forced into execution, and unsupported
requests fail validation rather than falling back to a bogus camera capture.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from .action_planner import ALLOWED_ACTIONS, PlanValidationError, validate_plan
from ..llm.llm_provider import LLMProvider, extract_json_object
from ..vision.document_parser import parse_document

logger = logging.getLogger("planner.decomposer")

REQUIRED_STUDENT_FIELDS = ("name", "roll_number", "college", "branch")
_URL_RE = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)
_FILE_EXT_RE = re.compile(r"\b[\w.-]+\.(?:pdf|docx?|txt|md|rtf|csv|json|png|jpe?g)\b", re.IGNORECASE)
_DESKTOP_NOISE = {
    "a", "an", "the", "my", "in", "on", "of", "to", "for", "with", "from",
    "particular", "exact", "file", "path", "folder", "directory", "desktop",
    "laptop", "computer", "pc", "find", "locate", "search", "return", "its",
    "get", "me", "and", "please", "read", "open", "look", "up", "into",
}


def _tid() -> str:
    return f"task-{uuid.uuid4().hex[:8]}"


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    """Word-boundary keyword match — plain substring matching would let
    'information' false-trigger on 'form'."""
    return any(re.search(rf"\b{re.escape(k)}\b", text) for k in keywords)


def _extract_file_query(user_request: str) -> str:
    m_ext = _FILE_EXT_RE.search(user_request)
    if m_ext:
        return m_ext.group(0).strip(".,!?;:")
    quoted = re.findall(r"['\"]([^'\"]+)['\"]", user_request)
    if quoted:
        return quoted[0].strip()
    tokens = []
    for raw_tok in re.findall(r"[a-zA-Z0-9._-]+", user_request.lower()):
        tok = raw_tok.strip(".,!?;:")
        if tok and tok not in _DESKTOP_NOISE:
            tokens.append(tok)
    return " ".join(tokens).strip() or user_request.strip()


_INLINE_STOP = r"(?=,|;|\n|\b(?:Student\s*Name|Name|Roll\s*Number|College|Branch|Year)\s*[:\-]|\b(?:into|onto|in)\s+(?:my|the|an?)\s+(?:connected\s+)?(?:android|mobile|student|registration)\b|$)"
_INLINE_PATTERNS = {
    "name": rf"(?:Student\s*Name|Name)\s*[:\-]\s*(.+?){_INLINE_STOP}",
    "roll_number": rf"Roll\s*Number\s*[:\-]\s*(.+?){_INLINE_STOP}",
    "college": rf"College\s*[:\-]\s*(.+?){_INLINE_STOP}",
    "branch": rf"Branch\s*[:\-]\s*(.+?){_INLINE_STOP}",
    "year": rf"Year\s*[:\-]\s*(.+?){_INLINE_STOP}",
}


def _extract_inline_student_fields(user_request: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for key, pattern in _INLINE_PATTERNS.items():
        m = re.search(pattern, user_request, re.IGNORECASE)
        if m:
            val = m.group(1).strip(" ,.;:\t\r\n")
            if val:
                fields[key] = val
    if not fields:
        fallback = parse_document(user_request, 1.0).get("fields") or {}
        fields = {k: v.strip() for k, v in fallback.items() if isinstance(v, str) and v.strip()}
    return fields


_REAL_CAMERA_PHRASES = (
    "connected webcam",
    "connected camera",
    "my webcam",
    "real webcam",
    "real camera",
    "physical webcam",
    "physical camera",
    "webcam",
    "camera",
)
_REAL_MOBILE_PHRASES = (
    "connected android",
    "connected mobile",
    "connected phone",
    "connected device",
    "real android",
    "real device",
    "physical android",
    "physical phone",
)


def _request_requires_real_camera(text: str) -> bool:
    """True when the user named a webcam. Plain 'capture the document' stays demo-capable."""
    return _has_any(text.lower(), _REAL_CAMERA_PHRASES)


def _request_requires_real_mobile(text: str) -> bool:
    """True when the user asked for a physical Android device, not any Android form."""
    return _has_any(text.lower(), _REAL_MOBILE_PHRASES)


def _force_hardware_requirements(plan: dict[str, Any], user_request: str) -> dict[str, Any]:
    """Stamp require_real onto device steps the wording cannot satisfy with a stand-in.

    Applied to both the rule planner and validated LLM plans so a model cannot
    drop the flag.
    """
    camera_real = _request_requires_real_camera(user_request)
    mobile_real = _request_requires_real_mobile(user_request)
    if not camera_real and not mobile_real:
        return plan
    for task in plan.get("tasks") or []:
        agent = task.get("agent")
        # A physical phone must not be filled from a sample image.
        if agent == "camera" and (camera_real or mobile_real):
            needs_real = True
        elif agent == "mobile" and mobile_real:
            needs_real = True
        else:
            needs_real = False
        if not needs_real:
            continue
        payload = dict(task.get("payload") or {})
        payload["require_real"] = True
        task["payload"] = payload
    return plan


def decompose(user_request: str) -> dict[str, Any]:
    text = user_request.lower()

    urls = _URL_RE.findall(user_request)
    has_file_ext = bool(_FILE_EXT_RE.search(user_request))
    has_web_context = bool(urls) or _has_any(text, ("website", "web", "browser", "online", "wikipedia", "url"))
    has_desktop_place = _has_any(text, ("desktop", "laptop", "computer", "pc", "documents", "downloads", "folder", "directory"))
    has_file_target = has_file_ext or _has_any(text, ("file", "files", "path", "resume", "cv", "filepath"))
    has_find_verb = _has_any(text, ("find", "locate", "search"))

    # Local file search vs web search:
    # "Search for relevant information on the laptop" (no file/path/desktop/resume) -> web search
    # "Find a particular resume in my desktop and return its exact file path" -> local file search
    wants_file_search = (
        not has_web_context
        and has_find_verb
        and (has_file_target or _has_any(text, ("desktop", "folder", "directory", "documents", "downloads")))
    )
    wants_file_read = (
        not has_web_context
        and _has_any(text, ("read", "open", "load", "extract"))
        and (has_file_target or (has_desktop_place and has_file_ext))
    )

    wants_web = (
        not wants_file_search
        and not wants_file_read
        and (has_web_context or _has_any(text, ("search",)))
    )
    wants_desktop_screenshot = (
        _has_any(text, ("screenshot",))
        and not _has_any(text, ("mobile", "android", "phone"))
        and not has_web_context
    )

    # Camera: explicit capture/webcam/ocr, or physical "document" when not a local file task
    explicit_camera = _has_any(text, ("capture", "webcam", "camera", "scan", "ocr", "photo", "picture"))
    document_capture = (
        _has_any(text, ("document", "id card", "certificate"))
        and not wants_file_search
        and not wants_file_read
        and not has_file_target
    )
    wants_camera = explicit_camera or document_capture

    # Mobile: mobile/android/phone, or non-web student/registration form or android application
    is_web_form = has_web_context and _has_any(text, ("form",))
    is_desktop_app = _has_any(text, ("desktop application", "desktop app"))
    wants_mobile_device = _has_any(text, ("mobile", "android", "phone", "smartphone", "emulator"))
    wants_mobile_form_kw = (
        not is_web_form
        and _has_any(text, ("student form", "registration form", "student registration", "form"))
    )
    wants_mobile_app_kw = (
        not is_desktop_app
        and not has_web_context
        and _has_any(text, ("app", "application"))
        and _has_any(text, ("mobile", "android", "phone", "registration", "student", "form"))
    )
    wants_mobile = wants_mobile_device or wants_mobile_form_kw or wants_mobile_app_kw

    wants_mobile_fill = wants_mobile and (
        _has_any(text, ("fill", "enter", "submit", "register", "type", "input", "registration"))
        or wants_mobile_form_kw
    )
    wants_mobile_open_only = (
        wants_mobile
        and not wants_mobile_fill
        and _has_any(text, ("open", "launch", "start"))
    )
    wants_mobile_screenshot = wants_mobile and _has_any(text, ("screenshot",))

    require_real_camera = _request_requires_real_camera(text)
    require_real_mobile = _request_requires_real_mobile(text)

    inline_fields = _extract_inline_student_fields(user_request)
    has_complete_inline_fields = all(inline_fields.get(k) for k in REQUIRED_STUDENT_FIELDS)

    # Camera is necessary for fill_student_form only if no inline fields and no file source exist
    if wants_mobile_fill and not wants_camera and not has_complete_inline_fields and not (wants_file_search or wants_file_read):
        wants_camera = True

    require_student_fields = (
        wants_mobile_fill
        or _has_any(text, ("student", "roll", "college", "branch", "registration"))
    )

    tasks: list[dict[str, Any]] = []
    last_id: str | None = None

    if wants_camera:
        tid = _tid()
        cam_payload: dict[str, Any] = {"require_student_fields": require_student_fields}
        if require_real_camera:
            cam_payload["require_real"] = True
        tasks.append({
            "id": tid,
            "agent": "camera",
            "action": "capture_and_extract_document",
            "depends_on": [],
            "payload": cam_payload,
        })
        last_id = tid

    if wants_file_search or wants_file_read:
        query = _extract_file_query(user_request)
        find_payload: dict[str, Any] = {"query": query}
        if _has_any(text, ("desktop",)):
            find_payload["scope"] = "desktop"
        elif _has_any(text, ("documents",)):
            find_payload["scope"] = "documents"
        elif _has_any(text, ("downloads",)):
            find_payload["scope"] = "downloads"
        find_id = _tid()
        tasks.append({
            "id": find_id,
            "agent": "laptop",
            "action": "find_file",
            "depends_on": [last_id] if last_id else [],
            "payload": find_payload,
        })
        last_id = find_id

        if wants_file_read:
            read_id = _tid()
            tasks.append({
                "id": read_id,
                "agent": "laptop",
                "action": "read_file",
                "depends_on": [find_id],
                "payload": {},
            })
            last_id = read_id

    if wants_desktop_screenshot:
        shot_id = _tid()
        tasks.append({
            "id": shot_id,
            "agent": "laptop",
            "action": "desktop_screenshot",
            "depends_on": [last_id] if last_id else [],
        })
        last_id = shot_id

    if wants_web:
        tid = _tid()
        web_payload: dict[str, Any] = {}
        if urls:
            web_payload["url"] = urls[0]
        action = "open_url" if urls and not _has_any(text, ("search",)) else "search_web"
        tasks.append({
            "id": tid,
            "agent": "laptop",
            "action": action,
            "depends_on": [last_id] if last_id else [],
            **({"payload": web_payload} if web_payload else {}),
        })
        last_id = tid

    if wants_mobile_fill:
        mobile_flags = {"require_real": True} if require_real_mobile else {}
        open_id = _tid()
        tasks.append({
            "id": open_id,
            "agent": "mobile",
            "action": "open_student_form",
            "depends_on": [last_id] if last_id else [],
            **({"payload": dict(mobile_flags)} if mobile_flags else {}),
        })
        fill_payload: dict[str, Any] = dict(mobile_flags)
        if has_complete_inline_fields:
            fill_payload["fields"] = inline_fields
        fill_id = _tid()
        tasks.append({
            "id": fill_id,
            "agent": "mobile",
            "action": "fill_student_form",
            "depends_on": [open_id],
            **({"payload": fill_payload} if fill_payload else {}),
        })
        verify_id = _tid()
        tasks.append({
            "id": verify_id,
            "agent": "mobile",
            "action": "verify_submission",
            "depends_on": [fill_id],
            **({"payload": dict(mobile_flags)} if mobile_flags else {}),
        })
        last_id = verify_id
    elif wants_mobile_open_only:
        open_id = _tid()
        tasks.append({
            "id": open_id,
            "agent": "mobile",
            "action": "open_student_form",
            "depends_on": [last_id] if last_id else [],
            **({"payload": {"require_real": True}} if require_real_mobile else {}),
        })
        last_id = open_id
    elif wants_mobile_screenshot:
        shot_id = _tid()
        tasks.append({
            "id": shot_id,
            "agent": "mobile",
            "action": "screenshot",
            "depends_on": [last_id] if last_id else [],
            **({"payload": {"require_real": True}} if require_real_mobile else {}),
        })
        last_id = shot_id

    if not tasks:
        raise PlanValidationError(
            "Request does not map to any supported agent capability (camera, laptop, or mobile)."
        )

    plan = {"objective": user_request.strip(), "tasks": tasks}
    return _force_hardware_requirements(plan, user_request)


def _build_llm_prompt(
    user_request: str,
    agent_statuses: dict[str, str] | None = None,
) -> tuple[str, str]:
    allowed_spec = {agent: sorted(actions) for agent, actions in ALLOWED_ACTIONS.items()}
    availability_note = ""
    if agent_statuses:
        availability_note = (
            "\nCurrent observed agent statuses (status is NOT selection — "
            "never select an idle/ready agent unless the user request requires it, "
            "and never include an OFFLINE agent):\n"
            f"{json.dumps(agent_statuses, indent=2)}\n"
        )
    system = (
        "You are a task planner for a cross-device agent swarm.\n"
        "Decompose the user's request into a minimal, dependency-ordered DAG of subtasks.\n"
        "Rules:\n"
        "1. Select ONLY the agent(s) strictly required to accomplish the user's intent. "
        "Do NOT include camera, laptop, or mobile unless that device is actually needed.\n"
        "2. For local desktop/file search (e.g. finding a resume or file path), use ONLY "
        "laptop:find_file (with payload {\"query\": \"...\", \"scope\": \"desktop\"}) and never camera.\n"
        "3. Only include camera when document/image capture from webcam/OCR is requested or strictly necessary "
        "to obtain missing fields.\n"
        "4. If the user names a webcam/camera, or a connected/real/physical Android device, set "
        "\"require_real\": true on every subtask for that device. Do not leave those steps able to "
        "use a sample image or the mobile simulator.\n"
        "5. You MUST ONLY use agents and actions from this allowlist:\n"
        f"{json.dumps(allowed_spec, indent=2)}\n"
        f"{availability_note}"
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
    return _force_hardware_requirements(validate_plan(plan), user_request)


async def decompose_with_llm(
    user_request: str,
    llm: LLMProvider,
    agent_statuses: dict[str, str] | None = None,
) -> dict[str, Any]:
    prompt, system = _build_llm_prompt(user_request, agent_statuses=agent_statuses)
    raw = await llm.complete(prompt, system=system)
    return parse_llm_plan(raw, user_request)
