from datetime import datetime
from sqlalchemy import Column, String, DateTime, Float
from ..database import Base
from .task import new_id


class Execution(Base):
    __tablename__ = "executions"

    id = Column(String, primary_key=True, default=new_id)
    task_id = Column(String, nullable=False)
    subtask_id = Column(String, nullable=True)
    action = Column(String, nullable=False)
    agent = Column(String, nullable=False)
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    duration_ms = Column(Float, nullable=True)
    status = Column(String, default="running")
