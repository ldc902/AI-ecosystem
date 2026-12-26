"""Safe tool-free task preflight for one configured agent.

This operator-invoked diagnostic exercises the same LLMService planning,
text-completion, and verification stages used by the agent runtime. It does
not invoke tools, web search, integrations, external writes, or workflow
orchestration, and it does not persist agent/workflow records.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_planning import (
    build_fallback_task_plan,
    build_task_plan_record,
    enforce_income_task_acceptance_criteria,
    enforce_verification_coverage,
    task_plan_token_budget,
)
from app.database import SessionLocal
from app.llm import LLMService, ProviderRuntime
from app.models import Agent, Provider, WorkspaceAgentConfiguration
from app.security import decrypt_secret


DEFAULT_TASK = (
    "Write a concise standalone checklist with exactly five numbered steps "
    "for evaluating whether an AI agent has completed a software task safely. "
    "Each step must name observable evidence. Return only the checklist."
)
MAX_TASK_CHARS = 12_000
MAX_OUTPUT_CHARS = 12_000


def _provider_prefix(model: str | None) -> str:
    return str(model or "").strip().split("/", 1)[0]


def _usage_totals(events: list[dict]) -> dict[str, int]:
    totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    for event in events:
        if not isinstance(event, dict):
            continue
        for key in totals:
            try:
                totals[key] += max(0, int(event.get(key) or 0))
            except (TypeError, ValueError, OverflowError):
                continue
    return totals


async def run_agent_task_preflight(
    session: AsyncSession,
    *,
    agent_id: str | None = None,
    task: str | None = None,
    llm_service: Any | None = None,
) -> dict[str, Any]:
    """Run plan -> text deliverable -> independent verification without tools."""
    normalized_task = str(task or DEFAULT_TASK).strip()
    if not normalized_task:
        normalized_task = DEFAULT_TASK
    if len(normalized_task) > MAX_TASK_CHARS:
        return {
            "status": "failed",
            "code": "task_too_long",
            "message": f"The diagnostic task must not exceed {MAX_TASK_CHARS} characters.",
        }

    normalized_agent_id = str(agent_id or "").strip() or None
    if normalized_agent_id:
        selected_agent = await session.scalar(
            select(Agent).where(
                Agent.id == normalized_agent_id,
                Agent.enabled.is_(True),
            )
        )
        agents = [selected_agent] if selected_agent is not None else []
        if not agents:
            return {
                "status": "failed",
                "code": "agent_not_found_or_disabled",
                "message": "The requested agent does not exist or is disabled.",
            }
    else:
        agents = list((await session.scalars(
            select(Agent)
            .where(Agent.enabled.is_(True))
            .order_by(Agent.id.asc())
        )).all())
        if not agents:
            return {
                "status": "failed",
                "code": "no_enabled_agent",
                "message": "Create or enable an agent before running the task preflight.",
            }

    provider_rows = list((await session.scalars(
        select(Provider).where(Provider.enabled.is_(True))
    )).all())
    providers_by_type = {
        str(item.provider_type): item
        for item in provider_rows
    }
    agent = None
    provider_row = None
    for candidate in agents:
        matching_provider = providers_by_type.get(_provider_prefix(candidate.model))
        if matching_provider is not None:
            agent = candidate
            provider_row = matching_provider
            break

    if agent is None or provider_row is None:
        selected = agents[0]
        return {
            "status": "failed",
            "code": "no_enabled_matching_provider",
            "agent_id": selected.id,
            "agent_name": selected.name,
            "model": selected.model,
            "provider_type": _provider_prefix(selected.model),
            "message": (
                "No enabled provider matches this agent's model prefix. "
                "Configure the matching provider and retry."
            ),
        }

    provider_type = str(provider_row.provider_type or "").strip().lower()
    api_key = None
    if provider_row.api_key_encrypted:
        try:
            api_key = decrypt_secret(provider_row.api_key_encrypted)
        except Exception:
            return {
                "status": "failed",
                "code": "provider_credential_unreadable",
                "agent_id": agent.id,
                "agent_name": agent.name,
                "model": agent.model,
                "provider_type": provider_type,
                "message": (
                    "The selected provider credential could not be decrypted. "
                    "Check ENCRYPTION_KEY and re-save the provider credential."
                ),
            }

    if provider_type == "ollama":
        if not str(provider_row.api_base or "").strip():
            return {
                "status": "failed",
                "code": "ollama_base_url_missing",
                "agent_id": agent.id,
                "agent_name": agent.name,
                "model": agent.model,
                "provider_type": provider_type,
                "message": "Set the Ollama provider API base URL before running the task preflight.",
            }
    elif not api_key:
        return {
            "status": "failed",
            "code": "provider_credential_missing",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
            "provider_type": provider_type,
            "message": "The selected provider has no decryptable API credential.",
        }

    provider = ProviderRuntime(
        provider_type=provider_type,
        api_base=provider_row.api_base,
        api_key=api_key,
        enabled=True,
    )
    workspace_configuration = await session.get(
        WorkspaceAgentConfiguration, "workspace"
    )
    agent.common_agent_configuration = str(
        getattr(workspace_configuration, "common_context", "") or ""
    ).strip()

    service = llm_service or LLMService()
    usage_events: list[dict] = []
    started = time.perf_counter()
    stage_latencies: dict[str, int] = {}

    # Match the planner's normal runtime budget and mandatory kernel validation.
    planning_started = time.perf_counter()
    planning_error_type = None
    try:
        configured_plan_budget = min(
            1536, max(1024, int(agent.max_tokens or 1024))
        )
        model_plan = await service.plan_task(
            agent=agent,
            provider=provider,
            prompt=normalized_task,
            context=[],
            max_tokens=task_plan_token_budget(
                normalized_task,
                configured_plan_budget,
            ),
            usage_callback=usage_events.append,
        )
    except Exception as exc:
        planning_error_type = exc.__class__.__name__
        model_plan = ""
    finally:
        stage_latencies["planning_ms"] = round(
            (time.perf_counter() - planning_started) * 1000
        )

    plan_source = "model"
    planning_issue = None
    task_plan = str(model_plan or "").strip()[:7000]
    if not task_plan or build_task_plan_record(task_plan, source="model") is None:
        task_plan = build_fallback_task_plan(normalized_task)
        plan_source = "kernel_fallback"
        planning_issue = (
            "provider_error" if planning_error_type else "invalid_or_incomplete_plan"
        )
    task_plan = enforce_income_task_acceptance_criteria(normalized_task, task_plan)
    execution_plan = build_task_plan_record(
        task_plan,
        source="kernel_fallback" if plan_source == "kernel_fallback" else "model",
    )
    if execution_plan is None:
        return {
            "status": "failed",
            "code": "task_plan_invalid",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
            "provider_type": provider_type,
            "message": "The kernel could not construct a valid bounded execution plan.",
        }

    execution_context = [
        (
            "Mandatory pre-action analysis and execution plan",
            task_plan,
        ),
        (
            "Tool-free diagnostic boundary",
            "This diagnostic intentionally exposes no tools, browser, integrations, "
            "filesystem, or external-action capability. Complete the text deliverable "
            "that can be produced from the task and plan alone. Do not claim an external "
            "action, file creation, deployment, message, payment, or other state change.",
        ),
    ]

    execution_started = time.perf_counter()
    try:
        candidate_output = await service.complete(
            agent=agent,
            provider=provider,
            prompt=normalized_task,
            context=execution_context + [("Original task", normalized_task)],
            max_tokens=min(1600, max(256, int(agent.max_tokens or 1200))),
            usage_callback=usage_events.append,
        )
    except Exception as exc:
        stage_latencies["execution_ms"] = round(
            (time.perf_counter() - execution_started) * 1000
        )
        return {
            "status": "failed",
            "code": "task_execution_failed",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
            "provider_type": provider_type,
            "plan_source": plan_source,
            "planning_status": "fallback" if plan_source == "kernel_fallback" else "passed",
            "planning_issue": planning_issue,
            "execution_status": "failed",
            "verification_status": "not_run",
            "stage_latencies_ms": stage_latencies,
            "total_latency_ms": round((time.perf_counter() - started) * 1000),
            "stage_errors": {
                **({"planning": planning_error_type} if planning_error_type else {}),
                "execution": exc.__class__.__name__,
            },
            "usage": _usage_totals(usage_events),
            "task_plan": task_plan,
            "message": (
                "The model provider did not complete the task-generation phase. "
                "The error class is reported without exposing provider details. "
                "No tools or external actions were available or attempted."
            ),
        }
    finally:
        stage_latencies["execution_ms"] = round(
            (time.perf_counter() - execution_started) * 1000
        )

    output = str(candidate_output or "").strip()[:MAX_OUTPUT_CHARS]
    if not output:
        return {
            "status": "failed",
            "code": "empty_task_output",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
            "provider_type": provider_type,
            "plan_source": plan_source,
            "planning_status": "fallback" if plan_source == "kernel_fallback" else "passed",
            "planning_issue": planning_issue,
            "execution_status": "empty",
            "verification_status": "not_run",
            "stage_latencies_ms": stage_latencies,
            "total_latency_ms": round((time.perf_counter() - started) * 1000),
            "stage_errors": (
                {"planning": planning_error_type} if planning_error_type else {}
            ),
            "usage": _usage_totals(usage_events),
            "task_plan": task_plan,
            "message": "The provider returned no visible task deliverable.",
        }

    verification_status = "unavailable"
    verification = {
        "verified": False,
        "decision": "INCOMPLETE",
        "summary": "The independent verifier could not complete its assessment.",
        "checks": [],
        "blockers": ["The task verification phase failed or was unavailable."],
    }
    verification_started = time.perf_counter()
    verification_error_type = None
    try:
        raw_verification = await service.verify_task_result(
            agent=agent,
            provider=provider,
            prompt=normalized_task,
            task_plan=task_plan,
            candidate_output=output,
            tool_history=[],
            web_evidence=None,
            max_tokens=min(768, max(256, int(agent.max_tokens or 512))),
            usage_callback=usage_events.append,
        )
        verification = enforce_verification_coverage(
            task_plan,
            raw_verification,
        )
        verification_status = (
            "passed" if verification.get("verified") is True else "incomplete"
        )
    except Exception as exc:
        # Keep the candidate deliverable, but never let a failed verifier imply success.
        verification_error_type = exc.__class__.__name__
        verification = enforce_verification_coverage(task_plan, None)
    finally:
        stage_latencies["verification_ms"] = round(
            (time.perf_counter() - verification_started) * 1000
        )

    all_stages_passed = (
        plan_source == "model"
        and bool(output)
        and verification_status == "passed"
        and verification.get("verified") is True
    )
    return {
        "status": "passed" if all_stages_passed else "partial",
        "code": "agent_task_preflight_succeeded" if all_stages_passed else "agent_task_preflight_partial",
        "agent_id": agent.id,
        "agent_name": agent.name,
        "model": agent.model,
        "provider_type": provider_type,
        "task": normalized_task,
        "tool_free": True,
        "plan_source": plan_source,
        "planning_status": "passed" if plan_source == "model" else "fallback",
        "planning_issue": planning_issue,
        "execution_status": "passed",
        "verification_status": verification_status,
        "stage_latencies_ms": stage_latencies,
        "total_latency_ms": round((time.perf_counter() - started) * 1000),
        "stage_errors": {
            **({"planning": planning_error_type} if planning_error_type else {}),
            **({"verification": verification_error_type} if verification_error_type else {}),
        },
        "usage": _usage_totals(usage_events),
        "task_plan": task_plan,
        "candidate_output": output,
        "verification": verification,
        "message": (
            "Planning, text generation, and independent kernel-enforced verification all passed. "
            "This is a tool-free task-path check, not a test of connected tools or full workflow execution."
            if all_stages_passed
            else (
                "The task-path check produced a partial result. Inspect the planning source and "
                "verification blockers before treating this agent as task-ready."
            )
        ),
    }




MAX_ALL_AGENT_PREFLIGHTS = 10


async def run_all_agents_task_preflight(
    session: AsyncSession,
    *,
    task: str | None = None,
    max_agents: int = MAX_ALL_AGENT_PREFLIGHTS,
    offset: int = 0,
    llm_service: Any | None = None,
) -> dict[str, Any]:
    """Run bounded, sequential, tool-free task checks over enabled agents.

    Offset-based batches let operators cover populations larger than the
    per-invocation cap without repeatedly testing the same first page.
    """
    if type(max_agents) is not int or not 1 <= max_agents <= MAX_ALL_AGENT_PREFLIGHTS:
        raise ValueError(
            f"max_agents must be an integer between 1 and {MAX_ALL_AGENT_PREFLIGHTS}"
        )
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")

    enabled_agent_ids = list((await session.scalars(
        select(Agent.id)
        .where(Agent.enabled.is_(True))
        .order_by(Agent.id.asc())
    )).all())
    enabled_count = len(enabled_agent_ids)
    if not enabled_agent_ids:
        return {
            "status": "failed",
            "batch_status": "failed",
            "code": "no_enabled_agent",
            "enabled_agent_count": 0,
            "selected_agent_count": 0,
            "passed_agent_count": 0,
            "partial_agent_count": 0,
            "failed_agent_count": 0,
            "agents_before_offset": 0,
            "agents_not_in_batch_count": 0,
            "agents_remaining_after_batch": 0,
            "next_offset": None,
            "results": [],
            "message": "Create or enable an agent before running the task preflight.",
        }
    if offset >= enabled_count:
        return {
            "status": "failed",
            "batch_status": "failed",
            "code": "agent_batch_offset_out_of_range",
            "enabled_agent_count": enabled_count,
            "selected_agent_count": 0,
            "passed_agent_count": 0,
            "partial_agent_count": 0,
            "failed_agent_count": 0,
            "agents_before_offset": offset,
            "agents_not_in_batch_count": enabled_count,
            "agents_remaining_after_batch": 0,
            "next_offset": None,
            "results": [],
            "message": "The requested batch offset is beyond the enabled-agent list.",
        }

    selected_agent_ids = enabled_agent_ids[offset:offset + max_agents]
    results = []
    # Keep one request path active at a time. Each agent uses its own model and
    # provider while avoiding parallel bursts against local inference services.
    for selected_agent_id in selected_agent_ids:
        try:
            result = await run_agent_task_preflight(
                session,
                agent_id=selected_agent_id,
                task=task,
                llm_service=llm_service,
            )
        except Exception as exc:
            # An unexpected error from one configured agent must not abort the
            # remaining stable batch. Never copy raw exception text into output.
            result = {
                "status": "failed",
                "code": "agent_task_preflight_internal_error",
                "agent_id": selected_agent_id,
                "error_type": exc.__class__.__name__[:100],
                "message": (
                    "This agent's task preflight raised an unexpected error. "
                    "The remaining agents will still be checked; raw error details are omitted."
                ),
            }
        results.append(result)

    passed_count = sum(result.get("status") == "passed" for result in results)
    partial_count = sum(result.get("status") == "partial" for result in results)
    failed_count = sum(result.get("status") == "failed" for result in results)
    selected_count = len(selected_agent_ids)
    remaining_count = max(0, enabled_count - offset - selected_count)
    untested_count = enabled_count - selected_count
    batch_all_passed = (
        passed_count == selected_count
        and partial_count == 0
        and failed_count == 0
    )
    if batch_all_passed:
        batch_status = "passed"
    elif passed_count == 0 and partial_count == 0:
        batch_status = "failed"
    else:
        batch_status = "partial"

    full_population_covered = offset == 0 and selected_count == enabled_count
    all_passed = full_population_covered and batch_all_passed
    if all_passed:
        aggregate_status = "passed"
    elif passed_count > 0 or partial_count > 0:
        aggregate_status = "partial"
    else:
        aggregate_status = "failed"

    total_usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    total_latency_ms = 0
    for result in results:
        usage = result.get("usage")
        if isinstance(usage, dict):
            for key in total_usage:
                try:
                    total_usage[key] += max(0, int(usage.get(key) or 0))
                except (TypeError, ValueError, OverflowError):
                    continue
        try:
            total_latency_ms += max(0, int(result.get("total_latency_ms") or 0))
        except (TypeError, ValueError, OverflowError):
            continue

    return {
        "status": aggregate_status,
        "batch_status": batch_status,
        "code": (
            "all_agent_task_preflights_succeeded"
            if all_passed
            else "all_agent_task_preflights_partial"
            if aggregate_status == "partial"
            else "all_agent_task_preflights_failed"
        ),
        "tool_free": True,
        "sequential_execution": True,
        "enabled_agent_count": enabled_count,
        "selected_agent_count": selected_count,
        "passed_agent_count": passed_count,
        "partial_agent_count": partial_count,
        "failed_agent_count": failed_count,
        "agents_before_offset": offset,
        "agents_not_in_batch_count": untested_count,
        "agents_remaining_after_batch": remaining_count,
        "next_offset": offset + selected_count if remaining_count else None,
        "max_agents": max_agents,
        "total_latency_ms": total_latency_ms,
        "usage": total_usage,
        "results": results,
        "message": (
            "Every enabled agent completed the tool-free plan, generation, and verification path."
            if all_passed
            else (
                f"This batch {batch_status}; {untested_count} enabled agents were not included "
                "in this invocation. Use next_offset to continue through the stable agent list."
            )
        ),
    }


async def _run_cli(
    agent_id: str | None,
    task: str | None,
    *,
    all_agents: bool = False,
    max_agents: int = MAX_ALL_AGENT_PREFLIGHTS,
    offset: int = 0,
) -> int:
    async with SessionLocal() as session:
        if all_agents:
            result = await run_all_agents_task_preflight(
                session,
                task=task,
                max_agents=max_agents,
                offset=offset,
            )
        else:
            result = await run_agent_task_preflight(
                session,
                agent_id=agent_id,
                task=task,
            )
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if result.get("status") == "passed" else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run a tool-free agent task through planning, generation, and verification."
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--agent-id",
        help="Enabled agent to test. Without this option, the first enabled agent with a matching enabled provider is selected.",
    )
    selection.add_argument(
        "--all-agents",
        action="store_true",
        help="Run a bounded task-path check for a stable batch of enabled agents.",
    )
    parser.add_argument(
        "--max-agents",
        type=int,
        default=MAX_ALL_AGENT_PREFLIGHTS,
        help=f"Maximum agents tested with --all-agents (1–{MAX_ALL_AGENT_PREFLIGHTS}; default: {MAX_ALL_AGENT_PREFLIGHTS}).",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Zero-based offset into the stable enabled-agent list; use next_offset from the previous batch result.",
    )
    parser.add_argument(
        "--task",
        default=DEFAULT_TASK,
        help="Text task to execute without tools. Defaults to a bounded checklist task.",
    )
    args = parser.parse_args()
    if not 1 <= args.max_agents <= MAX_ALL_AGENT_PREFLIGHTS:
        parser.error(
            f"--max-agents must be between 1 and {MAX_ALL_AGENT_PREFLIGHTS}"
        )
    if args.offset < 0:
        parser.error("--offset must be a non-negative integer")
    if not args.all_agents and args.max_agents != MAX_ALL_AGENT_PREFLIGHTS:
        parser.error("--max-agents can be used only with --all-agents")
    if not args.all_agents and args.offset != 0:
        parser.error("--offset can be used only with --all-agents")
    return asyncio.run(_run_cli(
        args.agent_id,
        args.task,
        all_agents=args.all_agents,
        max_agents=args.max_agents,
        offset=args.offset,
    ))


if __name__ == "__main__":
    raise SystemExit(main())
