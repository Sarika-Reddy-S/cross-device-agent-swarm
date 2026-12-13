"""Structured JSON message schema shared by every agent over MQTT."""
import uuid
from datetime import datetime
from typing import Any, Optional, Literal
from pydantic import BaseModel, Field


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> str:
    return datetime.utcnow().isoformat() + "Z"


class TaskMessage(BaseModel):
    message_id: str = Field(default_factory=_uuid)
    dispatch_id: str = Field(default_factory=_uuid)
    task_id: str
    subtask_id: Optional[str] = None
    source_agent: str
    target_agent: str
    target_agent_id: Optional[str] = None
    action: str
    timestamp: str = Field(default_factory=_now)
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: Literal["low", "normal", "high"] = "normal"
    retry_count: int = 0


class ResultMessage(BaseModel):
    message_id: str = Field(default_factory=_uuid)
    dispatch_id: Optional[str] = None
    task_id: str
    subtask_id: Optional[str] = None
    agent: str
    agent_id: Optional[str] = None
    status: Literal["completed", "failed", "running"] = "completed"
    result: dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None
    timestamp: str = Field(default_factory=_now)


AgentStatus = Literal[
    "OFFLINE", "CONNECTING", "READY", "BUSY", "ERROR",
    "online", "offline", "busy",
]


class StatusMessage(BaseModel):
    agent_id: str
    agent_type: str
    status: AgentStatus
    capabilities: list[str] = Field(default_factory=list)
    current_task: Optional[str] = None
    last_seen: str = Field(default_factory=_now)
