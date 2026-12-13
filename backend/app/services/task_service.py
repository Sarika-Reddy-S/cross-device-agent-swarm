"""CRUD helpers and state transition guards for tasks/subtasks."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from ..database import SessionLocal
from ..models.task import Task, Subtask
from ..models.execution import Execution

logger = logging.getLogger("services.task")

REQUIRED_STUDENT_FIELDS = ("name", "roll_number", "college", "branch")
TERMINAL_TASK_STATUSES = {"COMPLETED", "FAILED", "CANCELLED"}
VALID_TASK_TRANSITIONS: dict[str, set[str]] = {
    "CREATED": {"PLANNING", "RUNNING", "FAILED", "CANCELLED"},
    "PLANNING": {"RUNNING", "FAILED", "CANCELLED"},
    "RUNNING": {"VERIFYING", "FAILED", "CANCELLED"},
    "VERIFYING": {"COMPLETED", "FAILED", "CANCELLED"},
    "COMPLETED": set(),
    "FAILED": set(),
    "CANCELLED": set(),
}


def _loads(raw):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None


def create_task(user_request: str) -> Task:
    db = SessionLocal()
    try:
        t = Task(user_request=user_request, status="CREATED")
        db.add(t)
        db.commit()
        db.refresh(t)
        return t
    finally:
        db.close()


def create_subtasks(task_id: str, plan: dict):
    db = SessionLocal()
    try:
        task = db.get(Task, task_id)
        if not task or task.status in TERMINAL_TASK_STATUSES:
            return
        for t in plan["tasks"]:
            initial_input = json.dumps(t["payload"]) if isinstance(t.get("payload"), dict) and t.get("payload") else None
            db.add(Subtask(
                id=t["id"], task_id=task_id, agent=t["agent"], action=t["action"],
                depends_on=json.dumps(t.get("depends_on", [])), status="PENDING",
                input=initial_input,
            ))
        task.objective = plan.get("objective")
        if "PLANNING" in VALID_TASK_TRANSITIONS.get(task.status, set()):
            task.status = "PLANNING"
        task.updated_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()


def _serialize_task(t: Task, subtasks: list[Subtask]) -> dict:
    serialized_subtasks = []
    extracted = {}
    mobile_payload = None
    mobile_form = None
    verification = None
    camera_mode = None
    ocr_mode = None
    mobile_mode = None
    screenshots: list[str] = []
    screenshot_root = (Path(__file__).resolve().parents[2] / "screenshots").resolve()
    for s in subtasks:
        output = _loads(s.output)
        inp = _loads(s.input)
        serialized_subtasks.append({
            "id": s.id, "agent": s.agent, "action": s.action, "status": s.status,
            "depends_on": _loads(s.depends_on) or [],
            "input": inp,
            "output": output,
            "error": s.error, "retry_count": s.retry_count,
        })
        if isinstance(output, dict):
            for key in ("image_path", "screenshot", "before_screenshot", "after_screenshot"):
                raw_path = output.get(key)
                if isinstance(raw_path, str) and raw_path:
                    p = Path(raw_path)
                    if p.is_file() and p.resolve().parent == screenshot_root and p.name not in screenshots:
                        screenshots.append(p.name)
        if s.agent == "camera" and output:
            extracted = output.get("fields") or extracted
            camera_mode = output.get("mode") or camera_mode
            ocr_mode = output.get("ocr_mode") or ocr_mode
        if s.action == "fill_student_form":
            mobile_payload = inp
            if output:
                mobile_form = output.get("form_fields") or output.get("fields_entered")
                mobile_mode = output.get("mode") or mobile_mode
        if s.action == "verify_submission" and output:
            verification = output
            mobile_mode = output.get("mode") or mobile_mode
    return {
        "id": t.id, "user_request": t.user_request, "objective": t.objective,
        "status": t.status, "result": _loads(t.result),
        "error": t.error,
        "created_at": t.created_at.isoformat() + "Z" if t.created_at else None,
        "updated_at": t.updated_at.isoformat() + "Z" if t.updated_at else None,
        "completed_at": t.completed_at.isoformat() + "Z" if t.completed_at else None,
        "subtasks": serialized_subtasks,
        "extracted_fields": extracted,
        "mobile_payload": mobile_payload,
        "mobile_form_state": mobile_form,
        "verification_result": verification,
        "screenshots": screenshots,
        "execution_modes": {
            "camera": camera_mode,
            "ocr": ocr_mode,
            "mobile": mobile_mode,
        },
    }


def get_task(task_id: str) -> dict | None:
    db = SessionLocal()
    try:
        t = db.get(Task, task_id)
        if not t:
            return None
        subtasks = db.query(Subtask).filter(Subtask.task_id == task_id).all()
        return _serialize_task(t, subtasks)
    finally:
        db.close()


def list_tasks() -> list[dict]:
    db = SessionLocal()
    try:
        return [
            {"id": t.id, "user_request": t.user_request, "status": t.status,
             "created_at": t.created_at.isoformat() + "Z" if t.created_at else None}
            for t in db.query(Task).order_by(Task.created_at.desc()).all()
        ]
    finally:
        db.close()


def update_task_status(task_id: str, status: str, result: dict | None = None, error: str | None = None) -> bool:
    db = SessionLocal()
    try:
        t = db.get(Task, task_id)
        if not t:
            return False
        if t.status in TERMINAL_TASK_STATUSES:
            return False
        if status != t.status and status not in VALID_TASK_TRANSITIONS.get(t.status, set()):
            logger.warning("Ignoring invalid task transition %s -> %s for task %s", t.status, status, task_id)
            return False
        t.status = status
        t.updated_at = datetime.utcnow()
        if result is not None:
            t.result = json.dumps(result)
        if error is not None:
            t.error = error
        if status in TERMINAL_TASK_STATUSES:
            t.completed_at = datetime.utcnow()
        db.commit()
        return True
    finally:
        db.close()


def update_subtask(subtask_id: str, **fields):
    db = SessionLocal()
    try:
        s = db.get(Subtask, subtask_id)
        if not s:
            return
        for k, v in fields.items():
            if k in ("output", "input") and v is not None and not isinstance(v, str):
                v = json.dumps(v)
            setattr(s, k, v)
        if fields.get("status") in ("COMPLETED", "FAILED", "CANCELLED"):
            s.completed_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()


def cancel_pending_subtasks(task_id: str, error: str = "cancelled by user"):
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        subtasks = db.query(Subtask).filter(Subtask.task_id == task_id).all()
        for s in subtasks:
            if s.status in ("PENDING", "RUNNING", "RETRYING"):
                s.status = "CANCELLED"
                if not s.error:
                    s.error = error
                s.completed_at = now
        execs = db.query(Execution).filter(Execution.task_id == task_id, Execution.status == "running").all()
        for ex in execs:
            ex.status = "cancelled"
            ex.completed_at = now
            ex.duration_ms = (now - ex.started_at).total_seconds() * 1000
        db.commit()
    finally:
        db.close()


def fail_orphaned_tasks(reason: str = "interrupted by server shutdown") -> int:
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        active = db.query(Task).filter(Task.status.notin_(list(TERMINAL_TASK_STATUSES))).all()
        count = 0
        for t in active:
            t.status = "FAILED"
            t.error = reason
            t.updated_at = now
            t.completed_at = now
            count += 1
            for s in db.query(Subtask).filter(Subtask.task_id == t.id).all():
                if s.status in ("PENDING", "RUNNING", "RETRYING"):
                    s.status = "FAILED"
                    s.error = reason
                    s.completed_at = now
            for ex in db.query(Execution).filter(Execution.task_id == t.id, Execution.status == "running").all():
                ex.status = "failed"
                ex.completed_at = now
                ex.duration_ms = (now - ex.started_at).total_seconds() * 1000
        db.commit()
        return count
    finally:
        db.close()


def get_subtask(subtask_id: str) -> Subtask | None:
    db = SessionLocal()
    try:
        return db.get(Subtask, subtask_id)
    finally:
        db.close()
