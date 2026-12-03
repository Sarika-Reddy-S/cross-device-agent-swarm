"""SQLAlchemy engine/session setup. SQLite for dev; DATABASE_URL is swappable for Postgres."""
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, declarative_base
from .config import settings


def _resolve_database_url(url: str) -> str:
    """Pin relative SQLite files to the backend directory so task history
    does not silently move (or look empty) when the process CWD changes."""
    if not url.startswith("sqlite:///"):
        return url
    raw = url[len("sqlite:///"):]
    if raw.startswith(":memory:"):
        return url
    path = Path(raw)
    if not path.is_absolute():
        backend_dir = Path(__file__).resolve().parent.parent
        path = (backend_dir / raw).resolve()
    return "sqlite:///" + path.as_posix()


DATABASE_URL = _resolve_database_url(settings.database_url)
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
if DATABASE_URL.startswith("sqlite"):
    connect_args["timeout"] = 30
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragma(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Create missing tables only. Never drop or recreate existing data."""
    from .models import task, agent, execution, event  # noqa: F401
    Base.metadata.create_all(bind=engine)
