"""Operator-invoked, read-only tool-dispatch preflight for configured agents.

The diagnostic executes one normal orchestrator run with a server-enforced
single-tool allowlist containing only list_workspace_products. It disables
web research, connected workflow edges, delegation, and all other tool routes.
It persists a normal run/verification/action audit record, but does not modify
workspace products or invoke external services. The explicit kernel route
bypasses model tool selection, so this checks dispatcher execution rather than
the provider's function-call selection quality.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal
from app.integration_permissions import (
    integration_operation_details,
    is_github_oauth_integration,
    is_google_workspace_oauth_integration,
)
from app.models import (
    Agent, AgentExecution, AgentIntegrationAccess, AgentToolAction,
    IntegrationConnection, Provider, WorkspaceOAuthAccount,
)
from app.orchestrator import AgentOrchestrator
from app.schemas import RunCreate
from app.security import decrypt_secret


DEFAULT_TASK = (
    "OPERATOR-INITIATED READ-ONLY TOOL PREFLIGHT. "
    "Call list_workspace_products exactly once with limit=5. "
    "Do not read or write product files. Do not create, change, publish, or delete products. "
    "Do not execute PowerShell, shell commands, code, or any sandbox action. "
    "Do not call external services, browsers, connectors, email, financial, payment, or publishing tools. "
    "Return the exact result from list_workspace_products without adding or inferring product details."
)
MAX_ALL_AGENT_TOOL_PREFLIGHTS = 3


def _provider_prefix(model: str | None) -> str:
    return str(model or "").strip().split("/", 1)[0]


def _failure(
    *,
    code: str,
    message: str,
    agent: Agent | None = None,
    provider_type: str | None = None,
    error_type: str | None = None,
    duration_ms: int = 0,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "failed",
        "code": code,
        "message": message,
        "duration_ms": max(0, int(duration_ms)),
    }
    if agent is not None:
        result.update({
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
        })
    if provider_type:
        result["provider_type"] = provider_type
    if error_type:
        result["error_type"] = error_type[:100]
    return result


def _stored_credential_state(\n    integration: IntegrationConnection,\n    *,\n    providers_by_type: dict[str, Provider],\n    oauth_accounts_by_provider: dict[str, WorkspaceOAuthAccount],\n) -> str:\n    \"\"\"Check local credential availability without returning credential material.\"\"\"\n    connector_type = str(integration.connector_type or \"\").strip().lower()\n    auth_type = str(integration.auth_type or \"none\").strip().lower()\n\n    if connector_type == \"builtin\":\n        # Native service eligibility is computed from its provider configuration\n        # when the Tools inventory is synchronized.\n        return \"provider_backed\"\n    if is_google_workspace_oauth_integration(integration):\n        account = oauth_accounts_by_provider.get(\"google\")\n        if account is None:\n            return \"missing\"\n        try:\n            document = json.loads(decrypt_secret(account.credential_encrypted) or \"{}\")\n        except (ValueError, TypeError, RuntimeError):\n            return \"unreadable\"\n        return \"available\" if isinstance(document, dict) and document.get(\"refresh_token\") else \"incomplete\"\n    if is_github_oauth_integration(integration):\n        provider = providers_by_type.get(\"github\")\n        if provider is None or not provider.enabled or not provider.api_key_encrypted:\n            return \"missing\"\n        try:\n            return \"available\" if decrypt_secret(provider.api_key_encrypted) else \"incomplete\"\n        except (ValueError, TypeError, RuntimeError):\n            return \"unreadable\"\n    if auth_type in {\"\", \"none\"}:\n        return \"not_required\"\n    if not integration.credential_encrypted:\n        return \"missing\"\n    try:\n        return \"available\" if decrypt_secret(integration.credential_encrypted) else \"incomplete\"\n    except (ValueError, TypeError, RuntimeError):\n        return \"unreadable\"\n\n\nasync def summarize_agent_integration_readiness(\n    session: AsyncSession,\n    *,\n    agent_id: str,\n    max_integrations: int = 100,\n) -> dict[str, Any]:\n    \"\"\"Report saved connector configuration and grants for one agent.\n\n    This is intentionally a local-only inventory check: it performs no network\n    requests, refreshes no tokens, changes no grants, and invokes no tool.\n    \"\"\"\n    if type(max_integrations) is not int or not 1 <= max_integrations <= 500:\n        raise ValueError(\"max_integrations must be an integer from 1 to 500\")\n\n    total_count = int(await session.scalar(\n        select(func.count(IntegrationConnection.id))\n    ) or 0)\n    integrations = list((await session.scalars(\n        select(IntegrationConnection)\n        .order_by(IntegrationConnection.name.asc(), IntegrationConnection.id.asc())\n        .limit(max_integrations)\n    )).all())\n    if not integrations:\n        return {\n            \"status\": \"none_configured\",\n            \"assessment_scope\": \"saved_configuration_and_agent_grants_only\",\n            \"external_connectivity_tested\": False,\n            \"write_actions_executed\": False,\n            \"credential_material_returned\": False,\n            \"integration_count\": 0,\n            \"ready_count\": 0,\n            \"blocked_count\": 0,\n            \"has_more_integrations\": total_count > 0,\n            \"integrations\": [],\n            \"message\": \"No connector records are configured for this agent's workspace.\",\n        }\n\n    access_rows = list((await session.scalars(\n        select(AgentIntegrationAccess).where(\n            AgentIntegrationAccess.agent_id == agent_id,\n            AgentIntegrationAccess.integration_id.in_([item.id for item in integrations]),\n        )\n    )).all())\n    access_by_integration = {item.integration_id: item for item in access_rows}\n    provider_rows = list((await session.scalars(select(Provider))).all())\n    providers_by_type = {\n        str(item.provider_type or \"\").strip().lower(): item\n        for item in provider_rows\n    }\n    oauth_rows = list((await session.scalars(select(WorkspaceOAuthAccount))).all())\n    oauth_accounts_by_provider = {\n        str(item.provider or \"\").strip().lower(): item\n        for item in oauth_rows\n    }\n\n    reports: list[dict[str, Any]] = []\n    for integration in integrations:\n        reasons: list[str] = []\n        try:\n            operations = integration_operation_details(integration)\n        except (TypeError, ValueError, RuntimeError):\n            operations = []\n            reasons.append(\"connector_configuration_invalid\")\n\n        access = access_by_integration.get(integration.id)\n        allowed = set(access.allowed_operations or []) if access is not None else set()\n        allowed_write = set(access.allowed_write_operations or []) if access is not None else set()\n        allow_all_operations = \"*\" in allowed\n        allow_all_writes = \"*\" in allowed_write\n        authorized_reads = [\n            item[\"operation_id\"]\n            for item in operations\n            if item.get(\"permission\") == \"read\"\n            and (allow_all_operations or item[\"operation_id\"] in allowed)\n        ]\n        authorized_writes = [\n            item[\"operation_id\"]\n            for item in operations\n            if item.get(\"permission\") != \"read\"\n            and access is not None\n            and bool(access.allow_write)\n            and (allow_all_operations or item[\"operation_id\"] in allowed)\n            and (allow_all_writes or item[\"operation_id\"] in allowed_write)\n        ]\n        unapproved_writes = [\n            item[\"operation_id\"]\n            for item in operations\n            if item.get(\"permission\") != \"read\"\n            and (allow_all_operations or item[\"operation_id\"] in allowed)\n            and item[\"operation_id\"] not in authorized_writes\n        ]\n\n        credential_state = _stored_credential_state(\n            integration,\n            providers_by_type=providers_by_type,\n            oauth_accounts_by_provider=oauth_accounts_by_provider,\n        )\n        if not integration.enabled:\n            reasons.append(\"integration_disabled\")\n        if str(integration.connection_status or \"\").lower() != \"connected\":\n            reasons.append(\"connection_not_confirmed\")\n        if not operations:\n            reasons.append(\"no_supported_operations_discovered\")\n        if access is None or not allowed:\n            reasons.append(\"agent_operations_not_granted\")\n        if credential_state in {\"missing\", \"incomplete\", \"unreadable\"}:\n            reasons.append(\"credential_\" + credential_state)\n        if not authorized_reads and not authorized_writes:\n            reasons.append(\"no_authorized_operations_available\")\n\n        unique_reasons = list(dict.fromkeys(reasons))\n        reports.append({\n            \"integration_id\": integration.id,\n            \"name\": integration.name,\n            \"connector_type\": integration.connector_type,\n            \"enabled\": bool(integration.enabled),\n            \"connection_status\": integration.connection_status,\n            \"credential_state\": credential_state,\n            \"operation_count\": len(operations),\n            \"authorized_read_operation_count\": len(authorized_reads),\n            \"authorized_write_operation_count\": len(authorized_writes),\n            \"write_operations_requiring_owner_grant_count\": len(unapproved_writes),\n            \"read_operation_ids\": authorized_reads[:50],\n            \"write_operation_ids\": authorized_writes[:50],\n            \"readiness_status\": \"ready\" if not unique_reasons else \"blocked\",\n            \"blockers\": unique_reasons,\n        })\n\n    ready_count = sum(item[\"readiness_status\"] == \"ready\" for item in reports)\n    blocked_count = len(reports) - ready_count\n    status = \"ready\" if blocked_count == 0 else \"partial\" if ready_count else \"blocked\"\n    return {\n        \"status\": status,\n        \"assessment_scope\": \"saved_configuration_and_agent_grants_only\",\n        \"external_connectivity_tested\": False,\n        \"write_actions_executed\": False,\n        \"credential_material_returned\": False,\n        \"integration_count\": len(reports),\n        \"ready_count\": ready_count,\n        \"blocked_count\": blocked_count,\n        \"has_more_integrations\": total_count > len(reports),\n        \"integrations\": reports,\n        \"message\": (\n            \"Every listed connector has saved configuration and at least one authorized operation. \"\n            \"Remote service reachability is not tested.\"\n            if status == \"ready\"\n            else \"Review the per-connector blockers before relying on external tool access. \"\n            \"This local-only report does not test remote service reachability.\"\n        ),\n    }\n\n\nasync def run_agent_tool_preflight(
    session: AsyncSession,
    *,
    agent_id: str | None = None,
    model_tool_selection: bool = False,
    llm_service: Any | None = None,
) -> dict[str, Any]:
    """Execute a one-agent, single-tool orchestrator diagnostic."""
    started = time.perf_counter()
    normalized_agent_id = str(agent_id or "").strip() or None
    if normalized_agent_id:
        agent = await session.scalar(
            select(Agent).where(
                Agent.id == normalized_agent_id,
                Agent.enabled.is_(True),
            )
        )
        if agent is None:
            return _failure(
                code="agent_not_found_or_disabled",
                message="The requested agent does not exist or is disabled.",
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
        candidates = [agent]
    else:
        candidates = list((await session.scalars(
            select(Agent)
            .where(Agent.enabled.is_(True))
            .order_by(Agent.id.asc())
        )).all())
        if not candidates:
            return _failure(
                code="no_enabled_agent",
                message="Create or enable an agent before running the tool preflight.",
                duration_ms=round((time.perf_counter() - started) * 1000),
            )

    enabled_provider_types = set((await session.scalars(
        select(Provider.provider_type).where(Provider.enabled.is_(True))
    )).all())
    selected_agent = next(
        (candidate for candidate in candidates
         if _provider_prefix(candidate.model) in enabled_provider_types),
        None,
    )
    if selected_agent is None:
        selected_agent = candidates[0]
        return _failure(
            code="no_enabled_matching_provider",
            message="No enabled provider matches the selected agent's model prefix.",
            agent=selected_agent,
            provider_type=_provider_prefix(selected_agent.model),
            duration_ms=round((time.perf_counter() - started) * 1000),
        )

    orchestrator = AgentOrchestrator(llm_service) if llm_service is not None else AgentOrchestrator()
    request = RunCreate(
        agent_ids=[selected_agent.id],
        agent_queries={selected_agent.id: DEFAULT_TASK},
        connections=[],
        allow_auto_spawn=False,
        operating_mode="unsupervised",
    )
    try:
        run = await orchestrator.execute(
            session,
            request,
            tool_preflight_mode=True,
            model_tool_preflight_mode=model_tool_selection,
        )
    except Exception as exc:
        return _failure(
            code="orchestrator_execution_failed",
            message="The bounded read-only tool-dispatch run did not complete. Inspect the recorded run history for details.",
            agent=selected_agent,
            provider_type=_provider_prefix(selected_agent.model),
            error_type=exc.__class__.__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )

    actions = list((await session.scalars(
        select(AgentToolAction)
        .where(AgentToolAction.run_id == run.id)
        .order_by(AgentToolAction.created_at.asc(), AgentToolAction.id.asc())
    )).all())
    step = await session.scalar(
        select(AgentExecution)
        .where(
            AgentExecution.run_id == run.id,
            AgentExecution.agent_id == selected_agent.id,
            AgentExecution.phase == "work",
        )
        .order_by(AgentExecution.created_at.desc())
        .limit(1)
    )
    verification = (
        (step.execution_plan or {}).get("verification")
        if step is not None and isinstance(step.execution_plan, dict)
        else None
    )
    verification = verification if isinstance(verification, dict) else {}
    verification_status = str(verification.get("status") or "not_recorded")
    verification_passed = (
        verification_status == "verified"
        and verification.get("verified") is True
        and verification.get("decision") == "VERIFIED"
    )

    expected_action = (
        len(actions) == 1
        and actions[0].tool_name == "list_workspace_products"
        and actions[0].operation_id == "list_workspace_products"
        and actions[0].status == "executed"
    )
    product_count: int | None = None
    if expected_action:
        try:
            action_result = json.loads(actions[0].result or "{}")
            products = action_result.get("products")
            if isinstance(products, list):
                product_count = len(products)
        except (TypeError, ValueError, json.JSONDecodeError):
            product_count = None

    run_passed = (
        run.status == "completed"
        and step is not None
        and step.status == "completed"
        and expected_action
        and product_count is not None
        and verification_passed
    )
    if run_passed:
        status = "passed"
        code = "read_only_tool_dispatch_succeeded"
        message = (
            "The model selected the agent-private read-only product-list tool, the orchestrator executed it, "
            "and the independent verifier confirmed the recorded result."
            if model_tool_selection
            else
            "The orchestrator executed the agent-private read-only product-list tool and independently verified the result. "
            "The kernel selected the explicit tool route; model function-call selection was not tested."
        )
    else:
        status = "partial"
        code = "read_only_tool_dispatch_partial"
        message = (
            "The read-only tool-dispatch diagnostic did not meet every completion and verification requirement. "
            "Inspect its recorded run and action history; no other tool was permitted by this preflight."
        )

    return {
        "status": status,
        "code": code,
        "message": message,
        "agent_id": selected_agent.id,
        "agent_name": selected_agent.name,
        "model": selected_agent.model,
        "provider_type": _provider_prefix(selected_agent.model),
        "run_id": run.id,
        "run_status": run.status,
        "step_status": step.status if step is not None else "not_recorded",
        "plan_source": (
            str((step.execution_plan or {}).get("source") or "not_recorded")
            if step is not None and isinstance(step.execution_plan, dict)
            else "not_recorded"
        ),
        "tool_name": "list_workspace_products",
        "tool_action_count": len(actions),
        "tool_action_status": actions[0].status if expected_action else "not_confirmed",
        "product_count": product_count,
        "verification_status": verification_status,
        "verification_check_count": len(verification.get("checks") or []),
        "verification_blocker_count": len(verification.get("blockers") or []),
        "model_tool_selection_tested": bool(model_tool_selection),
        "external_services_used": False,
        "workspace_products_mutated": False,
        "integration_readiness": await summarize_agent_integration_readiness(
            session,
            agent_id=selected_agent.id,
        ),
        "duration_ms": round((time.perf_counter() - started) * 1000),
    }


async def run_all_agents_tool_preflight(
    session: AsyncSession,
    *,
    max_agents: int = MAX_ALL_AGENT_TOOL_PREFLIGHTS,
    offset: int = 0,
    model_tool_selection: bool = False,
    llm_service: Any | None = None,
) -> dict[str, Any]:
    """Run bounded, sequential read-only tool-dispatch checks."""
    if type(max_agents) is not int or not 1 <= max_agents <= MAX_ALL_AGENT_TOOL_PREFLIGHTS:
        raise ValueError(
            f"max_agents must be an integer between 1 and {MAX_ALL_AGENT_TOOL_PREFLIGHTS}"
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
            "agents_before_offset": offset,
            "agents_not_in_batch_count": 0,
            "agents_remaining_after_batch": 0,
            "next_offset": None,
            "results": [],
            "message": "Create or enable an agent before running the tool preflight.",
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
    for selected_id in selected_agent_ids:
        try:
            result = await run_agent_tool_preflight(
                session,
                agent_id=selected_id,
                model_tool_selection=model_tool_selection,
                llm_service=llm_service,
            )
        except Exception as exc:
            # Preserve batch progress if one agent fails unexpectedly. Raw
            # provider/database exception text may contain sensitive details.
            result = _failure(
                code="agent_tool_preflight_internal_error",
                message=(
                    "This agent's tool preflight raised an unexpected error. "
                    "The remaining agents will still be checked; raw error details are omitted."
                ),
                error_type=exc.__class__.__name__,
            )
            result["agent_id"] = selected_id
        results.append(result)

    passed_count = sum(item.get("status") == "passed" for item in results)
    partial_count = sum(item.get("status") == "partial" for item in results)
    failed_count = sum(item.get("status") == "failed" for item in results)
    selected_count = len(selected_agent_ids)
    remaining_count = max(0, enabled_count - offset - selected_count)
    batch_status = (
        "passed" if passed_count == selected_count
        else "failed" if passed_count == 0 and partial_count == 0
        else "partial"
    )
    full_population_covered = offset == 0 and selected_count == enabled_count
    status = (
        "passed" if full_population_covered and batch_status == "passed"
        else "partial" if passed_count or partial_count
        else "failed"
    )
    return {
        "status": status,
        "batch_status": batch_status,
        "code": (
            "all_agent_tool_preflights_succeeded"
            if status == "passed"
            else "all_agent_tool_preflights_partial"
            if status == "partial"
            else "all_agent_tool_preflights_failed"
        ),
        "tool_name": "list_workspace_products",
        "sequential_execution": True,
        "model_tool_selection_tested": bool(model_tool_selection),
        "external_services_used": False,
        "workspace_products_mutated": False,
        "enabled_agent_count": enabled_count,
        "selected_agent_count": selected_count,
        "passed_agent_count": passed_count,
        "partial_agent_count": partial_count,
        "failed_agent_count": failed_count,
        "agents_before_offset": offset,
        "agents_not_in_batch_count": enabled_count - selected_count,
        "agents_remaining_after_batch": remaining_count,
        "next_offset": offset + selected_count if remaining_count else None,
        "max_agents": max_agents,
        "total_duration_ms": sum(
            max(0, int(item.get("duration_ms") or 0)) for item in results
        ),
        "results": results,
        "message": (
            "Every enabled agent passed the bounded read-only tool-dispatch and verification path."
            if status == "passed"
            else (
                f"This batch {batch_status}; {enabled_count - selected_count} enabled agents were not included. "
                "Use next_offset to continue."
            )
        ),
    }


async def _run_cli(
    agent_id: str | None,
    *,
    all_agents: bool = False,
    max_agents: int = MAX_ALL_AGENT_TOOL_PREFLIGHTS,
    offset: int = 0,
    model_tool_selection: bool = False,
) -> int:
    async with SessionLocal() as session:
        if all_agents:
            result = await run_all_agents_tool_preflight(
                session,
                max_agents=max_agents,
                offset=offset,
                model_tool_selection=model_tool_selection,
            )
        else:
            result = await run_agent_tool_preflight(
                session,
                agent_id=agent_id,
                model_tool_selection=model_tool_selection,
            )
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if result.get("status") == "passed" else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run an operator-invoked read-only workspace tool through the full agent orchestrator "
            "with a single-tool safety allowlist."
        )
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--agent-id",
        help="Enabled agent to test. Without this option, the first enabled agent with a matching provider is selected.",
    )
    selection.add_argument(
        "--all-agents",
        action="store_true",
        help="Run a bounded, sequential batch of enabled agents.",
    )
    parser.add_argument(
        "--max-agents",
        type=int,
        default=MAX_ALL_AGENT_TOOL_PREFLIGHTS,
        help=f"Maximum agents tested with --all-agents (1–{MAX_ALL_AGENT_TOOL_PREFLIGHTS}; default: {MAX_ALL_AGENT_TOOL_PREFLIGHTS}).",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Zero-based offset into the stable enabled-agent list; use next_offset to continue.",
    )
    parser.add_argument(
        "--model-tool-selection",
        action="store_true",
        help="Let the configured model choose the single allowed read-only tool instead of using the deterministic kernel route.",
    )
    args = parser.parse_args()
    if not 1 <= args.max_agents <= MAX_ALL_AGENT_TOOL_PREFLIGHTS:
        parser.error(
            f"--max-agents must be between 1 and {MAX_ALL_AGENT_TOOL_PREFLIGHTS}"
        )
    if args.offset < 0:
        parser.error("--offset must be a non-negative integer")
    if not args.all_agents and args.max_agents != MAX_ALL_AGENT_TOOL_PREFLIGHTS:
        parser.error("--max-agents can only be used with --all-agents")
    if not args.all_agents and args.offset != 0:
        parser.error("--offset can only be used with --all-agents")
    return asyncio.run(_run_cli(
        args.agent_id,
        all_agents=args.all_agents,
        max_agents=args.max_agents,
        offset=args.offset,
        model_tool_selection=args.model_tool_selection,
    ))


if __name__ == "__main__":
    raise SystemExit(main())
