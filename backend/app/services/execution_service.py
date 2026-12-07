"""Tracks per-action Execution rows for latency/performance metrics."""
from __future__ import annotations

from datetime import datetime

from ..database import SessionLocal
from ..models.execution import Execution


def start_execution(task_id: str, subtask_id: str, agent: str, action: str) -> str:
    db = SessionLocal()
    try:
        ex = Execution(task_id=task_id, subtask_id=subtask_id, agent=agent, action=action, status="running")
        db.add(ex)
        db.commit()
        db.refresh(ex)
        return ex.id
    finally:
        db.close()


def finish_execution(execution_id: str, status: str):
    db = SessionLocal()
    try:
        ex = db.get(Execution, execution_id)
        if not ex:
            return
        ex.completed_at = datetime.utcnow()
        ex.status = status
        ex.duration_ms = (ex.completed_at - ex.started_at).total_seconds() * 1000
        db.commit()
    finally:
        db.close()


def _last_ocr_summary(db) -> dict | None:
    import json
    from ..models.task import Subtask

    rows = (
        db.query(Subtask)
        .filter(Subtask.agent == "camera", Subtask.output.isnot(None))
        .order_by(Subtask.completed_at.desc(), Subtask.created_at.desc())
        .limit(10)
        .all()
    )
    for row in rows:
        try:
            out = json.loads(row.output) if row.output else None
        except (TypeError, ValueError):
            continue
        if isinstance(out, dict) and "confidence" in out:
            return {
                "confidence": out.get("confidence"),
                "engine": out.get("ocr_engine"),
                "ocr_mode": out.get("ocr_mode"),
            }
    return None


def metrics_summary() -> dict:
    db = SessionLocal()
    try:
        rows = db.query(Execution).all()
        total = len(rows)
        completed = [r for r in rows if r.status == "completed"]
        failed = [r for r in rows if r.status == "failed"]
        durations = [r.duration_ms for r in rows if r.duration_ms]
        avg = sum(durations) / len(durations) if durations else 0.0
        return {
            "total_actions": total,
            "completed": len(completed),
            "failed": len(failed),
            "success_rate": (len(completed) / total) if total else 0.0,
            "avg_latency_ms": round(avg, 2),
            "last_ocr": _last_ocr_summary(db),
        }
    finally:
        db.close()
