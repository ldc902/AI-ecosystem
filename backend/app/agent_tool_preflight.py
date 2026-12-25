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
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal
from app.google_workspace import GOOGLE_DATA_SCOPES
from app.integration_permissions import (
    integration_operation_details,
    is_github_oauth_integration,
    is_google_workspace_oauth_integration,
)
from app.models import (
    Agent, AgentExecution, AgentIntegrationAccess, AgentToolAction,
    IntegrationConnection, Provider, WorkspaceOAuthAccount,
)
from app.native_services import discover_native_services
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


def _google_oauth_readiness(
    account: WorkspaceOAuthAccount | None,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Assess stored Google grants and refresh readiness without network access."""
    if account is None:
        return {
            "credential_state": "missing",
            "scope_state": "unknown",
            "missing_scopes": [],
            "access_token_state": "unknown",
            "token_expires_at": None,
        }

    raw_scopes = account.granted_scopes
    granted_scopes = (
        {str(scope).strip() for scope in raw_scopes if str(scope).strip()}
        if isinstance(raw_scopes, (list, tuple, set))
        else set()
    )
    missing_scopes = sorted(set(GOOGLE_DATA_SCOPES) - granted_scopes)

    try:
        credentials = json.loads(decrypt_secret(account.credential_encrypted) or "{}")
    except (ValueError, TypeError, RuntimeError):
        credential_state = "unreadable"
    else:
        credential_state = (
            "available"
            if isinstance(credentials, dict) and credentials.get("refresh_token")
            else "incomplete"
        )

    expires_at = account.token_expires_at
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if isinstance(expires_at, datetime):
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= current:
            access_token_state = "expired"
        elif expires_at <= current + timedelta(seconds=90):
            access_token_state = "refresh_due"
        else:
            access_token_state = "valid"
        expires_at_value = expires_at.isoformat()
    else:
        access_token_state = "unknown"
        expires_at_value = None

    return {
        "credential_state": credential_state,
        "scope_state": "sufficient" if not missing_scopes else "insufficient",
        "missing_scopes": missing_scopes,
        "access_token_state": access_token_state,
        "token_expires_at": expires_at_value,
    }


def _stored_credential_state(
    integration: IntegrationConnection,
    *,
    providers_by_type: dict[str, Provider],
    oauth_accounts_by_provider: dict[str, WorkspaceOAuthAccount],
) -> str:
    """Check local credential availability without returning credential material."""
    connector_type = str(integration.connector_type or "").strip().lower()
    auth_type = str(integration.auth_type or "none").strip().lower()

    if connector_type == "builtin":
        service = next(
            (
                item for item in discover_native_services()
                if item.integration_id == integration.id
            ),
            None,
        )
        if service is None:
            return "unsupported"

        provider = next(
            (
                providers_by_type.get(provider_type.lower())
                for provider_type in service.provider_types
                if providers_by_type.get(provider_type.lower()) is not None
            ),
            None,
        )
        if provider is None:
            return "missing"
        if not provider.enabled:
            return "provider_disabled"
        if not provider.api_key_encrypted:
            return "missing"
        try:
            api_key = decrypt_secret(provider.api_key_encrypted)
        except (ValueError, TypeError, RuntimeError):
            return "unreadable"
        if not api_key:
            return "incomplete"

        runtime_provider = SimpleNamespace(
            provider_type=str(provider.provider_type or "").lower(),
            name=provider.name,
            api_base=provider.api_base,
            api_key=api_key,
            enabled=bool(provider.enabled),
        )
        try:
            supported = bool(service.supports(runtime_provider))
        except Exception:
            supported = False
        return "available" if supported else "invalid_provider_configuration"
    if is_google_workspace_oauth_integration(integration):
        return _google_oauth_readiness(
            oauth_accounts_by_provider.get("google")
        )["credential_state"]
    if is_github_oauth_integration(integration):
        provider = providers_by_type.get("github")
        if provider is None or not provider.enabled or not provider.api_key_encrypted:
            return "missing"
        try:
            return "available" if decrypt_secret(provider.api_key_encrypted) else "incomplete"
        except (ValueError, TypeError, RuntimeError):
            return "unreadable"
    if auth_type in {"", "none"}:
        return "not_required"
    if not integration.credential_encrypted:
        return "missing"
    try:
        return "available" if decrypt_secret(integration.credential_encrypted) else "incomplete"
    except (ValueError, TypeError, RuntimeError):
        return "unreadable"


async def summarize_agent_integration_readiness(
    session: AsyncSession,
    *,
    agent_id: str,
    max_integrations: int = 100,
) -> dict[str, Any]:
    """Report saved connector configuration and grants for one agent.

    This is intentionally a local-only inventory check: it performs no network
    requests, refreshes no tokens, changes no grants, and invokes no tool.
    """
    if type(max_integrations) is not int or not 1 <= max_integrations <= 500:
        raise ValueError("max_integrations must be an integer from 1 to 500")

    total_count = int(await session.scalar(
        select(func.count(IntegrationConnection.id))
    ) or 0)
    integrations = list((await session.scalars(
        select(IntegrationConnection)
        .order_by(IntegrationConnection.name.asc(), IntegrationConnection.id.asc())
        .limit(max_integrations)
    )).all())
    if not integrations:
        return {
            "status": "none_configured",
            "assessment_scope": "saved_configuration_and_agent_grants_only",
            "external_connectivity_tested": False,
            "write_actions_executed": False,
            "credential_material_returned": False,
            "integration_count": 0,
            "ready_count": 0,
            "blocked_count": 0,
            "has_more_integrations": total_count > 0,
            "integrations": [],
            "message": "No connector records are configured for this agent's workspace.",
        }

    access_rows = list((await session.scalars(
        select(AgentIntegrationAccess).where(
            AgentIntegrationAccess.agent_id == agent_id,
            AgentIntegrationAccess.integration_id.in_([item.id for item in integrations]),
        )
    )).all())
    access_by_integration = {item.integration_id: item for item in access_rows}
    provider_rows = list((await session.scalars(select(Provider))).all())
    providers_by_type = {
        str(item.provider_type or "").strip().lower(): item
        for item in provider_rows
    }
    oauth_rows = list((await session.scalars(select(WorkspaceOAuthAccount))).all())
    oauth_accounts_by_provider = {
        str(item.provider or "").strip().lower(): item
        for item in oauth_rows
    }

    reports: list[dict[str, Any]] = []
    for integration in integrations:
        reasons: list[str] = []
        try:
            operations = integration_operation_details(integration)
        except (TypeError, ValueError, RuntimeError):
            operations = []
            reasons.append("connector_configuration_invalid")

        access = access_by_integration.get(integration.id)
        allowed = set(access.allowed_operations or []) if access is not None else set()
        allowed_write = set(access.allowed_write_operations or []) if access is not None else set()
        allow_all_operations = "*" in allowed
        allow_all_writes = "*" in allowed_write
        authorized_reads = [
            item["operation_id"]
            for item in operations
            if item.get("permission") == "read"
            and (allow_all_operations or item["operation_id"] in allowed)
        ]
        authorized_generations = [
            item["operation_id"]
            for item in operations
            if item.get("permission") == "generate"
            and (allow_all_operations or item["operation_id"] in allowed)
        ]
        owner_grant_permissions = {"write", "update", "delete"}
        authorized_writes = [
            item["operation_id"]
            for item in operations
            if item.get("permission") in owner_grant_permissions
            and access is not None
            and bool(access.allow_write)
            and (allow_all_operations or item["operation_id"] in allowed)
            and (allow_all_writes or item["operation_id"] in allowed_write)
        ]
        unapproved_writes = [
            item["operation_id"]
            for item in operations
            if item.get("permission") in owner_grant_permissions
            and (allow_all_operations or item["operation_id"] in allowed)
            and item["operation_id"] not in authorized_writes
        ]

        google_readiness = None
        if is_google_workspace_oauth_integration(integration):
            google_readiness = _google_oauth_readiness(
                oauth_accounts_by_provider.get("google")
            )
            credential_state = google_readiness["credential_state"]
        else:
            credential_state = _stored_credential_state(
                integration,
                providers_by_type=providers_by_type,
                oauth_accounts_by_provider=oauth_accounts_by_provider,
            )
        if not integration.enabled:
            reasons.append("integration_disabled")
        if str(integration.connection_status or "").lower() != "connected":
            reasons.append("connection_not_confirmed")
        if not operations:
            reasons.append("no_supported_operations_discovered")
        if access is None or not allowed:
            reasons.append("agent_operations_not_granted")
        if credential_state in {
            "missing",
            "incomplete",
            "unreadable",
            "provider_disabled",
            "invalid_provider_configuration",
            "unsupported",
        }:
            reasons.append("credential_" + credential_state)
        if google_readiness and google_readiness["scope_state"] == "insufficient":
            reasons.append("oauth_scopes_insufficient")
        if not authorized_reads and not authorized_generations and not authorized_writes:
            reasons.append("no_authorized_operations_available")

        unique_reasons = list(dict.fromkeys(reasons))
        reports.append({
            "integration_id": integration.id,
            "name": integration.name,
            "connector_type": integration.connector_type,
            "enabled": bool(integration.enabled),
            "connection_status": integration.connection_status,
            "credential_state": credential_state,
            "oauth_scope_state": google_readiness["scope_state"] if google_readiness else None,
            "oauth_missing_scopes": google_readiness["missing_scopes"] if google_readiness else [],
            "oauth_access_token_state": google_readiness["access_token_state"] if google_readiness else None,
            "oauth_token_expires_at": google_readiness["token_expires_at"] if google_readiness else None,
            "operation_count": len(operations),
            "authorized_read_operation_count": len(authorized_reads),
            "authorized_generate_operation_count": len(authorized_generations),
            "authorized_write_operation_count": len(authorized_writes),
            "write_operations_requiring_owner_grant_count": len(unapproved_writes),
            "read_operation_ids": authorized_reads[:50],
            "generate_operation_ids": authorized_generations[:50],
            "write_operation_ids": authorized_writes[:50],
            "readiness_status": "ready" if not unique_reasons else "blocked",
            "blockers": unique_reasons,
        })

    ready_count = sum(item["readiness_status"] == "ready" for item in reports)
    blocked_count = len(reports) - ready_count
    status = "ready" if blocked_count == 0 else "partial" if ready_count else "blocked"
    return {
        "status": status,
        "assessment_scope": "saved_configuration_and_agent_grants_only",
        "external_connectivity_tested": False,
        "write_actions_executed": False,
        "credential_material_returned": False,
        "integration_count": len(reports),
        "ready_count": ready_count,
        "blocked_count": blocked_count,
        "has_more_integrations": total_count > len(reports),
        "integrations": reports,
        "message": (
            "Every listed connector has saved configuration and at least one authorized operation. "
            "Remote service reachability is not tested."
            if status == "ready"
            else "Review the per-connector blockers before relying on external tool access. "
            "This local-only report does not test remote service reachability."
        ),
    }


async def run_agent_tool_preflight(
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
