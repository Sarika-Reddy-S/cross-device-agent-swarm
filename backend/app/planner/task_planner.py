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
    validated = validate_plan(plan)
    validated.setdefault("planner_provider", "rule_based")
    return validated


async def plan_task_async(
    user_request: str,
    llm: LLMProvider | None = None,
    agent_statuses: dict[str, str] | None = None,
) -> dict:
    provider = llm or await get_llm_provider()
    fallback_reason: str | None = getattr(provider, "reason", None)

    if provider.name != "mock" and await provider.is_available():
        try:
            plan = await decompose_with_llm(user_request, provider, agent_statuses=agent_statuses)
            plan["planner_provider"] = provider.name
            if getattr(provider, "model", None):
                plan["planner_model"] = getattr(provider, "model")
            logger.info(
                "Planned task via LLM provider '%s' model='%s' (%d subtasks)",
                provider.name,
                getattr(provider, "model", "unknown"),
                len(plan["tasks"]),
            )
            return plan
        except Exception as exc:  # noqa: BLE001
            fallback_reason = str(exc)
            logger.warning("LLM planning failed (%s); falling back to rule-based planner", exc)
    elif provider.name != "mock":
        fallback_reason = getattr(provider, "last_error", None) or f"provider '{provider.name}' unavailable"
        logger.warning("LLM provider '%s' unavailable (%s); using rule-based planner", provider.name, fallback_reason)

    plan = plan_task(user_request)
    plan["planner_provider"] = "mock" if provider.name == "mock" else "rule_based_fallback"
    if fallback_reason:
        plan["planner_fallback_reason"] = fallback_reason
    return plan
