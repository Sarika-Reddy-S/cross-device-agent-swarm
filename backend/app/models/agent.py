from datetime import datetime
from sqlalchemy import Column, String, DateTime, Text
from ..database import Base


class AgentRecord(Base):
    __tablename__ = "agents"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    type = Column(String, nullable=False)  # master, camera, laptop, mobile
    status = Column(String, default="offline")  # online, offline, busy
    capabilities = Column(Text, default="[]")
    current_task = Column(String, nullable=True)
    last_seen = Column(DateTime, default=datetime.utcnow)
