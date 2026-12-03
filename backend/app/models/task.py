import uuid
from datetime import datetime
from sqlalchemy import Column, String, DateTime, Text
from ..database import Base


def new_id():
    return str(uuid.uuid4())


class Task(Base):
    __tablename__ = "tasks"

    id = Column(String, primary_key=True, default=new_id)
    user_request = Column(Text, nullable=False)
    objective = Column(Text, nullable=True)
    status = Column(String, default="CREATED")  # CREATED,PLANNING,RUNNING,WAITING,VERIFYING,RETRYING,COMPLETED,FAILED,CANCELLED
    result = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)


class Subtask(Base):
    __tablename__ = "subtasks"

    id = Column(String, primary_key=True, default=new_id)
    task_id = Column(String, nullable=False)
    agent = Column(String, nullable=False)
    action = Column(String, nullable=False)
    status = Column(String, default="PENDING")  # PENDING,RUNNING,COMPLETED,FAILED,RETRYING
    depends_on = Column(Text, default="[]")  # JSON list of subtask ids
    input = Column(Text, nullable=True)
    output = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    retry_count = Column(String, default="0")
    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
