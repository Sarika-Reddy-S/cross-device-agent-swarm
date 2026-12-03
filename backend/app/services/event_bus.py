"""In-process pub/sub used to push live events to WebSocket dashboard clients
and to persist them to the events table."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime

from ..database import SessionLocal
from ..models.event import EventLog


class EventBus:
    def __init__(self):
        self._subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)

    def subscribe(self, task_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers[task_id].append(q)
        return q

    def unsubscribe(self, task_id: str, q: asyncio.Queue):
        if q in self._subscribers.get(task_id, []):
            self._subscribers[task_id].remove(q)
        if not self._subscribers.get(task_id):
            self._subscribers.pop(task_id, None)

    async def emit(self, task_id: str, agent: str, event_type: str, message: str, level: str = "INFO"):
        payload = {
            "task_id": task_id, "agent": agent, "event_type": event_type,
            "message": message, "level": level,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        }
        db = SessionLocal()
        try:
            db.add(EventLog(task_id=task_id, agent=agent, level=level,
                             event_type=event_type, message=message))
            db.commit()
        finally:
            db.close()

        try:
            from . import task_service
            payload["task"] = task_service.get_task(task_id)
        except Exception:  # noqa: BLE001
            payload["task"] = None

        for q in list(self._subscribers.get(task_id, [])):
            await q.put(payload)


event_bus = EventBus()
