from datetime import datetime
from sqlalchemy import Column, String, DateTime, Text, Integer
from ..database import Base


class EventLog(Base):
    __tablename__ = "events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String, nullable=True)
    agent = Column(String, nullable=True)
    level = Column(String, default="INFO")
    event_type = Column(String, nullable=True)
    message = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)
