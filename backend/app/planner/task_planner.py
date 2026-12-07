"""Public entrypoint used by the Master Agent: turns a user request into a
validated task graph, preferring the configured LLM provider when available
and falling back cleanly to deterministic rule-based decomposition."""
from __future__ import annotations

import logging

from .task_decomposer import decompose, decompose_with_llm
from .action_planner import validate_plan
from ..llm.llm_provider import LLMProvider, get_llm_provider

logger = logging.getLogger("planner")


def plan_task(user_request: str) -> dict:
    plan = decompose(user_request)
    return validate_plan(plan)


async def plan_task_async(
    user_request: str,
    llm: LLMProvider | None = None,
    agent_statuses: dict[str, str] | None = None,
) -> dict:
    provider = llm or await get_llm_provider()
    if provider.name != "mock" and await provider.is_available():
        try:
            plan = await decompose_with_llm(user_request, provider, agent_statuses=agent_statuses)
            logger.info("Planned task via LLM provider '%s' (%d subtasks)", provider.name, len(plan["tasks"]))
            return plan
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM planning failed (%s); falling back to rule-based planner", exc)
    return plan_task(user_request)
