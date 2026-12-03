"""Point tests at an isolated SQLite file so they never collide with the
database the live dev server is using."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_agent_swarm.db")
os.environ.setdefault("DEMO_MODE", "true")
