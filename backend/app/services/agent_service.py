"""Keeps the `agents` table in sync with StatusMessages published over MQTT,
and detects agents that have gone quiet (timeout -> offline)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from ..database import SessionLocal
from ..models.agent import AgentRecord

OFFLINE_TIMEOUT_SECONDS = 30
OFFLINE_STATUSES = {"OFFLINE", "offline"}


def upsert_status(payload: dict):
    db = SessionLocal()
    try:
        rec = db.get(AgentRecord, payload["agent_id"])
        if rec is None:
            rec = AgentRecord(id=payload["agent_id"], name=payload["agent_id"], type=payload["agent_type"])
            db.add(rec)
        rec.status = payload["status"]
        rec.capabilities = json.dumps(payload.get("capabilities", []))
        rec.current_task = payload.get("current_task")
        rec.last_seen = datetime.utcnow()
        db.commit()
    finally:
        db.close()


def list_agents() -> list[dict]:
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        out = []
        for rec in db.query(AgentRecord).all():
            status = rec.status
            if status not in OFFLINE_STATUSES and now - rec.last_seen > timedelta(seconds=OFFLINE_TIMEOUT_SECONDS):
                status = "OFFLINE"
            out.append({
                "id": rec.id, "name": rec.name, "type": rec.type, "status": status,
                "capabilities": json.loads(rec.capabilities or "[]"),
                "current_task": rec.current_task,
                "last_seen": rec.last_seen.isoformat() + "Z",
            })
        return out
    finally:
        db.close()


def get_agent(agent_id: str) -> dict | None:
    for a in list_agents():
        if a["id"] == agent_id:
            return a
    return None
