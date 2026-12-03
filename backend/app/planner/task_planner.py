"""Public entrypoint used by the Master Agent: turns a user request into a
validated task graph."""
from __future__ import annotations

from .task_decomposer import decompose
from .action_planner import validate_plan


def plan_task(user_request: str) -> dict:
    plan = decompose(user_request)
    return validate_plan(plan)
