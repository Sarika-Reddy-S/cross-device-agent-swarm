"""CRUD helpers for tasks/subtasks."""
from __future__ import annotations

import json
from datetime import datetime

from ..database import SessionLocal
from ..models.task import Task, Subtask

REQUIRED_STUDENT_FIELDS = ("name", "roll_number", "college", "branch")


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
        for t in plan["tasks"]:
            db.add(Subtask(
                id=t["id"], task_id=task_id, agent=t["agent"], action=t["action"],
                depends_on=json.dumps(t.get("depends_on", [])), status="PENDING",
            ))
        task = db.get(Task, task_id)
        task.objective = plan.get("objective")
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


def update_task_status(task_id: str, status: str, result: dict | None = None, error: str | None = None):
    db = SessionLocal()
    try:
        t = db.get(Task, task_id)
        if not t:
            return
        t.status = status
        t.updated_at = datetime.utcnow()
        if result is not None:
            t.result = json.dumps(result)
        if error is not None:
            t.error = error
        if status in ("COMPLETED", "FAILED", "CANCELLED"):
            t.completed_at = datetime.utcnow()
        db.commit()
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
        if fields.get("status") == "COMPLETED":
            s.completed_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()


def get_subtask(subtask_id: str) -> Subtask | None:
    db = SessionLocal()
    try:
        return db.get(Subtask, subtask_id)
    finally:
        db.close()
