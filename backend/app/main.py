from contextlib import asynccontextmanager
import asyncio
from datetime import datetime, timedelta, timezone
from io import BytesIO
from decimal import Decimal
import base64
import hmac
import hashlib
import json
import logging
import mimetypes
import re
import secrets
from urllib.parse import urlencode
from uuid import NAMESPACE_URL, uuid4, uuid5

import httpx

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.agent_repository import (
    get_or_create_agent_private_repository,
    lock_agent_private_repository,
    workspace_repository_lock_statement,
)
from app.repository_versions import (
    archive_and_advance_repository_file,
    next_repository_file_version,
)
from app.product_handoff import (
    HANDOFF_MANIFEST_PATH,
    is_product_handoff_snapshot,
)
from app.database import SessionLocal, engine, get_session
from app.models import (
    Agent, AgentAutonomySchedule, AgentBudgetAllocation, AgentExecution, AgentIntegrationAccess, AgentToolAction,
    Base, BudgetTransaction, EcosystemBudget, IntegrationConnection, Provider, RunRecord,
    ServiceNotification, WorkflowDiagram, WorkflowSession, WorkspaceAgentConfiguration, WorkspaceAsset,
    WorkspaceProduct, WorkspaceRepository, WorkspaceRepositoryFile, WorkspaceOAuthAccount,
    WorkspaceProductValidationEvidence,
    WorkspaceProductCommercialPilot,
    WorkspaceProductChannelPerformanceSnapshot,
    WorkspaceProductProspectStageEvent,
    IncomeOpportunityLead,
    IncomeLedgerEntry,
)
from app.income_opportunity_store import expire_due_income_opportunities
from app.channel_performance import (
    ChannelPerformanceError, append_channel_performance_snapshot,
    selected_plan_channel_ids, summarize_channel_performance,
)
from app.prospect_pipeline import (
    ProspectPipelineError, append_prospect_stage_event,
    create_accepted_pilot_stage_event, load_product_prospect_pipeline,
)
from app.orchestrator import (
    AgentOrchestrator,
    RUN_EXECUTION_LEASE_SECONDS,
    _workflow_revision_scope,
    _incomplete_workflow_step_summaries,
)
from app.integration_permissions import (
    ensure_google_workspace_integration,
    ensure_workspace_agent_accesses,
    integration_operation_details,
    integration_operation_ids,
    integration_write_operation_ids,
    is_google_workspace_oauth_integration,
    is_github_oauth_integration,
)
from app.schemas import (
    AgentAutonomyScheduleCreate,
    AgentAutonomyScheduleOut,
    AgentAutonomyScheduleUpdate,
    AgentCreate,
    AgentOut,
    AgentRunHistoryDeleteAllOut,
    AgentRunHistoryDeleteOut,
    AgentUpdate,
    AgentIntegrationAccessOut,
    AgentIntegrationAccessUpsert,
    IntegrationCreate,
    IntegrationCredentialUpdate,
    ToolCatalogEntryOut,
    IntegrationOut,
    MCPRegistryConnect,
    MCPRegistryServerOut,
    MCPRegistryFieldRequirementOut,
    MCPRegistryConnectionValues,
    ToolActionDecision,
    ToolActionResolution,
    ToolActionOut,
    ServiceNotificationOut,
    ProviderCreate,
    ProviderOut,
    ProviderUpdate,
    RunCreate,
    IndependentAgentRunCreate,
    RunDecision,
    RunOut,
    WorkflowSessionCreate,
    WorkflowSessionOut,
    WorkflowSessionUpdate,
    WorkflowExecutionSnapshot,
    WorkflowHandoffEnvelope,
    WorkflowHandoffOut,
    WorkflowSessionHandoffOut,
    WorkflowDiagramOut,
    WorkflowDiagramUpdate,
    WorkspaceAgentConfigurationOut,
    WorkspaceAgentConfigurationUpdate,
    WorkspaceProductBulkFileDelete,
    WorkspaceProductBulkFileDeleteOut,
    WorkspaceProductCreate,
    WorkspaceProductDetailOut,
    WorkspaceProductFileRename,
    WorkspaceProductGitAutomationUpdate,
    WorkspaceProductSummaryOut,
    WorkspaceProductValidationEvidenceIn,
    WorkspaceProductValidationEvidenceOut,
    WorkspaceProductCommercialPilotIn,
    WorkspaceProductCommercialPilotOut,
    WorkspaceProductChannelPerformanceSnapshotIn,
    WorkspaceProductChannelPerformanceSnapshotOut,
    WorkspaceProductProspectStageEventIn,
    WorkspaceProductProspectStageEventOut,
    WorkspaceAssetSummaryOut,
    WorkspaceRepositoryCreate,
    WorkspaceRepositoryFileOut,
    WorkspaceRepositoryFilesUpload,
    AgentPrivateRepositoryUploadOut,
    WorkspaceRepositoryImport,
    WorkspaceGoogleDriveImport,
    WorkspaceRepositorySummaryOut,
    EcosystemBudgetUpdate,
    EcosystemBudgetOut,
    BudgetTransactionOut,
    EcosystemUsageOut,
    IncomeOpportunityLeadOut,
    IncomeOpportunityAssessmentIn,
    IncomeOpportunityQualificationIn,
    IncomeOpportunityPreparationIn,
    IncomeOpportunityPreparationApprovalIn,
    IncomeOpportunitySubmissionStartIn,
    IncomeOpportunitySubmissionResultIn,
    IncomeOpportunityClientResponseIn,
    IncomeOpportunityDeliveryStartIn,
    IncomeOpportunityMilestoneUpdateIn,
    IncomeOpportunityDeliveryCompleteIn,
    IncomeOpportunityInvoicePrepareIn,
    IncomeOpportunityInvoiceApprovalIn,
    IncomeOpportunityInvoiceIssueIn,
    IncomeOpportunityInvoiceReconcileIn,
    IncomeWebhookEventIn,
)
from app.agent_core import (
    _get_or_create_locked_workflow_diagram,
    ecosystem_budget_snapshot,
    ecosystem_usage_snapshot,
    update_ecosystem_budget,
)
from app.agent_runtime_snapshot import build_agent_runtime_snapshot
from app.kernel_readiness import build_kernel_readiness_report, current_alembic_heads
from app.income_discovery_runtime import (
    BUILT_IN_JOB_SEARCH_SOURCES,
    INCOME_STATES,
    build_income_opportunity_assessment,
    transition_income_opportunity,
)
from app.income_ledger import (
    IncomeLedgerEventConflict,
    get_income_ledger_summary,
    record_verified_payout_event,
)
from app.income_webhooks import MAX_INCOME_WEBHOOK_BODY_BYTES, verify_income_webhook_signature
from app.security import constant_time_equal, decrypt_secret, encrypt_secret
from app.google_workspace import (
    GOOGLE_OAUTH_SCOPES, GOOGLE_DATA_SCOPES, GOOGLE_DRIVE_READ_SCOPE, GOOGLE_PROVIDER,
    GOOGLE_TOKEN_URL, GOOGLE_REVOKE_URL, GOOGLE_USERINFO_URL,
    GoogleWorkspaceError, GoogleReauthorizationRequired,
    execute_google_workspace_operation, download_google_drive_file, google_drive_import_format,
)
from app.tooling import (
    execute_openapi_operation,
    fetch_openapi_document,
    has_integration_write_permission,
    mcp_tool_is_read_only,
    validate_openapi_spec,
)
from app.mcp_registry import (
    call_mcp_tool,
    get_mcp_registry_server,
    search_mcp_registry,
    initialize_mcp_server,
    resolve_remote_configuration,
)
from app.native_services import ensure_provider_tool_integrations
from app.products import (
    BINARY_PRODUCT_FILE_PREFIX,
    MAX_PRODUCT_FILES,
    MAX_PRODUCT_FILE_BYTES,
    MAX_PRODUCT_TOTAL_BYTES,
    build_product_archive,
    decode_binary_product_file,
    is_binary_product_file,
    product_file_size,
    validate_product_description,
    validate_product_files,
    validate_product_name,
)
from app.run_deliverables import router as run_deliverables_router
from app.connector_verification import router as connector_verification_router


DEFAULT_PROVIDERS = [
    ("openai", "OpenAI", "https://api.openai.com/v1"),
    ("groq", "Groq", "https://api.groq.com/openai/v1"),
    ("deepseek", "DeepSeek", "https://api.deepseek.com"),
    ("ollama", "Ollama (local)", None),
    ("meta", "Meta", "https://api.meta.ai/v1"),
    # Meta's first-party Llama API has been retired. Use an active host such
    # as Groq or Together AI for Llama models instead of a stale Meta URL.
    ("meta_llama", "Meta Llama", None),
    ("together_ai", "Together AI", "https://api.together.xyz/v1"),
    ("anthropic", "Anthropic", "https://api.anthropic.com"),
    # Service-only credentials enable agent tools; these prefixes are filtered
    # from the language-model selector in the workflow editor.
    ("github", "GitHub repository publishing", "https://api.github.com"),
    ("fal", "fal.ai video generation", "https://queue.fal.run"),
    ("resend", "Resend email delivery", "https://api.resend.com"),
]

logger = logging.getLogger(__name__)
orchestrator = AgentOrchestrator()

# Keep strong references to background resume tasks until completion. The event
# loop holds only weak references, so bare create_task() calls are not sufficient.
_paused_run_resume_tasks: dict[str, asyncio.Task] = {}
_queued_run_tasks: dict[str, asyncio.Task] = {}
_autonomy_scheduler_task: asyncio.Task | None = None
_AUTONOMY_SCHEDULER_INTERVAL_SECONDS = 15
_AUTONOMY_SCHEDULER_BATCH_SIZE = 20
_MCP_REGISTRY_HEALTH_INTERVAL_SECONDS = 900
_MCP_REGISTRY_HEALTH_BATCH_SIZE = 3
_AUTONOMY_MAX_ENABLED_SCHEDULES = 100
_AUTONOMY_TERMINAL_RUN_STATES = {"completed", "failed", "cancelled", "review_failed"}
_RUN_EXECUTION_LEASE_HEARTBEAT_SECONDS = 20
_RUN_EXECUTION_RECOVERY_BATCH_SIZE = 50


async def _renew_execution_lease_once(
    run_id: str,
    lease_token: str,
    session_factory=None,
    *,
    now: datetime | None = None,
    allow_unpersisted: bool = False,
) -> bool:
    """Extend a lease only while this worker still owns a running record."""
    factory = session_factory or SessionLocal
    current = _as_utc(now or datetime.now(timezone.utc))
    async with factory() as session:
        result = await session.execute(
            update(RunRecord)
            .where(
                RunRecord.id == run_id,
                RunRecord.status == "running",
                RunRecord.execution_lease_token == lease_token,
                RunRecord.execution_lease_expires_at > current,
            )
            .values(
                execution_lease_expires_at=current
                + timedelta(seconds=RUN_EXECUTION_LEASE_SECONDS)
            )
        )
        await session.commit()
        if result.rowcount == 1:
            return True
        current_state = (
            await session.execute(
                select(RunRecord.status, RunRecord.execution_lease_token)
                .where(RunRecord.id == run_id)
            )
        ).one_or_none()
        if current_state is None:
            return allow_unpersisted
        status, current_token = current_state
        # Execution setup happens before the durable claim. Keep waiting while
        # this record is still queued; stop immediately if another worker owns
        # it or the run has moved to a different lifecycle state.
        return (
            status in {
                "queued",
                "waiting_for_connection",
                "waiting_for_auth",
            }
            and current_token is None
        )


async def _execution_lease_heartbeat(
    run_id: str,
    lease_token: str,
    session_factory=None,
    *,
    allow_unpersisted: bool = False,
) -> None:
    """Keep an owned run alive using an independent, short database transaction."""
    while True:
        await asyncio.sleep(_RUN_EXECUTION_LEASE_HEARTBEAT_SECONDS)
        try:
            still_owned = await _renew_execution_lease_once(
                run_id,
                lease_token,
                session_factory,
                allow_unpersisted=allow_unpersisted,
            )
            if not still_owned:
                return
        except asyncio.CancelledError:
            raise
        except Exception:
            # A transient heartbeat failure should be retried; the expiry
            # watchdog remains the fail-safe if the database stays unavailable.
            logger.exception("Could not renew workflow execution lease for %s", run_id)


async def _fail_owned_run(
    run_id: str,
    lease_token: str,
    error: Exception | str,
    *,
    allow_queued: bool = False,
) -> None:
    """Finalize a failed worker without overwriting another worker's claim."""
    async with SessionLocal() as session:
        run = await session.scalar(
            select(RunRecord)
            .where(RunRecord.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        owns_running_run = (
            run is not None
            and run.status == "running"
            and run.execution_lease_token == lease_token
        )
        unclaimed_queue = (
            run is not None
            and allow_queued
            and run.status == "queued"
            and run.execution_lease_token is None
        )
        if owns_running_run or unclaimed_queue:
            in_flight_actions = list((await session.scalars(
                select(AgentToolAction)
                .where(
                    AgentToolAction.run_id == run_id,
                    AgentToolAction.status == "started",
                )
                .with_for_update()
            )).all())
            for action in in_flight_actions:
                action.status = "outcome_unknown"
                action.error = (
                    "The workflow worker failed while this action was in progress. "
                    "The remote service may have completed it; inspect service state before retrying."
                )
                action.completed_at = datetime.now(timezone.utc)
            run.status = "failed"
            run.result = "Workflow execution failed: " + str(error)[:1800]
            run.completed_at = datetime.now(timezone.utc)
            run.execution_lease_token = None
            run.execution_lease_expires_at = None
            # Keep the saved request/checkpoint for diagnosis; never erase the
            # only durable recovery evidence when a worker fails.
            await session.commit()


async def recover_expired_running_runs(
    session_factory=None,
    *,
    now: datetime | None = None,
    limit: int = _RUN_EXECUTION_RECOVERY_BATCH_SIZE,
) -> list[str]:
    """Fail expired or long-abandoned legacy workers without replaying external actions."""
    factory = session_factory or SessionLocal
    current = _as_utc(now or datetime.now(timezone.utc))
    async with factory() as session:
        expired = list((await session.scalars(
            select(RunRecord)
            .where(
                RunRecord.status == "running",
                or_(
                    and_(
                        RunRecord.execution_lease_token.is_not(None),
                        RunRecord.execution_lease_expires_at.is_not(None),
                        RunRecord.execution_lease_expires_at <= current,
                    ),
                    # A token without an expiry is not a valid renewable lease.
                    # Recover it immediately rather than leaving the run stuck forever.
                    and_(
                        RunRecord.execution_lease_token.is_not(None),
                        RunRecord.execution_lease_expires_at.is_(None),
                    ),
                    and_(
                        RunRecord.execution_lease_token.is_(None),
                        RunRecord.created_at <= current - timedelta(hours=6),
                    ),
                ),
            )
            .order_by(
                func.coalesce(
                    RunRecord.execution_lease_expires_at,
                    RunRecord.created_at,
                ).asc(),
                RunRecord.id.asc(),
            )
            .limit(max(1, min(int(limit), 200)))
            .with_for_update(skip_locked=True)
        )).all())
        recovered_ids: list[str] = []
        for run in expired:
            # Connector action starts are committed before the remote call. If
            # the worker expires before recording a result, retain an explicit
            # uncertain outcome instead of presenting the action as a failure.
            in_flight_actions = list((await session.scalars(
                select(AgentToolAction)
                .where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.status == "started",
                )
                .with_for_update()
            )).all())
            for action in in_flight_actions:
                action.status = "outcome_unknown"
                action.error = (
                    "The workflow worker lease expired while this action was in progress. "
                    "The remote service may have completed it; inspect service state before retrying."
                )
                action.completed_at = current

            # The durable checkpoint is retained. We intentionally do not
            # requeue here because an external operation may have succeeded just
            # before the worker died but before its result was checkpointed.
            run.status = "failed"
            run.result = (
                "The workflow worker lease expired. Execution was stopped without "
                "automatic replay because the outcome of the last external action "
                "may be uncertain. The checkpoint and execution trace were retained; "
                "inspect external service state before submitting a replacement run."
            )
            run.completed_at = current
            run.execution_lease_token = None
            run.execution_lease_expires_at = None
            recovered_ids.append(run.id)
        if recovered_ids:
            await session.commit()
        return recovered_ids


def _finish_queued_run(run_id: str, task: asyncio.Task) -> None:
    if _queued_run_tasks.get(run_id) is task:
        _queued_run_tasks.pop(run_id, None)
    try:
        task.result()
    except asyncio.CancelledError:
        return
    except Exception:
        logger.exception("Queued workflow execution failed for %s", run_id)


async def _execute_queued_run(run_id: str, payload: RunCreate) -> None:
    lease_token = str(uuid4())
    heartbeat = asyncio.create_task(
        _execution_lease_heartbeat(run_id, lease_token),
        name=f"workflow-lease-heartbeat-{run_id}",
    )
    try:
        async with SessionLocal() as session:
            try:
                await orchestrator.execute(
                    session,
                    payload,
                    queued_run_id=run_id,
                    queued_run_lease_token=lease_token,
                )
            except Exception as exc:
                logger.exception("Could not execute queued workflow %s", run_id)
                await session.rollback()
                await _fail_owned_run(
                    run_id,
                    lease_token,
                    exc,
                    allow_queued=True,
                )
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)


async def _resume_paused_run(run_id: str) -> None:
    lease_token = str(uuid4())
    heartbeat = asyncio.create_task(
        _execution_lease_heartbeat(run_id, lease_token),
        name=f"workflow-resume-lease-heartbeat-{run_id}",
    )
    try:
        try:
            await orchestrator.resume_waiting_run(
                run_id,
                SessionLocal,
                worker_lease_token=lease_token,
            )
        except Exception as exc:
            logger.exception("Automatic resume failed for paused workflow %s", run_id)
            await _fail_owned_run(run_id, lease_token, exc)
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)


def schedule_queued_run(run_id: str, payload: RunCreate) -> None:
    existing = _queued_run_tasks.get(run_id)
    if existing is not None and not existing.done():
        return
    task = asyncio.create_task(
        _execute_queued_run(run_id, payload),
        name=f"execute-queued-run-{run_id}",
    )
    _queued_run_tasks[run_id] = task
    task.add_done_callback(
        lambda finished: _finish_queued_run(run_id, finished)
    )


async def resume_queued_runs() -> None:
    """Recover queued workflow runs after an application restart."""
    async with SessionLocal() as session:
        queued_runs = list((await session.scalars(
            select(RunRecord).where(RunRecord.status == "queued")
        )).all())
        saved_requests = [
            (run.id, (run.execution_state or {}).get("request"))
            for run in queued_runs
        ]

    for run_id, saved_request in saved_requests:
        try:
            payload = RunCreate.model_validate(saved_request)
        except Exception as exc:
            async with SessionLocal() as session:
                run = await session.get(RunRecord, run_id)
                if run is not None and run.status == "queued":
                    run.status = "failed"
                    run.result = (
                        "Queued workflow could not be recovered because its saved request "
                        "is invalid: " + str(exc)[:1200]
                    )
                    run.execution_state = None
                    run.completed_at = datetime.now(timezone.utc)
                    await session.commit()
            continue
        schedule_queued_run(run_id, payload)


def _finish_paused_run_resume(run_id: str, task: asyncio.Task) -> None:
    if _paused_run_resume_tasks.get(run_id) is task:
        _paused_run_resume_tasks.pop(run_id, None)
    try:
        task.result()
    except asyncio.CancelledError:
        return
    except Exception:
        logger.exception("Automatic resume failed for paused workflow %s", run_id)


def schedule_paused_run_resume(run_id: str | None) -> None:
    if not run_id:
        return
    existing = _paused_run_resume_tasks.get(run_id)
    if existing is not None and not existing.done():
        return
    task = asyncio.create_task(
        _resume_paused_run(run_id),
        name=f"resume-paused-run-{run_id}",
    )
    _paused_run_resume_tasks[run_id] = task
    task.add_done_callback(
        lambda finished: _finish_paused_run_resume(run_id, finished)
    )


async def resume_ready_waiting_runs() -> None:
    """Recover resolved pauses after an application restart."""
    async with SessionLocal() as session:
        run_ids = list((await session.scalars(
            select(RunRecord.id).where(
                RunRecord.status.in_(["waiting_for_connection", "waiting_for_auth"])
            )
        )).all())
    for run_id in run_ids:
        schedule_paused_run_resume(run_id)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _autonomy_schedule_payload(schedule: AgentAutonomySchedule) -> dict:
    return {
        "id": schedule.id,
        "session_id": schedule.session_id,
        "name": schedule.name,
        "workflow_request": schedule.workflow_request,
        "interval_seconds": schedule.interval_seconds,
        "max_runs": schedule.max_runs,
        "runs_started": schedule.runs_started,
        "max_consecutive_failures": schedule.max_consecutive_failures,
        "consecutive_failures": schedule.consecutive_failures,
        "enabled": schedule.enabled,
        "next_run_at": schedule.next_run_at,
        "last_run_at": schedule.last_run_at,
        "last_run_id": schedule.last_run_id,
        "last_error": schedule.last_error,
        "created_at": schedule.created_at,
        "updated_at": schedule.updated_at,
    }


async def _ensure_autonomy_workflow_session(
    session: AsyncSession,
    schedule: AgentAutonomySchedule,
    *,
    now: datetime | None = None,
) -> str:
    """Bind one recurring objective to a stable, isolated workflow memory session."""
    session_id = schedule.session_id or f"autonomy-{schedule.id}"
    schedule.session_id = session_id
    existing = await session.get(WorkflowSession, session_id)
    if existing is None:
        request_data = schedule.workflow_request if isinstance(schedule.workflow_request, dict) else {}
        agent_ids = request_data.get("agent_ids", [])
        existing = WorkflowSession(
            id=session_id,
            name=schedule.name,
            agent_ids=list(dict.fromkeys(
                item for item in agent_ids if isinstance(item, str) and item
            )),
            run_count=0,
            created_at=now or datetime.now(timezone.utc),
            updated_at=now or datetime.now(timezone.utc),
        )
        session.add(existing)
        await session.flush()
    return session_id


async def process_due_autonomy_schedules(
    session_factory=None,
    *,
    now: datetime | None = None,
    dispatch: bool = True,
) -> list[str]:
    """Atomically claim due objectives, persist runs, and recover terminal outcomes.

    Row-level skip-locked claims prevent two PostgreSQL API replicas from starting
    the same scheduled occurrence. The run record and schedule cursor are committed
    together, then execution is dispatched from the durable queued-run table.
    """
    factory = session_factory or SessionLocal
    current = _as_utc(now or datetime.now(timezone.utc))
    created_runs: list[tuple[str, RunCreate]] = []

    async with factory() as session:
        expired_leads = await expire_due_income_opportunities(session, now=current)
        if expired_leads:
            logger.info("Income lifecycle sweep expired %s due opportunities.", expired_leads)

        terminal_outcome = (
            select(RunRecord.id)
            .where(
                RunRecord.id == AgentAutonomySchedule.last_run_id,
                RunRecord.status.in_(_AUTONOMY_TERMINAL_RUN_STATES),
            )
            .exists()
        )
        pending_outcome = and_(
            AgentAutonomySchedule.last_run_id.is_not(None),
            or_(
                AgentAutonomySchedule.last_evaluated_run_id.is_(None),
                AgentAutonomySchedule.last_evaluated_run_id
                != AgentAutonomySchedule.last_run_id,
            ),
            terminal_outcome,
        )
        schedules = list((await session.scalars(
            select(AgentAutonomySchedule)
            .where(
                AgentAutonomySchedule.enabled.is_(True),
                or_(AgentAutonomySchedule.next_run_at <= current, pending_outcome),
            )
            .order_by(AgentAutonomySchedule.next_run_at.asc())
            .limit(_AUTONOMY_SCHEDULER_BATCH_SIZE)
            .with_for_update(skip_locked=True)
        )).all())

        for schedule in schedules:
            previous_run = (
                await session.get(RunRecord, schedule.last_run_id)
                if schedule.last_run_id else None
            )
            if previous_run and previous_run.status in _AUTONOMY_TERMINAL_RUN_STATES:
                if previous_run.status == "completed":
                    schedule.consecutive_failures = 0
                    schedule.last_error = None
                else:
                    schedule.consecutive_failures += 1
                    schedule.last_error = (previous_run.result or previous_run.status)[:4000]
                schedule.last_evaluated_run_id = previous_run.id

                uncertain_actions = list((await session.scalars(
                    select(AgentToolAction)
                    .where(
                        AgentToolAction.run_id == previous_run.id,
                        AgentToolAction.status.in_(["started", "outcome_unknown"]),
                    )
                    .order_by(AgentToolAction.created_at.asc(), AgentToolAction.id.asc())
                )).all())
                if uncertain_actions:
                    action_ids = ", ".join(str(item.id) for item in uncertain_actions[:5])
                    more = "…" if len(uncertain_actions) > 5 else ""
                    schedule.enabled = False
                    schedule.last_error = (
                        "Recurring execution paused because the previous run contains "
                        "external action(s) with unconfirmed outcomes: "
                        f"{action_ids}{more}. Inspect the remote service and resolve each "
                        "action through POST /api/v1/tool-actions/{action_id}/resolve before "
                        "re-enabling this schedule."
                    )[:4000]
                    continue

            if (
                schedule.last_run_id
                and previous_run
                and previous_run.status not in _AUTONOMY_TERMINAL_RUN_STATES
            ):
                # Do not overlap runs for one objective. A paused workflow remains
                # attached to its existing run until the user resolves its pause.
                if _as_utc(schedule.next_run_at) <= current:
                    schedule.next_run_at = current + timedelta(seconds=schedule.interval_seconds)
                continue

            if (
                schedule.consecutive_failures >= schedule.max_consecutive_failures
                or schedule.runs_started >= schedule.max_runs
            ):
                schedule.enabled = False
                continue

            if _as_utc(schedule.next_run_at) > current:
                continue

            try:
                session_id = await _ensure_autonomy_workflow_session(
                    session, schedule, now=current
                )
                request_data = dict(schedule.workflow_request)
                # Every recurring objective owns its memory boundary. Caller-supplied
                # session IDs are deliberately replaced so schedules cannot leak
                # context into interactive sessions or other recurring objectives.
                request_data["session_id"] = session_id
                payload = RunCreate.model_validate(request_data)
                run = await _queue_workflow_run(session, payload, commit=False)
            except Exception as exc:
                # Invalid or no-longer-authorized objectives back off and eventually
                # pause themselves rather than retrying in a tight loop.
                schedule.consecutive_failures += 1
                schedule.last_error = str(getattr(exc, "detail", exc))[:4000]
                backoff = min(
                    schedule.interval_seconds * (2 ** min(schedule.consecutive_failures, 4)),
                    86_400,
                )
                schedule.next_run_at = current + timedelta(seconds=backoff)
                if schedule.consecutive_failures >= schedule.max_consecutive_failures:
                    schedule.enabled = False
                continue

            schedule.runs_started += 1
            schedule.last_run_at = current
            schedule.last_run_id = run.id
            schedule.next_run_at = current + timedelta(seconds=schedule.interval_seconds)
            created_runs.append((run.id, payload))

        await session.commit()

    if dispatch:
        for run_id, payload in created_runs:
            schedule_queued_run(run_id, payload)
    return [run_id for run_id, _ in created_runs]


async def refresh_due_mcp_integrations(
    *,
    session_factory=None,
    now: datetime | None = None,
    limit: int | None = None,
) -> list[str]:
    """Refresh a bounded batch of stale registry-backed MCP services.

    A persisted health timestamp acts as a short claim before network calls.
    Row-level SKIP LOCKED lets multiple application workers share this queue
    without refreshing the same due connection in one scheduler pass.
    """
    factory = session_factory or SessionLocal
    checked_at = now or datetime.now(timezone.utc)
    stale_before = checked_at - timedelta(seconds=_MCP_REGISTRY_HEALTH_INTERVAL_SECONDS)
    batch_size = max(1, min(int(limit or _MCP_REGISTRY_HEALTH_BATCH_SIZE), 20))

    async with factory() as session:
        due_connections = list((await session.scalars(
            select(IntegrationConnection)
            .where(
                IntegrationConnection.connector_type == "mcp",
                IntegrationConnection.registry_name.is_not(None),
                IntegrationConnection.enabled.is_(True),
                IntegrationConnection.connection_status.in_(["connected", "unavailable"]),
                or_(
                    IntegrationConnection.last_health_check_at.is_(None),
                    IntegrationConnection.last_health_check_at <= stale_before,
                ),
            )
            .order_by(
                IntegrationConnection.last_health_check_at.asc().nullsfirst(),
                IntegrationConnection.updated_at.asc(),
            )
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )).all())

        claimed_ids = [item.id for item in due_connections]
        for item in due_connections:
            # Commit a freshness claim before performing remote I/O. A second
            # worker will no longer consider this connection due.
            item.last_health_check_at = checked_at
        if claimed_ids:
            await session.commit()

    async def refresh_one(integration_id: str) -> None:
        async with factory() as session:
            try:
                await refresh_mcp_integration(integration_id, session)
            except HTTPException as exc:
                logger.warning(
                    "Scheduled MCP refresh for %s was not completed: HTTP %s",
                    integration_id,
                    exc.status_code,
                )
            except Exception:
                logger.exception(
                    "Scheduled MCP refresh failed for integration %s",
                    integration_id,
                )

    if claimed_ids:
        await asyncio.gather(*(refresh_one(item_id) for item_id in claimed_ids))
    return claimed_ids


async def _autonomy_scheduler_loop() -> None:
    """Poll durable schedules and reap abandoned execution leases."""
    while True:
        try:
            await recover_expired_running_runs()
            await process_due_autonomy_schedules()
            await refresh_due_mcp_integrations()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Recurring autonomy scheduler iteration failed")
        await asyncio.sleep(_AUTONOMY_SCHEDULER_INTERVAL_SECONDS)


async def seed_providers() -> None:
    async with SessionLocal() as session:
        existing = {
            provider.provider_type: provider
            for provider in (await session.scalars(select(Provider))).all()
        }

        # Remove the accidental placeholder provider shown as
        # "Custom OpenAI-compatible". Keep it only if an Agent still uses it.
        accidental_custom_provider = existing.get("custom_openai")
        if accidental_custom_provider:
            assigned_agent_id = await session.scalar(
                select(Agent.id)
                .where(Agent.model.startswith("custom_openai/"))
                .limit(1)
            )
            if assigned_agent_id is None:
                await session.delete(accidental_custom_provider)

        for provider_type, name, api_base in DEFAULT_PROVIDERS:
            effective_api_base = api_base or (
                settings.ollama_base_url if provider_type == "ollama" else None
            )
            existing_provider = existing.get(provider_type)
            if existing_provider:
                # Backfill newly-added standard endpoints for installations
                # that were seeded before these defaults were defined.
                if not existing_provider.api_base and effective_api_base:
                    existing_provider.api_base = effective_api_base
                continue
            session.add(
                Provider(
                    id=str(uuid4()),
                    provider_type=provider_type,
                    name=name,
                    api_base=effective_api_base,
                    enabled=True,
                )
            )
        await session.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _autonomy_scheduler_task
    settings.validate_production()
    if settings.app_env != "production":
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
    await seed_providers()
    await recover_expired_running_runs()
    # Complete the recovery scan before startup returns. Each waiting-run task
    # is retained by schedule_paused_run_resume once it has been scheduled.
    await resume_ready_waiting_runs()
    await resume_queued_runs()
    _autonomy_scheduler_task = asyncio.create_task(
        _autonomy_scheduler_loop(),
        name="durable-autonomy-scheduler",
    )
    try:
        yield
    finally:
        if _autonomy_scheduler_task is not None:
            _autonomy_scheduler_task.cancel()
            await asyncio.gather(_autonomy_scheduler_task, return_exceptions=True)
            _autonomy_scheduler_task = None

        # Stop managed workflow workers while the database engine is still
        # available. Their cancellation handlers preserve checkpoints and mark
        # any in-flight external actions outcome_unknown rather than replaying.
        managed_run_tasks = list(dict.fromkeys(
            list(_queued_run_tasks.values())
            + list(_paused_run_resume_tasks.values())
        ))
        for task in managed_run_tasks:
            task.cancel()
        if managed_run_tasks:
            await asyncio.gather(*managed_run_tasks, return_exceptions=True)
        _queued_run_tasks.clear()
        _paused_run_resume_tasks.clear()

        await engine.dispose()


app = FastAPI(
    title="AI Ecosystem API",
    description="A provider-neutral multi-agent orchestration platform.",
    version="0.2.0",
    lifespan=lifespan,
)
app.include_router(run_deliverables_router)
app.include_router(connector_verification_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def require_application_key(request: Request, call_next):
    # CORS preflight requests must reach CORSMiddleware without an application token.
    if request.method == "OPTIONS":
        return await call_next(request)

    oauth_public_paths = {
        "/api/v1/auth/github/start",
        "/api/v1/auth/github/callback",
        "/api/v1/auth/google/start",
        "/api/v1/auth/google/callback",
        "/api/v1/auth/status",
    }
    signed_income_webhook = request.url.path.startswith("/api/v1/webhooks/income/")
    protected = (
        request.url.path.startswith("/api/v1/")
        and request.url.path != "/api/v1/health"
        and request.url.path not in oauth_public_paths
        and not signed_income_webhook
    )
    if protected and settings.app_api_key:
        supplied = request.headers.get("authorization", "")
        token = supplied[7:].strip() if supplied.lower().startswith("bearer ") else ""
        if not token or not constant_time_equal(token, settings.app_api_key):
            return JSONResponse(
                status_code=401,
                content={"detail": "A valid application API key is required."},
            )

    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


GITHUB_OAUTH_STATE_COOKIE = "ai_ecosystem_github_oauth_state"
GITHUB_OAUTH_STATE_MAX_AGE = 600
GITHUB_OAUTH_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_OAUTH_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_API_URL = "https://api.github.com"


def _github_oauth_is_configured() -> bool:
    return bool(settings.github_oauth_client_id and settings.github_oauth_client_secret and settings.github_oauth_redirect_uri)


def _github_oauth_return(status: str) -> RedirectResponse:
    response = RedirectResponse(settings.public_app_url.rstrip("/") + "/?service_auth=github&status=" + status, status_code=303)
    response.delete_cookie(GITHUB_OAUTH_STATE_COOKIE, path="/api/v1/auth/github", secure=settings.app_env == "production", httponly=True, samesite="lax")
    return response


@app.get("/api/v1/service-notifications", response_model=list[ServiceNotificationOut])
async def list_service_notifications(session: AsyncSession = Depends(get_session)):
    return list((await session.scalars(
        select(ServiceNotification).where(ServiceNotification.status == "active")
        .order_by(ServiceNotification.created_at.desc()).limit(25)
    )).all())


@app.post("/api/v1/service-notifications/{notification_id}/dismiss", response_model=ServiceNotificationOut)
async def dismiss_service_notification(notification_id: str, session: AsyncSession = Depends(get_session)):
    notification = await session.get(ServiceNotification, notification_id)
    if notification is None:
        raise HTTPException(status_code=404, detail="Service notification not found.")
    if notification.status == "active":
        notification.status = "dismissed"
        notification.resolved_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(notification)
    return notification


@app.get("/api/v1/auth/github/start")
async def start_github_oauth():
    if not _github_oauth_is_configured():
        raise HTTPException(status_code=503, detail="GitHub sign-in is not configured on this server. Set GITHUB_OAUTH_CLIENT_ID, GITHUB_OAUTH_CLIENT_SECRET, and GITHUB_OAUTH_REDIRECT_URI.")
    redirect_uri = str(settings.github_oauth_redirect_uri or "").strip()
    if settings.app_env == "production" and not redirect_uri.startswith("https://"):
        raise HTTPException(status_code=503, detail="GitHub OAuth requires an HTTPS callback URL in production.")
    state = secrets.token_urlsafe(32)
    authorization_url = GITHUB_OAUTH_AUTHORIZE_URL + "?" + urlencode({
        "client_id": settings.github_oauth_client_id, "redirect_uri": redirect_uri,
        "scope": "repo", "state": state,
        "prompt": "select_account",
    })
    response = RedirectResponse(authorization_url, status_code=302)
    response.set_cookie(GITHUB_OAUTH_STATE_COOKIE, state, max_age=GITHUB_OAUTH_STATE_MAX_AGE,
                        httponly=True, secure=settings.app_env == "production",
                        samesite="lax", path="/api/v1/auth/github")
    return response


@app.get("/api/v1/auth/github/callback")
async def github_oauth_callback(request: Request, code: str | None = None, state: str | None = None,
                               error: str | None = None, session: AsyncSession = Depends(get_session)):
    cookie_state = request.cookies.get(GITHUB_OAUTH_STATE_COOKIE, "")
    if not state or not cookie_state or not hmac.compare_digest(state, cookie_state):
        return _github_oauth_return("state_error")
    if error or not code:
        return _github_oauth_return("denied")
    if not _github_oauth_is_configured():
        return _github_oauth_return("not_configured")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=8.0), follow_redirects=False) as client:
            token_response = await client.post(GITHUB_OAUTH_TOKEN_URL, data={
                "client_id": settings.github_oauth_client_id,
                "client_secret": settings.github_oauth_client_secret,
                "code": code, "redirect_uri": settings.github_oauth_redirect_uri,
            }, headers={"Accept": "application/json", "User-Agent": "AI-Ecosystem"})
            token_response.raise_for_status()
            token_document = token_response.json()
            if not isinstance(token_document, dict) or token_document.get("error"):
                return _github_oauth_return("failed")
            access_token = str(token_document.get("access_token") or "").strip()
            if not access_token:
                return _github_oauth_return("failed")
            account_response = await client.get(GITHUB_API_URL + "/user", headers={
                "Authorization": "Bearer " + access_token,
                "Accept": "application/vnd.github+json", "User-Agent": "AI-Ecosystem",
            })
            account_response.raise_for_status()
            account_document = account_response.json()
            if not isinstance(account_document, dict) or not account_document.get("login"):
                return _github_oauth_return("failed")
        encrypted_token = encrypt_secret(access_token)
        provider = await session.scalar(select(Provider).where(Provider.provider_type == "github"))
        account_login = str(account_document.get("login") or "").strip()
        if provider is None:
            session.add(Provider(id=str(uuid4()), provider_type="github",
                                 name=f"GitHub account (@{account_login})",
                                 api_base=GITHUB_API_URL, api_key_encrypted=encrypted_token, enabled=True))
        else:
            # Provider.provider_type is unique: this overwrites the one workspace
            # GitHub identity rather than accumulating multiple connected accounts.
            provider.name = f"GitHub account (@{account_login})"
            provider.api_base = GITHUB_API_URL
            provider.api_key_encrypted = encrypted_token
            provider.enabled = True
            provider.updated_at = datetime.now(timezone.utc)
        active_notifications = list((await session.scalars(select(ServiceNotification).where(
            ServiceNotification.service == "github",
            ServiceNotification.status.in_(["active", "dismissed"]),
        ))).all())
        resume_run_ids = {
            notification.run_id for notification in active_notifications if notification.run_id
        }
        # Reauthorization replaces the workspace's single GitHub token. Revoke
        # approvals bound to the old token and require fresh per-agent grants.
        resumed_github_runs = await _invalidate_github_oauth_integration(
            session,
            connected=True,
            reason="GitHub OAuth credentials changed while this action was awaiting owner approval.",
        )
        resolved_at = datetime.now(timezone.utc)
        for notification in active_notifications:
            notification.status = "resolved"
            notification.resolved_at = resolved_at
        await session.commit()
        queued_run_ids = set()
        for run_id, saved_request in resumed_github_runs:
            queued_run_ids.add(run_id)
            schedule_queued_run(run_id, saved_request)
        for run_id in resume_run_ids - queued_run_ids:
            schedule_paused_run_resume(run_id)
        return _github_oauth_return("connected")
    except (httpx.HTTPError, ValueError, RuntimeError, TypeError, AttributeError):
        await session.rollback()
        return _github_oauth_return("failed")


@app.delete("/api/v1/auth/github")
async def disconnect_github_oauth(session: AsyncSession = Depends(get_session)):
    """Remove the one GitHub OAuth credential saved for this workspace."""
    provider = await session.scalar(
        select(Provider).where(Provider.provider_type == "github")
    )
    if provider is not None:
        provider.api_key_encrypted = None
        provider.enabled = False
        provider.name = "GitHub account"
        provider.api_base = GITHUB_API_URL
        provider.updated_at = datetime.now(timezone.utc)
    resumed_runs = await _invalidate_github_oauth_integration(
        session,
        connected=False,
        reason="GitHub was disconnected while this action was awaiting owner approval.",
    )
    await session.commit()
    for run_id, saved_request in resumed_runs:
        schedule_queued_run(run_id, saved_request)
    return {"disconnected": True}


GOOGLE_OAUTH_STATE_COOKIE = "ai_ecosystem_google_oauth_state"
GOOGLE_OAUTH_VERIFIER_COOKIE = "ai_ecosystem_google_oauth_verifier"
GOOGLE_OAUTH_STATE_MAX_AGE = 600
GOOGLE_OAUTH_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"


def _google_oauth_is_configured() -> bool:
    return bool(
        settings.google_oauth_client_id
        and settings.google_oauth_client_secret
        and settings.google_oauth_redirect_uri
    )


def _google_oauth_return(status: str) -> RedirectResponse:
    response = RedirectResponse(
        settings.public_app_url.rstrip("/") + "/?service_auth=google&status=" + status,
        status_code=303,
    )
    for cookie_name in (GOOGLE_OAUTH_STATE_COOKIE, GOOGLE_OAUTH_VERIFIER_COOKIE):
        response.delete_cookie(
            cookie_name,
            path="/api/v1/auth/google",
            secure=settings.app_env == "production",
            httponly=True,
            samesite="lax",
        )
    return response


@app.get("/api/v1/auth/google/start")
async def start_google_oauth():
    """Start owner-initiated Google Workspace OAuth with state and PKCE."""
    if not _google_oauth_is_configured():
        raise HTTPException(
            status_code=503,
            detail=(
                "Google account linking is not configured. Set GOOGLE_OAUTH_CLIENT_ID, "
                "GOOGLE_OAUTH_CLIENT_SECRET, and GOOGLE_OAUTH_REDIRECT_URI."
            ),
        )
    redirect_uri = str(settings.google_oauth_redirect_uri or "").strip()
    if settings.app_env == "production" and not redirect_uri.startswith("https://"):
        raise HTTPException(status_code=503, detail="Google OAuth requires an HTTPS callback URL in production.")

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    authorization_url = GOOGLE_OAUTH_AUTHORIZE_URL + "?" + urlencode({
        "client_id": settings.google_oauth_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(GOOGLE_OAUTH_SCOPES),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    })
    response = RedirectResponse(authorization_url, status_code=302)
    cookie_options = {
        "max_age": GOOGLE_OAUTH_STATE_MAX_AGE,
        "httponly": True,
        "secure": settings.app_env == "production",
        "samesite": "lax",
        "path": "/api/v1/auth/google",
    }
    response.set_cookie(GOOGLE_OAUTH_STATE_COOKIE, state, **cookie_options)
    response.set_cookie(GOOGLE_OAUTH_VERIFIER_COOKIE, verifier, **cookie_options)
    return response


@app.get("/api/v1/auth/google/callback")
async def google_oauth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    session: AsyncSession = Depends(get_session),
):
    cookie_state = request.cookies.get(GOOGLE_OAUTH_STATE_COOKIE, "")
    verifier = request.cookies.get(GOOGLE_OAUTH_VERIFIER_COOKIE, "")
    if (
        not state
        or not cookie_state
        or not verifier
        or not hmac.compare_digest(state, cookie_state)
    ):
        return _google_oauth_return("state_error")
    if error or not code:
        return _google_oauth_return("denied")
    if not _google_oauth_is_configured():
        return _google_oauth_return("not_configured")

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=8.0),
            follow_redirects=False,
        ) as client:
            token_response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.google_oauth_client_id,
                    "client_secret": settings.google_oauth_client_secret,
                    "code": code,
                    "code_verifier": verifier,
                    "redirect_uri": settings.google_oauth_redirect_uri,
                    "grant_type": "authorization_code",
                },
                headers={"Accept": "application/json"},
            )
            token_response.raise_for_status()
            token_document = token_response.json()
            if not isinstance(token_document, dict) or token_document.get("error"):
                return _google_oauth_return("failed")
            access_token = str(token_document.get("access_token") or "").strip()
            if not access_token:
                return _google_oauth_return("failed")

            granted_scopes = set(str(token_document.get("scope") or "").split())
            if not GOOGLE_DATA_SCOPES.issubset(granted_scopes):
                return _google_oauth_return("scope_error")

            account_response = await client.get(
                GOOGLE_USERINFO_URL,
                headers={
                    "Authorization": "Bearer " + access_token,
                    "Accept": "application/json",
                },
            )
            account_response.raise_for_status()
            account_document = account_response.json()
            if (
                not isinstance(account_document, dict)
                or not account_document.get("sub")
                or not account_document.get("email")
                or account_document.get("email_verified") is not True
            ):
                return _google_oauth_return("failed")

        existing = await session.get(WorkspaceOAuthAccount, GOOGLE_PROVIDER)
        refresh_token = str(token_document.get("refresh_token") or "").strip()
        if not refresh_token and existing is not None:
            try:
                old_credentials = json.loads(
                    decrypt_secret(existing.credential_encrypted) or "{}"
                )
                refresh_token = str(old_credentials.get("refresh_token") or "").strip()
            except (ValueError, TypeError, RuntimeError):
                refresh_token = ""
        if not refresh_token:
            return _google_oauth_return("missing_refresh_token")

        expires_in = max(60, min(int(token_document.get("expires_in") or 3600), 86400))
        credential_document = {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": str(token_document.get("token_type") or "Bearer"),
        }
        encrypted = encrypt_secret(
            json.dumps(credential_document, separators=(",", ":"))
        )
        now = datetime.now(timezone.utc)
        if existing is None:
            existing = WorkspaceOAuthAccount(
                id=GOOGLE_PROVIDER,
                provider=GOOGLE_PROVIDER,
                account_subject=str(account_document["sub"])[:255],
                account_email=str(account_document["email"])[:320],
                granted_scopes=sorted(granted_scopes),
                credential_encrypted=encrypted,
                token_expires_at=now + timedelta(seconds=expires_in),
                connected_at=now,
                updated_at=now,
            )
            session.add(existing)
        else:
            existing.account_subject = str(account_document["sub"])[:255]
            existing.account_email = str(account_document["email"])[:320]
            existing.granted_scopes = sorted(granted_scopes)
            existing.credential_encrypted = encrypted
            existing.token_expires_at = now + timedelta(seconds=expires_in)
            existing.connected_at = now
            existing.updated_at = now

        notifications = list((await session.scalars(select(ServiceNotification).where(
            ServiceNotification.service == "google",
            ServiceNotification.status.in_(["active", "dismissed"]),
        ))).all())
        resume_run_ids = {
            notification.run_id for notification in notifications if notification.run_id
        }
        resolved_at = datetime.now(timezone.utc)
        for notification in notifications:
            notification.status = "resolved"
            notification.resolved_at = resolved_at
        await session.commit()
        for run_id in resume_run_ids:
            schedule_paused_run_resume(run_id)
        return _google_oauth_return("connected")
    except (httpx.HTTPError, ValueError, RuntimeError, TypeError, AttributeError):
        await session.rollback()
        return _google_oauth_return("failed")


@app.get("/api/v1/oauth/google/status")
async def google_oauth_status(session: AsyncSession = Depends(get_session)):
    account = await session.get(WorkspaceOAuthAccount, GOOGLE_PROVIDER)
    return {
        "configured": _google_oauth_is_configured(),
        "connected": account is not None,
        "account_email": account.account_email if account else None,
        "scopes": list(account.granted_scopes or []) if account else [],
        "connected_at": account.connected_at if account else None,
    }


@app.delete("/api/v1/oauth/google")
async def disconnect_google_oauth(session: AsyncSession = Depends(get_session)):
    account = await session.get(WorkspaceOAuthAccount, GOOGLE_PROVIDER)
    if account is None:
        return {"disconnected": True, "provider_revoked": False}
    provider_revoked = False
    try:
        credentials = json.loads(decrypt_secret(account.credential_encrypted) or "{}")
        refresh_token = str(credentials.get("refresh_token") or "")
        if refresh_token:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(10.0, connect=5.0),
                follow_redirects=False,
            ) as client:
                response = await client.post(
                    GOOGLE_REVOKE_URL,
                    data={"token": refresh_token},
                )
                provider_revoked = response.status_code == 200
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError):
        provider_revoked = False
    await session.delete(account)
    await session.commit()
    return {"disconnected": True, "provider_revoked": provider_revoked}


def provider_output(provider: Provider) -> ProviderOut:
    return ProviderOut(
        id=provider.id,
        provider_type=provider.provider_type,
        name=provider.name,
        api_base=provider.api_base,
        enabled=provider.enabled,
        has_api_key=bool(provider.api_key_encrypted),
        created_at=provider.created_at,
    )


async def require_provider_for_model(model: str, session: AsyncSession) -> None:
    provider_prefix = model.split("/", 1)[0]
    provider_id = await session.scalar(
        select(Provider.id).where(Provider.provider_type == provider_prefix)
    )
    if provider_id is None:
        raise HTTPException(
            status_code=400,
            detail=f"Provider prefix '{provider_prefix}' is not configured. Add the provider before saving this agent.",
        )


@app.get("/api/v1/readiness")
async def kernel_readiness(session: AsyncSession = Depends(get_session)):
    """Report database/schema readiness and safe configuration counts for operators."""
    try:
        await session.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable.") from exc

    try:
        current_revisions = sorted(set(
            str(value)
            for value in (await session.scalars(
                text("SELECT version_num FROM alembic_version")
            )).all()
        ))
    except SQLAlchemyError:
        await session.rollback()
        current_revisions = []

    head_revisions = current_alembic_heads()
    schema_current = bool(head_revisions) and current_revisions == head_revisions

    enabled_agents = None
    configured_model_providers = None
    agents_with_configured_model_provider = None
    unreadable_provider_credentials = None
    connected_tools = None
    private_repositories = None
    agents_with_private_repositories = None
    shared_repositories = None
    workflow_mode = None
    auto_spawn_enabled = None
    value_delivery_counts = None

    if schema_current:
        enabled_agent_models = list((await session.scalars(
            select(Agent.model).where(Agent.enabled.is_(True))
        )).all())
        enabled_agents = len(enabled_agent_models)
        enabled_web_research_models = list((await session.scalars(
            select(Agent.model).where(
                Agent.enabled.is_(True),
                Agent.web_research_enabled.is_(True),
            )
        )).all())
        web_research_configured = bool(settings.tavily_api_key)
        # The orchestrator preloads agent model providers plus shared service
        # providers (OpenAI, fal.ai, Resend and GitHub) for ordinary workflows.
        # Mirror that complete set: an unreadable optional adapter credential can
        # still abort provider loading before the agent starts.
        service_provider_types = {"openai", "fal", "fal_ai", "falai", "resend", "github"}
        runtime_provider_types = service_provider_types.union(
            str(model or "").split("/", 1)[0]
            for model in enabled_agent_models
            if str(model or "").split("/", 1)[0]
        )
        provider_rows = list((await session.scalars(
            select(Provider).where(
                Provider.enabled.is_(True),
                Provider.provider_type.in_(runtime_provider_types),
            )
        )).all())
        service_only_provider_types = {"github", "fal", "fal_ai", "falai", "resend"}
        configured_provider_types: set[str] = set()
        unreadable_provider_credentials = 0
        for provider_row in provider_rows:
            decrypted_key = None
            if provider_row.api_key_encrypted:
                try:
                    decrypted_key = decrypt_secret(provider_row.api_key_encrypted)
                except (RuntimeError, TypeError, ValueError, UnicodeError):
                    # Invalid ciphertext or a mismatched ENCRYPTION_KEY must not
                    # turn a diagnostic endpoint into a 500 or leak credential data.
                    unreadable_provider_credentials += 1
                    continue

            if provider_row.provider_type in service_only_provider_types:
                continue
            if provider_row.provider_type == "ollama":
                # Ollama requires its API base but the runtime permits no API key.
                if str(provider_row.api_base or "").strip():
                    configured_provider_types.add(str(provider_row.provider_type))
            elif decrypted_key:
                configured_provider_types.add(str(provider_row.provider_type))

        configured_model_providers = len(configured_provider_types)
        agents_with_configured_model_provider = sum(
            1
            for model in enabled_agent_models
            if str(model or "").split("/", 1)[0] in configured_provider_types
        )
        connected_tools = int(await session.scalar(
            select(func.count(IntegrationConnection.id)).where(
                IntegrationConnection.enabled.is_(True),
                IntegrationConnection.connection_status == "connected",
            )
        ) or 0)
        repository_counts = (
            await session.execute(
                select(WorkspaceRepository.scope, func.count(WorkspaceRepository.id))
                .group_by(WorkspaceRepository.scope)
            )
        ).all()
        scope_counts = {str(scope): int(count) for scope, count in repository_counts}
        private_repositories = scope_counts.get("agent", 0)
        agents_with_private_repositories = int(await session.scalar(
            select(func.count(WorkspaceRepository.id))
            .join(Agent, WorkspaceRepository.owner_agent_id == Agent.id)
            .where(
                WorkspaceRepository.scope == "agent",
                Agent.enabled.is_(True),
            )
        ) or 0)
        shared_repositories = sum(
            scope_counts.get(scope, 0)
            for scope in ("group", "workspace", "user_shared", "ecosystem")
        )
        web_research_agents_with_configured_model_provider = sum(
            1
            for model in enabled_web_research_models
            if str(model or "").split("/", 1)[0] in configured_provider_types
        )

        income_status_rows = await session.execute(
            select(
                IncomeOpportunityLead.status,
                func.count(IncomeOpportunityLead.id),
            ).group_by(IncomeOpportunityLead.status)
        )
        income_status_counts = {
            str(status): int(count)
            for status, count in income_status_rows.all()
        }
        income_leads_total = sum(income_status_counts.values())
        income_open_research_leads = sum(
            income_status_counts.get(status, 0)
            for status in ("discovered", "assessed", "eligible")
        )
        income_expired_leads = income_status_counts.get("expired", 0)
        income_economics_complete_leads = int(await session.scalar(
            select(func.count(IncomeOpportunityLead.id)).where(
                IncomeOpportunityLead.economics_complete.is_(True)
            )
        ) or 0)

        # Aggregate the entire value-delivery path without exposing product,
        # prospect, buyer, invoice, or provider details.
        value_delivery_row = (await session.execute(
            select(
                select(func.count(WorkspaceProduct.id))
                .scalar_subquery()
                .label("workspace_products"),
                select(func.count(WorkspaceProductValidationEvidence.id))
                .where(WorkspaceProductValidationEvidence.owner_confirmed.is_(True))
                .scalar_subquery()
                .label("buyer_validation_events"),
                select(func.count(WorkspaceProductValidationEvidence.id))
                .where(
                    WorkspaceProductValidationEvidence.owner_confirmed.is_(True),
                    WorkspaceProductValidationEvidence.outcome == "positive",
                )
                .scalar_subquery()
                .label("positive_buyer_validation_events"),
                select(func.count(WorkspaceProductChannelPerformanceSnapshot.id))
                .where(WorkspaceProductChannelPerformanceSnapshot.owner_confirmed.is_(True))
                .scalar_subquery()
                .label("channel_measurements"),
                select(func.count(WorkspaceProductProspectStageEvent.id))
                .where(WorkspaceProductProspectStageEvent.owner_confirmed.is_(True))
                .scalar_subquery()
                .label("prospect_stage_events"),
                select(func.count(WorkspaceProductCommercialPilot.id))
                .where(
                    WorkspaceProductCommercialPilot.owner_confirmed.is_(True),
                    WorkspaceProductCommercialPilot.event_source == "owner_attestation",
                )
                .scalar_subquery()
                .label("accepted_paid_pilots"),
                select(func.count(IncomeLedgerEntry.id))
                .where(
                    IncomeLedgerEntry.status == "received",
                    IncomeLedgerEntry.signature_verified.is_(True),
                    IncomeLedgerEntry.actual_income_verified.is_(True),
                )
                .scalar_subquery()
                .label("verified_income_receipts"),
            )
        )).one()
        value_delivery_counts = {
            "workspace_products_total": int(value_delivery_row.workspace_products or 0),
            "buyer_validation_events_total": int(value_delivery_row.buyer_validation_events or 0),
            "buyer_validation_positive_events_total": int(
                value_delivery_row.positive_buyer_validation_events or 0
            ),
            "channel_measurements_total": int(value_delivery_row.channel_measurements or 0),
            "prospect_stage_events_total": int(value_delivery_row.prospect_stage_events or 0),
            "accepted_paid_pilots_total": int(value_delivery_row.accepted_paid_pilots or 0),
            "verified_income_receipts_total": int(value_delivery_row.verified_income_receipts or 0),
        }

        diagram = await session.get(WorkflowDiagram, "workspace")
        workflow_mode = getattr(diagram, "operating_mode", None) or "unsupervised"
        auto_spawn_enabled = (
            bool(diagram.auto_spawn_enabled) if diagram is not None else True
        )

    report = build_kernel_readiness_report(
        database_ok=True,
        current_revisions=current_revisions,
        head_revisions=head_revisions,
        enabled_agents=enabled_agents,
        configured_model_providers=configured_model_providers,
        agents_with_configured_model_provider=agents_with_configured_model_provider,
        unreadable_provider_credentials=unreadable_provider_credentials,
        connected_tools=connected_tools,
        private_repositories=private_repositories,
        agents_with_private_repositories=agents_with_private_repositories,
        shared_repositories=shared_repositories,
        workflow_mode=workflow_mode,
        auto_spawn_enabled=auto_spawn_enabled,
        built_in_job_search_sources=(
            list(BUILT_IN_JOB_SEARCH_SOURCES) if schema_current else None
        ),
        web_research_configured=(
            web_research_configured if schema_current else None
        ),
        enabled_agents_with_web_research=(
            len(enabled_web_research_models) if schema_current else None
        ),
        web_research_agents_with_configured_model_provider=(
            web_research_agents_with_configured_model_provider if schema_current else None
        ),
        income_leads_total=income_leads_total if schema_current else None,
        income_open_research_leads=income_open_research_leads if schema_current else None,
        income_expired_leads=income_expired_leads if schema_current else None,
        income_economics_complete_leads=(
            income_economics_complete_leads if schema_current else None
        ),
        **(value_delivery_counts if schema_current and value_delivery_counts is not None else {
            "workspace_products_total": None,
            "buyer_validation_events_total": None,
            "buyer_validation_positive_events_total": None,
            "channel_measurements_total": None,
            "prospect_stage_events_total": None,
            "accepted_paid_pilots_total": None,
            "verified_income_receipts_total": None,
        }),
    )
    return JSONResponse(
        status_code=200 if schema_current else 503,
        content=report,
    )


@app.get("/api/v1/health")
async def health(session: AsyncSession = Depends(get_session)):
    try:
        await session.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable.") from exc
    return {
        "status": "ok",
        "database": "ok",
        "service": "ai-ecosystem-api",
        "version": "0.2.0",
    }



@app.post("/api/v1/webhooks/income/{provider}")
async def ingest_income_webhook(
    provider: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Accept normalized payout events from a timestamped HMAC-authenticated relay."""
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,49}", provider):
        raise HTTPException(status_code=404, detail="Unknown income webhook provider.")

    secret = settings.income_webhook_secret_for(provider)
    if not secret:
        if settings.income_webhook_secrets:
            raise HTTPException(status_code=404, detail="This income webhook provider is not configured.")
        raise HTTPException(status_code=503, detail="Income webhook ingress is not configured.")

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="Income webhook requires application/json.")

    content_length = request.headers.get("content-length")
    if content_length:
        if not content_length.isdigit():
            raise HTTPException(status_code=400, detail="Invalid content length.")
        if int(content_length) > MAX_INCOME_WEBHOOK_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Income webhook payload is too large.")

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_INCOME_WEBHOOK_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Income webhook payload is too large.")
        body.extend(chunk)
    raw_body = bytes(body)

    signature = request.headers.get("x-income-signature", "")
    if not verify_income_webhook_signature(provider, raw_body, signature, secret):
        raise HTTPException(status_code=401, detail="Invalid or expired income webhook signature.")

    try:
        payload = IncomeWebhookEventIn.model_validate_json(raw_body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid normalized payout event.") from exc

    normalized_event = payload.model_dump(mode="json")
    normalized_event.update(
        {
            "provider": provider,
            "signature_verified": True,
            "actual_income_verified": payload.destination_status in {"credited", "settled"},
        }
    )
    try:
        result = await record_verified_payout_event(session, normalized_event)
        await session.commit()
    except IncomeLedgerEventConflict as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except IntegrityError as exc:
        await session.rollback()
        existing = await session.scalar(
            select(IncomeLedgerEntry).where(
                IncomeLedgerEntry.provider == provider,
                IncomeLedgerEntry.provider_event_id == payload.event_id,
            )
        )
        if existing is None:
            raise HTTPException(status_code=409, detail="Conflicting payout event could not be recorded.") from exc
        # A concurrent insert may have won the unique event-ID race. Recheck
        # the complete payload rather than treating every collision as a retry.
        try:
            result = await record_verified_payout_event(session, normalized_event)
        except IncomeLedgerEventConflict as conflict:
            await session.rollback()
            raise HTTPException(status_code=409, detail=str(conflict)) from conflict

    return {
        "accepted": True,
        "duplicate": result["duplicate"],
        "ledger_entry_id": result["entry_id"],
        "ledger_status": result["status"],
        "actual_income_verified": result["actual_income_verified"],
    }


@app.get(
    "/api/v1/income-opportunities",
    response_model=list[IncomeOpportunityLeadOut],
)
async def list_income_opportunities(
    status: str | None = None,
    category: str | None = None,
    currency: str | None = None,
    economics_complete: bool | None = None,
    search: str | None = None,
    min_gross_payout: Decimal | None = None,
    sort_by: str = "last_seen",
    sort_order: str = "desc",
    limit: int = 50,
    offset: int = 0,
    session: AsyncSession = Depends(get_session),
):
    """Search and sort durable opportunity leads; these are not applications or earnings."""
    if status is not None and status not in INCOME_STATES:
        raise HTTPException(status_code=400, detail="Unknown income opportunity status.")
    if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
        raise HTTPException(status_code=400, detail="Income opportunity pagination is outside supported bounds.")

    normalized_category = " ".join(str(category or "").split()).casefold()
    if len(normalized_category) > 80:
        raise HTTPException(status_code=400, detail="Income opportunity category is too long.")
    normalized_currency = " ".join(str(currency or "").split()).upper()
    if normalized_currency and (
        not 3 <= len(normalized_currency) <= 8 or not normalized_currency.isalnum()
    ):
        raise HTTPException(status_code=400, detail="Income opportunity currency filter is invalid.")
    normalized_search = " ".join(str(search or "").split())
    if len(normalized_search) > 160:
        raise HTTPException(status_code=400, detail="Income opportunity search text is too long.")
    if min_gross_payout is not None and (
        min_gross_payout < 0 or min_gross_payout > Decimal("1000000000000000")
    ):
        raise HTTPException(status_code=400, detail="Minimum payout filter is outside supported bounds.")
    allowed_sorts = {"last_seen", "discovered", "gross_payout", "name"}
    if sort_by not in allowed_sorts or sort_order not in {"asc", "desc"}:
        raise HTTPException(status_code=400, detail="Income opportunity sort is not supported.")

    statement = select(IncomeOpportunityLead)
    if status is not None:
        statement = statement.where(IncomeOpportunityLead.status == status)
    if normalized_category:
        statement = statement.where(func.lower(IncomeOpportunityLead.category) == normalized_category)
    if normalized_currency:
        statement = statement.where(func.upper(IncomeOpportunityLead.payout_currency) == normalized_currency)
    if economics_complete is not None:
        statement = statement.where(IncomeOpportunityLead.economics_complete.is_(economics_complete))
    if min_gross_payout is not None:
        statement = statement.where(IncomeOpportunityLead.gross_payout >= min_gross_payout)
    if normalized_search:
        # Escape SQL LIKE wildcards so user text is treated as a literal substring.
        escaped_search = (
            normalized_search.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped_search}%"
        statement = statement.where(or_(
            IncomeOpportunityLead.name.ilike(pattern, escape="\\"),
            IncomeOpportunityLead.category.ilike(pattern, escape="\\"),
            IncomeOpportunityLead.source_name.ilike(pattern, escape="\\"),
            IncomeOpportunityLead.source_url.ilike(pattern, escape="\\"),
            IncomeOpportunityLead.evidence_title.ilike(pattern, escape="\\"),
            IncomeOpportunityLead.evidence_excerpt.ilike(pattern, escape="\\"),
        ))

    sort_columns = {
        "last_seen": IncomeOpportunityLead.last_seen_at,
        "discovered": IncomeOpportunityLead.discovered_at,
        "gross_payout": IncomeOpportunityLead.gross_payout,
        "name": func.lower(IncomeOpportunityLead.name),
    }
    primary_order = (
        sort_columns[sort_by].desc()
        if sort_order == "desc"
        else sort_columns[sort_by].asc()
    )
    if sort_by == "gross_payout":
        primary_order = primary_order.nulls_last()
    statement = statement.order_by(
        primary_order,
        IncomeOpportunityLead.last_seen_at.desc(),
        IncomeOpportunityLead.id.asc(),
    ).offset(offset).limit(limit)
    return list((await session.scalars(statement)).all())


@app.post(
    "/api/v1/income-opportunities/{lead_id}/assess",
    response_model=IncomeOpportunityLeadOut,
)
async def assess_income_opportunity(
    lead_id: str,
    payload: IncomeOpportunityAssessmentIn,
    session: AsyncSession = Depends(get_session),
):
    """Save an owner-reviewed opportunity assessment; never execute external actions."""
    lead = await session.get(IncomeOpportunityLead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status not in {"discovered", "assessed"}:
        raise HTTPException(
            status_code=409,
            detail="Only discovered or previously assessed opportunities can be reassessed.",
        )
    try:
        assessment = build_income_opportunity_assessment({
            **payload.model_dump(mode="python"),
            "name": lead.name,
            "category": lead.category,
        })
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    lead.assessment = assessment
    lead.assessment_evidence = payload.evidence_note
    lead.assessed_at = datetime.now(timezone.utc)
    lead.status = "assessed"
    if payload.gross_payout is not None:
        lead.gross_payout = payload.gross_payout
    if payload.estimated_hours is not None:
        lead.estimated_hours = payload.estimated_hours
    if payload.payout_currency is not None:
        lead.payout_currency = payload.payout_currency
    lead.economics_complete = bool(
        lead.gross_payout is not None
        and lead.estimated_hours is not None
        and lead.payout_currency
    )
    # Assessment is decision support, not proof of application, approval or cash.
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/qualify",
    response_model=IncomeOpportunityLeadOut,
)
async def qualify_income_opportunity(
    lead_id: str,
    payload: IncomeOpportunityQualificationIn,
    session: AsyncSession = Depends(get_session),
):
    """Record an explicit owner qualification decision; do not apply or contact anyone."""
    lead = await session.get(IncomeOpportunityLead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "assessed":
        raise HTTPException(
            status_code=409,
            detail="Only assessed opportunities can be qualified.",
        )

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    assessment_inputs = assessment.get("inputs")
    score = assessment.get("score")
    if (
        assessment.get("assessment_status") != "scored"
        or not isinstance(assessment_inputs, dict)
        or assessment_inputs.get("source_verified") is not True
        or not isinstance(score, dict)
        or score.get("eligible_for_consideration") is not True
    ):
        raise HTTPException(
            status_code=409,
            detail="Qualification requires a complete assessment that is eligible for further consideration.",
        )
    if payload.owner_confirmed is not True:
        raise HTTPException(
            status_code=422,
            detail="Explicit owner confirmation is required before qualification.",
        )

    try:
        transition = transition_income_opportunity(
            {
                "status": lead.status,
                "actual_income_verified": lead.actual_income_verified is True,
            },
            "eligible",
            evidence=payload.evidence_note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    qualified_at = datetime.now(timezone.utc)
    lead.status = transition["status"]
    lead.assessment = {
        **assessment,
        "qualification": {
            "owner_confirmed": True,
            "evidence_note": payload.evidence_note,
            "qualified_at": qualified_at.isoformat(),
            "status_evidence": transition["status_evidence"],
        },
        "actual_income_verified": False,
        "score_is_not_authorization": True,
    }
    # Qualification is a pipeline decision only. It does not submit an application,
    # authorize an external write, or attest that any money has been earned.
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


_INCOME_PREPARATION_CONTENT_FIELDS = (
    "destination_url",
    "recipient_name",
    "subject",
    "proposed_compensation",
    "payment_terms",
    "opening",
    "proposal_body",
    "delivery_plan",
    "milestones",
    "risks_and_assumptions",
)


def _income_opportunity_preparation_hash(preparation: dict) -> str:
    """Hash the complete user-visible draft and destination, excluding audit metadata."""
    content = {key: preparation.get(key) for key in _INCOME_PREPARATION_CONTENT_FIELDS}
    serialized = json.dumps(
        content,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _income_opportunity_invoice_hash(invoice: dict) -> str:
    """Hash billable fields while excluding approval, issue and payment audit metadata."""
    fields = (
        "invoice_number", "client_name", "billing_contact", "description",
        "currency", "subtotal", "tax_amount", "total_amount", "due_date", "payment_terms",
    )
    content = {key: invoice.get(key) for key in fields}
    serialized = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _income_opportunity_invoice_amounts(invoice: dict) -> tuple[Decimal, Decimal, Decimal]:
    try:
        subtotal = Decimal(str(invoice.get("subtotal")))
        tax_amount = Decimal(str(invoice.get("tax_amount")))
        total = Decimal(str(invoice.get("total_amount")))
    except Exception as exc:
        raise HTTPException(status_code=409, detail="Invoice amounts are invalid.") from exc
    if (
        not subtotal.is_finite() or not tax_amount.is_finite() or not total.is_finite()
        or subtotal <= 0 or tax_amount < 0 or total != subtotal + tax_amount
    ):
        raise HTTPException(status_code=409, detail="Invoice amount integrity check failed.")
    return subtotal, tax_amount, total


def _income_opportunity_can_prepare(assessment: dict) -> bool:
    qualification = assessment.get("qualification")
    inputs = assessment.get("inputs")
    score = assessment.get("score")
    return bool(
        isinstance(qualification, dict)
        and qualification.get("owner_confirmed") is True
        and isinstance(inputs, dict)
        and inputs.get("source_verified") is True
        and assessment.get("assessment_status") == "scored"
        and isinstance(score, dict)
        and score.get("eligible_for_consideration") is True
    )


@app.post(
    "/api/v1/income-opportunities/{lead_id}/prepare",
    response_model=IncomeOpportunityLeadOut,
)
async def prepare_income_opportunity(
    lead_id: str,
    payload: IncomeOpportunityPreparationIn,
    session: AsyncSession = Depends(get_session),
):
    """Save a tailored proposal draft. Saving never submits or sends it."""
    lead = await session.get(IncomeOpportunityLead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status not in {"eligible", "prepared"}:
        raise HTTPException(
            status_code=409,
            detail="Only qualified opportunities can have a proposal prepared.",
        )

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    if not _income_opportunity_can_prepare(assessment):
        raise HTTPException(
            status_code=409,
            detail="Preparation requires an owner-qualified, source-verified and consideration-eligible assessment.",
        )

    draft_content = payload.model_dump(mode="json")
    draft_hash = _income_opportunity_preparation_hash(draft_content)
    previous = assessment.get("preparation")
    previous = previous if isinstance(previous, dict) else {}
    previous_attempt = previous.get("submission_attempt")
    if (
        isinstance(previous_attempt, dict)
        and previous_attempt.get("status") in {"ready_for_manual_submission", "outcome_unknown"}
    ):
        raise HTTPException(
            status_code=409,
            detail="Resolve the active or uncertain submission attempt before editing this proposal.",
        )
    previous_approval = previous.get("approval")
    # An unchanged draft retains its approval; any content or destination change
    # invalidates it because the approval is bound to this exact SHA-256 digest.
    retained_approval = (
        previous_approval
        if previous.get("draft_hash") == draft_hash
        and isinstance(previous_approval, dict)
        and previous_approval.get("draft_hash") == draft_hash
        else None
    )
    prepared_at = datetime.now(timezone.utc)
    approval_history = previous.get("approval_history")
    if not isinstance(approval_history, list):
        approval_history = []
    if previous_approval and not retained_approval:
        approval_history = [
            *approval_history,
            {
                **previous_approval,
                "status": "invalidated_by_draft_change",
                "invalidated_at": prepared_at.isoformat(),
            },
        ]
    submission_attempts = previous.get("submission_attempts")
    if not isinstance(submission_attempts, list):
        submission_attempts = []
    preparation = {
        **draft_content,
        "version": 1,
        "draft_hash": draft_hash,
        "prepared_at": prepared_at.isoformat(),
        "approval": retained_approval,
        "approval_history": approval_history,
        "submission_attempts": submission_attempts,
        "submission_attempt": previous.get("submission_attempt"),
    }

    if lead.status == "eligible":
        try:
            transition = transition_income_opportunity(
                {"status": lead.status, "actual_income_verified": lead.actual_income_verified is True},
                "prepared",
                evidence=f"Proposal draft saved for destination {payload.destination_url}",
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        lead.status = transition["status"]

    lead.assessment = {
        **assessment,
        "preparation": preparation,
        "actual_income_verified": False,
    }
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/prepare/approve",
    response_model=IncomeOpportunityLeadOut,
)
async def approve_income_opportunity_preparation(
    lead_id: str,
    payload: IncomeOpportunityPreparationApprovalIn,
    session: AsyncSession = Depends(get_session),
):
    """Approve one exact proposal draft for one destination; do not submit it."""
    lead = await session.get(IncomeOpportunityLead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "prepared":
        raise HTTPException(
            status_code=409,
            detail="Only prepared opportunities can receive a draft approval.",
        )

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    preparation = assessment.get("preparation")
    if not isinstance(preparation, dict):
        raise HTTPException(status_code=409, detail="No saved proposal draft is available.")
    recomputed_hash = _income_opportunity_preparation_hash(preparation)
    stored_hash = str(preparation.get("draft_hash") or "")
    if (
        not hmac.compare_digest(recomputed_hash, stored_hash)
        or not hmac.compare_digest(recomputed_hash, payload.draft_hash)
    ):
        raise HTTPException(
            status_code=409,
            detail="The saved draft or destination has changed. Review and save the current version before approving it.",
        )
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Explicit owner confirmation is required.")

    previous_approval = preparation.get("approval")
    attempts = preparation.get("submission_attempts")
    attempts = attempts if isinstance(attempts, list) else []
    current_attempt = preparation.get("submission_attempt")
    can_reapprove_after_declined_handoff = (
        isinstance(current_attempt, dict)
        and current_attempt.get("status") == "owner_reported_not_submitted"
        and isinstance(previous_approval, dict)
        and previous_approval.get("status") == "consumed_for_handoff"
    )
    if isinstance(previous_approval, dict) and previous_approval.get("status") == "approved_for_submission":
        raise HTTPException(
            status_code=409,
            detail="This exact draft already has an active approval. Start its one-time handoff first.",
        )
    if (
        isinstance(previous_approval, dict)
        and previous_approval.get("status") == "consumed_for_handoff"
        and not can_reapprove_after_declined_handoff
    ):
        raise HTTPException(
            status_code=409,
            detail="The previous approval was consumed. Resolve its submission attempt before requesting another approval.",
        )

    approved_at = datetime.now(timezone.utc)
    approval_history = preparation.get("approval_history")
    approval_history = approval_history if isinstance(approval_history, list) else []
    if isinstance(previous_approval, dict):
        approval_history = [*approval_history, previous_approval]
    preparation = {
        **preparation,
        "approval_history": approval_history,
        "approval": {
            "status": "approved_for_submission",
            "owner_confirmed": True,
            "draft_hash": recomputed_hash,
            "destination_url": preparation["destination_url"],
            "evidence_note": payload.evidence_note,
            "approved_at": approved_at.isoformat(),
            "scope": "Exact saved draft and destination only; one manual submission handoff.",
            "submission_performed": False,
            "consumed_at": None,
            "attempt_id": None,
        },
    }
    lead.assessment = {
        **assessment,
        "preparation": preparation,
        "actual_income_verified": False,
    }
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/prepare/start-submission",
    response_model=IncomeOpportunityLeadOut,
)
async def start_income_opportunity_submission(
    lead_id: str,
    payload: IncomeOpportunitySubmissionStartIn,
    session: AsyncSession = Depends(get_session),
):
    """Consume one exact-draft approval for a manual handoff; never submit externally."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "prepared":
        raise HTTPException(status_code=409, detail="Only prepared opportunities can start a submission handoff.")

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    preparation = assessment.get("preparation")
    if not isinstance(preparation, dict):
        raise HTTPException(status_code=409, detail="No saved proposal draft is available.")
    recomputed_hash = _income_opportunity_preparation_hash(preparation)
    stored_hash = str(preparation.get("draft_hash") or "")
    approval = preparation.get("approval")
    if (
        not hmac.compare_digest(recomputed_hash, stored_hash)
        or not hmac.compare_digest(recomputed_hash, payload.draft_hash)
    ):
        raise HTTPException(status_code=409, detail="The proposal or destination changed. Save and approve the current draft first.")
    if not isinstance(approval, dict) or approval.get("status") != "approved_for_submission":
        raise HTTPException(status_code=409, detail="A current owner approval is required for this exact draft.")
    if (
        approval.get("owner_confirmed") is not True
        or approval.get("draft_hash") != recomputed_hash
        or approval.get("destination_url") != preparation.get("destination_url")
        or approval.get("consumed_at") is not None
    ):
        raise HTTPException(status_code=409, detail="The approval is invalid, belongs to another destination, or has already been consumed.")
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Explicit owner confirmation is required to start a submission handoff.")

    current_attempt = preparation.get("submission_attempt")
    if (
        isinstance(current_attempt, dict)
        and current_attempt.get("status") in {"ready_for_manual_submission", "outcome_unknown"}
    ):
        raise HTTPException(
            status_code=409,
            detail="A submission handoff is already active or its outcome is uncertain. Resolve it before retrying.",
        )

    attempt_id = str(uuid4())
    started_at = datetime.now(timezone.utc)
    attempt = {
        "attempt_id": attempt_id,
        "draft_hash": recomputed_hash,
        "destination_url": preparation["destination_url"],
        "status": "ready_for_manual_submission",
        "started_at": started_at.isoformat(),
        "owner_confirmed": True,
        "evidence_note": payload.evidence_note,
        "external_submission_performed": False,
        "outcome": None,
        "reported_at": None,
        "outcome_evidence": None,
    }
    approval_history = preparation.get("approval_history")
    approval_history = approval_history if isinstance(approval_history, list) else []
    attempts = preparation.get("submission_attempts")
    attempts = attempts if isinstance(attempts, list) else []
    consumed_approval = {
        **approval,
        "status": "consumed_for_handoff",
        "consumed_at": started_at.isoformat(),
        "attempt_id": attempt_id,
        "submission_performed": False,
    }
    preparation = {
        **preparation,
        "approval": consumed_approval,
        "approval_history": approval_history,
        "submission_attempts": [*attempts, attempt],
        "submission_attempt": attempt,
    }
    lead.assessment = {
        **assessment,
        "preparation": preparation,
        "actual_income_verified": False,
    }
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/submission-result",
    response_model=IncomeOpportunityLeadOut,
)
async def record_income_opportunity_submission_result(
    lead_id: str,
    payload: IncomeOpportunitySubmissionResultIn,
    session: AsyncSession = Depends(get_session),
):
    """Record an owner-reported submission result; never infer external delivery."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status not in {"prepared", "applied"}:
        raise HTTPException(status_code=409, detail="This opportunity is not awaiting a submission result.")

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    preparation = assessment.get("preparation")
    if not isinstance(preparation, dict):
        raise HTTPException(status_code=409, detail="No prepared proposal is available.")
    attempt = preparation.get("submission_attempt")
    if not isinstance(attempt, dict) or attempt.get("attempt_id") != payload.attempt_id:
        raise HTTPException(status_code=409, detail="Submission attempt ID does not match the active handoff.")
    approval = preparation.get("approval")
    if (
        not isinstance(approval, dict)
        or approval.get("status") != "consumed_for_handoff"
        or approval.get("attempt_id") != payload.attempt_id
    ):
        raise HTTPException(status_code=409, detail="The active attempt does not have a matching consumed approval.")
    current_hash = _income_opportunity_preparation_hash(preparation)
    if not hmac.compare_digest(current_hash, str(preparation.get("draft_hash") or "")):
        raise HTTPException(status_code=409, detail="The saved proposal changed after its submission handoff.")
    if attempt.get("status") not in {"ready_for_manual_submission", "outcome_unknown"}:
        raise HTTPException(status_code=409, detail="This submission attempt has already been resolved.")
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Explicit owner confirmation is required to record a submission outcome.")
    if attempt.get("draft_hash") != preparation.get("draft_hash"):
        raise HTTPException(status_code=409, detail="The active submission attempt no longer matches the saved proposal.")

    reported_at = datetime.now(timezone.utc)
    updated_attempt = {
        **attempt,
        "status": {
            "submitted": "owner_reported_submitted",
            "not_submitted": "owner_reported_not_submitted",
            "outcome_unknown": "outcome_unknown",
        }[payload.outcome],
        "outcome": payload.outcome,
        "reported_at": reported_at.isoformat(),
        "owner_confirmed": True,
        "outcome_evidence": payload.evidence_note,
        "external_submission_performed": payload.outcome == "submitted",
        "outcome_source": "owner_attestation",
    }
    attempts = preparation.get("submission_attempts")
    attempts = attempts if isinstance(attempts, list) else []
    attempts = [
        updated_attempt if isinstance(item, dict) and item.get("attempt_id") == payload.attempt_id else item
        for item in attempts
    ]
    preparation = {
        **preparation,
        "submission_attempt": updated_attempt,
        "submission_attempts": attempts,
    }

    if payload.outcome == "submitted" and lead.status == "prepared":
        try:
            transition = transition_income_opportunity(
                {"status": lead.status, "actual_income_verified": lead.actual_income_verified is True},
                "applied",
                evidence=f"Owner reported external submission: {payload.evidence_note}",
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        lead.status = transition["status"]

    lead.assessment = {
        **assessment,
        "preparation": preparation,
        "actual_income_verified": False,
    }
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/client-response",
    response_model=IncomeOpportunityLeadOut,
)
async def record_income_opportunity_client_response(
    lead_id: str,
    payload: IncomeOpportunityClientResponseIn,
    session: AsyncSession = Depends(get_session),
):
    """Record an owner-attested client response to a manually submitted proposal."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "applied":
        raise HTTPException(
            status_code=409,
            detail="Only an owner-reported submitted opportunity can receive a client response.",
        )

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    preparation = assessment.get("preparation")
    if not isinstance(preparation, dict):
        raise HTTPException(status_code=409, detail="No submitted proposal is available.")
    attempt = preparation.get("submission_attempt")
    if (
        not isinstance(attempt, dict)
        or attempt.get("attempt_id") != payload.attempt_id
        or attempt.get("status") != "owner_reported_submitted"
        or attempt.get("outcome_source") != "owner_attestation"
    ):
        raise HTTPException(
            status_code=409,
            detail="Client response must reference the current owner-reported submission attempt.",
        )
    current_hash = _income_opportunity_preparation_hash(preparation)
    if (
        not hmac.compare_digest(current_hash, str(preparation.get("draft_hash") or ""))
        or attempt.get("draft_hash") != preparation.get("draft_hash")
    ):
        raise HTTPException(
            status_code=409,
            detail="The submitted proposal no longer matches its recorded draft fingerprint.",
        )
    if payload.owner_confirmed is not True:
        raise HTTPException(
            status_code=422,
            detail="Explicit owner confirmation is required to record a client response.",
        )

    recorded_at = datetime.now(timezone.utc)
    response_event = {
        "response_id": str(uuid4()),
        "attempt_id": payload.attempt_id,
        "response": payload.response,
        "owner_confirmed": True,
        "evidence_note": payload.evidence_note,
        "recorded_at": recorded_at.isoformat(),
        "response_source": "owner_attestation",
    }
    response_history = assessment.get("client_response_history")
    response_history = response_history if isinstance(response_history, list) else []

    if payload.response in {"accepted", "declined"}:
        next_status = "accepted" if payload.response == "accepted" else "rejected"
        try:
            transition = transition_income_opportunity(
                {
                    "status": lead.status,
                    "actual_income_verified": lead.actual_income_verified is True,
                },
                next_status,
                evidence=f"Owner-reported client response ({payload.response}): {payload.evidence_note}",
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        lead.status = transition["status"]

    lead.assessment = {
        **assessment,
        "client_response": response_event,
        "client_response_history": [*response_history, response_event],
        "actual_income_verified": False,
    }
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/delivery/start",
    response_model=IncomeOpportunityLeadOut,
)
async def start_income_opportunity_delivery(
    lead_id: str,
    payload: IncomeOpportunityDeliveryStartIn,
    session: AsyncSession = Depends(get_session),
):
    """Start owner-managed delivery against the accepted, hash-bound proposal milestones."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "accepted":
        raise HTTPException(status_code=409, detail="Only an accepted opportunity can start delivery.")

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    preparation = assessment.get("preparation")
    if not isinstance(preparation, dict):
        raise HTTPException(status_code=409, detail="No accepted proposal is available.")
    attempt = preparation.get("submission_attempt")
    client_response = assessment.get("client_response")
    if (
        not isinstance(attempt, dict)
        or attempt.get("status") != "owner_reported_submitted"
        or attempt.get("attempt_id") != payload.attempt_id
        or not isinstance(client_response, dict)
        or client_response.get("response") != "accepted"
        or client_response.get("attempt_id") != payload.attempt_id
    ):
        raise HTTPException(
            status_code=409,
            detail="Delivery requires an owner-reported client acceptance tied to the current submission attempt.",
        )
    current_hash = _income_opportunity_preparation_hash(preparation)
    if (
        not hmac.compare_digest(current_hash, str(preparation.get("draft_hash") or ""))
        or attempt.get("draft_hash") != preparation.get("draft_hash")
    ):
        raise HTTPException(status_code=409, detail="The accepted proposal no longer matches its approved draft fingerprint.")
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Explicit owner confirmation is required to start delivery.")
    if assessment.get("delivery") is not None:
        raise HTTPException(status_code=409, detail="Delivery has already been initialized for this opportunity.")

    agreed_milestones = preparation.get("milestones")
    if not isinstance(agreed_milestones, list) or not agreed_milestones:
        raise HTTPException(
            status_code=409,
            detail="The accepted proposal has no agreed milestones. Add milestones before starting delivery.",
        )

    started_at = datetime.now(timezone.utc)
    milestones = []
    for index, raw_title in enumerate(agreed_milestones):
        title = " ".join(str(raw_title or "").split())[:240]
        if not title:
            continue
        milestone_id = hashlib.sha256(
            f"{current_hash}:{index}:{title}".encode("utf-8")
        ).hexdigest()[:32]
        milestones.append({
            "milestone_id": milestone_id,
            "title": title,
            "status": "pending",
            "started_at": None,
            "completed_at": None,
            "evidence_note": None,
            "history": [],
        })
    if not milestones:
        raise HTTPException(status_code=409, detail="The accepted proposal contains no usable milestones.")

    delivery = {
        "delivery_id": str(uuid4()),
        "submission_attempt_id": payload.attempt_id,
        "proposal_hash": current_hash,
        "status": "in_progress",
        "started_at": started_at.isoformat(),
        "owner_confirmed": True,
        "start_evidence": payload.evidence_note,
        "milestones": milestones,
        "history": [{
            "event_id": str(uuid4()),
            "event": "delivery_started",
            "recorded_at": started_at.isoformat(),
            "owner_confirmed": True,
            "evidence_note": payload.evidence_note,
            "event_source": "owner_attestation",
        }],
        "completed_at": None,
        "completion_evidence": None,
    }
    try:
        transition = transition_income_opportunity(
            {"status": lead.status, "actual_income_verified": lead.actual_income_verified is True},
            "in_progress",
            evidence=f"Owner started delivery: {payload.evidence_note}",
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    lead.status = transition["status"]
    lead.assessment = {
        **assessment,
        "delivery": delivery,
        "actual_income_verified": False,
    }
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/delivery/milestone",
    response_model=IncomeOpportunityLeadOut,
)
async def update_income_opportunity_delivery_milestone(
    lead_id: str,
    payload: IncomeOpportunityMilestoneUpdateIn,
    session: AsyncSession = Depends(get_session),
):
    """Record evidence-backed owner progress for one agreed delivery milestone."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "in_progress":
        raise HTTPException(status_code=409, detail="Only active delivery milestones can be updated.")

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    preparation = assessment.get("preparation")
    delivery = assessment.get("delivery")
    if not isinstance(preparation, dict) or not isinstance(delivery, dict):
        raise HTTPException(status_code=409, detail="No active delivery record is available.")
    if delivery.get("delivery_id") != payload.delivery_id or delivery.get("status") != "in_progress":
        raise HTTPException(status_code=409, detail="Delivery ID does not match the active delivery record.")
    current_hash = _income_opportunity_preparation_hash(preparation)
    if (
        not hmac.compare_digest(current_hash, str(preparation.get("draft_hash") or ""))
        or delivery.get("proposal_hash") != current_hash
    ):
        raise HTTPException(status_code=409, detail="The agreed proposal changed after delivery started.")
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Explicit owner confirmation is required for milestone updates.")

    milestones = delivery.get("milestones")
    milestones = milestones if isinstance(milestones, list) else []
    milestone_index = next(
        (
            index for index, item in enumerate(milestones)
            if isinstance(item, dict) and item.get("milestone_id") == payload.milestone_id
        ),
        None,
    )
    if milestone_index is None:
        raise HTTPException(status_code=404, detail="The milestone is not part of this accepted proposal.")

    milestone = milestones[milestone_index]
    current_state = milestone.get("status")
    allowed_actions = {
        "pending": {"started", "blocked"},
        "in_progress": {"completed", "blocked"},
        "blocked": {"started", "completed"},
        "completed": set(),
    }
    if payload.action not in allowed_actions.get(current_state, set()):
        raise HTTPException(
            status_code=409,
            detail=f"Milestone cannot move from {current_state} to {payload.action}.",
        )

    recorded_at = datetime.now(timezone.utc)
    event = {
        "event_id": str(uuid4()),
        "action": payload.action,
        "recorded_at": recorded_at.isoformat(),
        "owner_confirmed": True,
        "evidence_note": payload.evidence_note,
        "event_source": "owner_attestation",
    }
    updated_milestone = {
        **milestone,
        "status": "in_progress" if payload.action == "started" else payload.action,
        "started_at": (
            milestone.get("started_at") or recorded_at.isoformat()
            if payload.action == "started" else milestone.get("started_at")
        ),
        "completed_at": recorded_at.isoformat() if payload.action == "completed" else milestone.get("completed_at"),
        "evidence_note": payload.evidence_note,
        "history": [*(milestone.get("history") if isinstance(milestone.get("history"), list) else []), event],
    }
    updated_milestones = list(milestones)
    updated_milestones[milestone_index] = updated_milestone
    updated_delivery = {
        **delivery,
        "milestones": updated_milestones,
        "history": [*(delivery.get("history") if isinstance(delivery.get("history"), list) else []), {
            **event,
            "event": "milestone_" + payload.action,
            "milestone_id": payload.milestone_id,
            "milestone_title": milestone.get("title"),
        }],
    }
    lead.assessment = {
        **assessment,
        "delivery": updated_delivery,
        "actual_income_verified": False,
    }
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/delivery/complete",
    response_model=IncomeOpportunityLeadOut,
)
async def complete_income_opportunity_delivery(
    lead_id: str,
    payload: IncomeOpportunityDeliveryCompleteIn,
    session: AsyncSession = Depends(get_session),
):
    """Close delivery only after every agreed milestone has owner-reported completion evidence."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "in_progress":
        raise HTTPException(status_code=409, detail="Only active delivery can be marked complete.")

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    preparation = assessment.get("preparation")
    delivery = assessment.get("delivery")
    if not isinstance(preparation, dict) or not isinstance(delivery, dict):
        raise HTTPException(status_code=409, detail="No active delivery record is available.")
    if delivery.get("delivery_id") != payload.delivery_id or delivery.get("status") != "in_progress":
        raise HTTPException(status_code=409, detail="Delivery ID does not match the active delivery record.")
    current_hash = _income_opportunity_preparation_hash(preparation)
    if (
        not hmac.compare_digest(current_hash, str(preparation.get("draft_hash") or ""))
        or delivery.get("proposal_hash") != current_hash
    ):
        raise HTTPException(status_code=409, detail="The agreed proposal changed after delivery started.")
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Explicit owner confirmation is required to close delivery.")

    milestones = delivery.get("milestones")
    if not isinstance(milestones, list) or not milestones:
        raise HTTPException(status_code=409, detail="Delivery cannot close without agreed milestones.")
    incomplete = [
        item.get("title", "Untitled milestone")
        for item in milestones
        if not isinstance(item, dict) or item.get("status") != "completed"
    ]
    if incomplete:
        raise HTTPException(
            status_code=409,
            detail="Complete every agreed milestone before closing delivery: " + ", ".join(incomplete[:12]),
        )

    recorded_at = datetime.now(timezone.utc)
    event = {
        "event_id": str(uuid4()),
        "event": "delivery_owner_reported_completed",
        "recorded_at": recorded_at.isoformat(),
        "owner_confirmed": True,
        "evidence_note": payload.evidence_note,
        "event_source": "owner_attestation",
    }
    updated_delivery = {
        **delivery,
        "status": "owner_reported_completed",
        "completed_at": recorded_at.isoformat(),
        "completion_evidence": payload.evidence_note,
        "history": [*(delivery.get("history") if isinstance(delivery.get("history"), list) else []), event],
    }
    try:
        transition = transition_income_opportunity(
            {"status": lead.status, "actual_income_verified": lead.actual_income_verified is True},
            "completed",
            evidence=f"Owner reported delivery completion: {payload.evidence_note}",
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    lead.status = transition["status"]
    lead.assessment = {
        **assessment,
        "delivery": updated_delivery,
        "actual_income_verified": False,
    }
    lead.actual_income_verified = False
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/invoice/prepare",
    response_model=IncomeOpportunityLeadOut,
)
async def prepare_income_opportunity_invoice(
    lead_id: str,
    payload: IncomeOpportunityInvoicePrepareIn,
    session: AsyncSession = Depends(get_session),
):
    """Save a draft invoice only after owner-reported delivery completion."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "completed":
        raise HTTPException(status_code=409, detail="An invoice can only be prepared after delivery is completed.")
    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    delivery = assessment.get("delivery")
    if (
        not isinstance(delivery, dict)
        or delivery.get("status") != "owner_reported_completed"
        or not delivery.get("completed_at")
        or not delivery.get("completion_evidence")
    ):
        raise HTTPException(status_code=409, detail="Owner-confirmed delivery completion evidence is required.")
    existing = assessment.get("invoice")
    if isinstance(existing, dict) and existing.get("status") != "draft":
        raise HTTPException(status_code=409, detail="An approved or issued invoice cannot be edited.")

    subtotal, tax_amount = payload.subtotal, payload.tax_amount
    total = subtotal + tax_amount
    prepared_at = datetime.now(timezone.utc)
    invoice = {
        "invoice_id": existing.get("invoice_id") if isinstance(existing, dict) else str(uuid4()),
        "version": int(existing.get("version", 0)) + 1 if isinstance(existing, dict) else 1,
        "invoice_number": payload.invoice_number,
        "client_name": payload.client_name,
        "billing_contact": payload.billing_contact,
        "description": payload.description,
        "currency": payload.currency,
        "subtotal": format(subtotal, "f"),
        "tax_amount": format(tax_amount, "f"),
        "total_amount": format(total, "f"),
        "due_date": payload.due_date.isoformat(),
        "payment_terms": payload.payment_terms,
        "status": "draft",
        "prepared_at": prepared_at.isoformat(),
        "invoice_hash": "",
        "approval": None,
        "approval_history": (
            list(existing.get("approval_history", []))
            if isinstance(existing, dict) and isinstance(existing.get("approval_history"), list)
            else []
        ),
        "issued_at": None,
        "issue_evidence": None,
        "external_reference": None,
        "reconciliations": [],
        "amount_paid": "0",
        "balance_due": format(total, "f"),
        "paid_at": None,
        "history": list(existing.get("history", [])) if isinstance(existing, dict) and isinstance(existing.get("history"), list) else [],
    }
    invoice["invoice_hash"] = _income_opportunity_invoice_hash(invoice)
    invoice["history"] = [
        *invoice["history"],
        {
            "event_id": str(uuid4()),
            "event": "invoice_draft_saved",
            "recorded_at": prepared_at.isoformat(),
            "invoice_hash": invoice["invoice_hash"],
        },
    ]
    lead.assessment = {
        **assessment,
        "invoice": invoice,
        "actual_income_verified": lead.actual_income_verified is True,
    }
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/invoice/approve",
    response_model=IncomeOpportunityLeadOut,
)
async def approve_income_opportunity_invoice(
    lead_id: str,
    payload: IncomeOpportunityInvoiceApprovalIn,
    session: AsyncSession = Depends(get_session),
):
    """Approve one exact invoice draft; this does not issue or send an invoice."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "completed":
        raise HTTPException(status_code=409, detail="Only completed work can receive invoice approval.")
    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    invoice = assessment.get("invoice")
    if not isinstance(invoice, dict) or invoice.get("status") != "draft":
        raise HTTPException(status_code=409, detail="No editable invoice draft is available.")
    current_hash = _income_opportunity_invoice_hash(invoice)
    if (
        not hmac.compare_digest(current_hash, str(invoice.get("invoice_hash") or ""))
        or not hmac.compare_digest(current_hash, payload.invoice_hash)
    ):
        raise HTTPException(status_code=409, detail="Invoice details changed. Save and review the current draft before approval.")
    _income_opportunity_invoice_amounts(invoice)
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Explicit owner confirmation is required to approve an invoice.")
    if isinstance(invoice.get("approval"), dict) and invoice["approval"].get("status") == "approved_for_issuance":
        raise HTTPException(status_code=409, detail="This invoice draft already has an active approval.")

    approved_at = datetime.now(timezone.utc)
    history = invoice.get("approval_history")
    history = history if isinstance(history, list) else []
    previous = invoice.get("approval")
    if isinstance(previous, dict):
        history = [*history, previous]
    updated_invoice = {
        **invoice,
        "approval_history": history,
        "status": "approved_for_issuance",
        "approval": {
            "status": "approved_for_issuance",
            "owner_confirmed": True,
            "invoice_hash": current_hash,
            "evidence_note": payload.evidence_note,
            "approved_at": approved_at.isoformat(),
            "scope": "Exact invoice number, client, currency, amounts, due date and payment terms only.",
            "external_issue_performed": False,
        },
        "history": [*(invoice.get("history") if isinstance(invoice.get("history"), list) else []), {
            "event_id": str(uuid4()),
            "event": "invoice_approved_for_issuance",
            "recorded_at": approved_at.isoformat(),
            "invoice_hash": current_hash,
            "evidence_note": payload.evidence_note,
            "event_source": "owner_attestation",
        }],
    }
    lead.assessment = {**assessment, "invoice": updated_invoice}
    await session.commit()
    await session.refresh(lead)
    return lead


@app.post(
    "/api/v1/income-opportunities/{lead_id}/invoice/mark-issued",
    response_model=IncomeOpportunityLeadOut,
)
async def mark_income_opportunity_invoice_issued(
    lead_id: str,
    payload: IncomeOpportunityInvoiceIssueIn,
    session: AsyncSession = Depends(get_session),
):
    """Record an owner-reported manually issued invoice."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status != "completed":
        raise HTTPException(status_code=409, detail="Only completed work can be invoiced.")
    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    invoice = assessment.get("invoice")
    approval = invoice.get("approval") if isinstance(invoice, dict) else None
    if (
        not isinstance(invoice, dict)
        or invoice.get("status") != "approved_for_issuance"
        or not isinstance(approval, dict)
        or approval.get("status") != "approved_for_issuance"
    ):
        raise HTTPException(status_code=409, detail="An active invoice approval is required before marking it issued.")
    current_hash = _income_opportunity_invoice_hash(invoice)
    if (
        not hmac.compare_digest(current_hash, str(invoice.get("invoice_hash") or ""))
        or not hmac.compare_digest(current_hash, payload.invoice_hash)
        or approval.get("invoice_hash") != current_hash
    ):
        raise HTTPException(status_code=409, detail="Invoice details no longer match the approved draft.")
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Explicit owner confirmation is required to record invoice issuance.")

    issued_at = datetime.now(timezone.utc)
    updated_invoice = {
        **invoice,
        "status": "issued",
        "issued_at": issued_at.isoformat(),
        "issue_evidence": payload.evidence_note,
        "external_reference": payload.external_reference or None,
        "approval": {
            **approval,
            "status": "consumed_for_manual_issuance",
            "consumed_at": issued_at.isoformat(),
            "external_issue_performed": False,
        },
        "history": [*(invoice.get("history") if isinstance(invoice.get("history"), list) else []), {
            "event_id": str(uuid4()),
            "event": "invoice_owner_reported_issued",
            "recorded_at": issued_at.isoformat(),
            "invoice_hash": current_hash,
            "external_reference": payload.external_reference or None,
            "evidence_note": payload.evidence_note,
            "event_source": "owner_attestation",
        }],
    }
    lead.assessment = {**assessment, "invoice": updated_invoice}
    await session.commit()
    await session.refresh(lead)
    return lead


@app.get("/api/v1/income-opportunities/{lead_id}/invoice/available-payments")
async def list_income_opportunity_invoice_payments(
    lead_id: str,
    session: AsyncSession = Depends(get_session),
):
    """List only verified, unallocated receipts in the invoice currency."""
    lead = await session.get(IncomeOpportunityLead, lead_id)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    invoice = assessment.get("invoice")
    if not isinstance(invoice, dict) or invoice.get("status") not in {"issued", "partially_paid"}:
        raise HTTPException(status_code=409, detail="Only issued invoices can be reconciled.")
    entries = list((await session.scalars(
        select(IncomeLedgerEntry).where(
            IncomeLedgerEntry.signature_verified.is_(True),
            IncomeLedgerEntry.actual_income_verified.is_(True),
            IncomeLedgerEntry.status == "received",
            IncomeLedgerEntry.currency == invoice.get("currency"),
            IncomeLedgerEntry.invoice_id.is_(None),
            IncomeLedgerEntry.income_opportunity_id.is_(None),
        ).order_by(IncomeLedgerEntry.occurred_at.desc(), IncomeLedgerEntry.id.desc()).limit(100)
    )).all())
    return [
        {
            "ledger_entry_id": entry.id,
            "provider": entry.provider,
            "provider_transaction_id": entry.provider_transaction_id,
            "amount": format(entry.amount, "f"),
            "currency": entry.currency,
            "occurred_at": entry.occurred_at.isoformat(),
            "destination_reference": entry.destination_reference,
        }
        for entry in entries
    ]


@app.post(
    "/api/v1/income-opportunities/{lead_id}/invoice/reconcile",
    response_model=IncomeOpportunityLeadOut,
)
async def reconcile_income_opportunity_invoice_payment(
    lead_id: str,
    payload: IncomeOpportunityInvoiceReconcileIn,
    session: AsyncSession = Depends(get_session),
):
    """Allocate one previously signature-verified receipt to the invoice exactly once."""
    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        raise HTTPException(status_code=404, detail="Income opportunity was not found.")
    if lead.status not in {"completed", "received"}:
        raise HTTPException(status_code=409, detail="Only completed work can receive invoice payments.")
    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    invoice = assessment.get("invoice")
    if not isinstance(invoice, dict) or invoice.get("status") not in {"issued", "partially_paid"}:
        raise HTTPException(status_code=409, detail="An issued, unpaid invoice is required for reconciliation.")
    current_hash = _income_opportunity_invoice_hash(invoice)
    if (
        not hmac.compare_digest(current_hash, str(invoice.get("invoice_hash") or ""))
        or not hmac.compare_digest(current_hash, payload.invoice_hash)
    ):
        raise HTTPException(status_code=409, detail="Invoice details no longer match the issued invoice.")
    if payload.owner_confirmed is not True:
        raise HTTPException(status_code=422, detail="Owner confirmation is required to allocate a receipt.")

    ledger_entry = await session.get(IncomeLedgerEntry, payload.ledger_entry_id, with_for_update=True)
    if ledger_entry is None:
        raise HTTPException(status_code=404, detail="Verified ledger entry was not found.")
    if (
        ledger_entry.signature_verified is not True
        or ledger_entry.actual_income_verified is not True
        or ledger_entry.status != "received"
    ):
        raise HTTPException(status_code=409, detail="Only signature-verified, credited receipts can be reconciled.")
    if ledger_entry.invoice_id is not None or ledger_entry.income_opportunity_id is not None:
        raise HTTPException(status_code=409, detail="This payment receipt has already been allocated to an invoice.")
    if ledger_entry.currency != invoice.get("currency"):
        raise HTTPException(status_code=409, detail="Receipt currency must match the issued invoice currency.")

    _, _, total = _income_opportunity_invoice_amounts(invoice)
    reconciliations = invoice.get("reconciliations")
    reconciliations = reconciliations if isinstance(reconciliations, list) else []
    amount_paid = sum(
        (
            Decimal(str(item.get("amount") or "0"))
            for item in reconciliations
            if isinstance(item, dict)
            and str(item.get("status") or "").casefold() != "reversed"
        ),
        Decimal("0"),
    )
    receipt_amount = Decimal(str(ledger_entry.amount))
    if not receipt_amount.is_finite() or receipt_amount <= 0:
        raise HTTPException(status_code=409, detail="Verified ledger receipt amount is invalid.")
    balance_before = total - amount_paid
    if receipt_amount > balance_before:
        raise HTTPException(status_code=409, detail="This receipt exceeds the invoice's remaining balance.")

    reconciled_at = datetime.now(timezone.utc)
    reconciliation = {
        "reconciliation_id": str(uuid4()),
        "ledger_entry_id": ledger_entry.id,
        "provider": ledger_entry.provider,
        "provider_transaction_id": ledger_entry.provider_transaction_id,
        "amount": format(receipt_amount, "f"),
        "currency": ledger_entry.currency,
        "occurred_at": ledger_entry.occurred_at.isoformat(),
        "reconciled_at": reconciled_at.isoformat(),
        "owner_confirmed": True,
        "evidence_note": payload.evidence_note,
        "receipt_signature_verified": True,
        "receipt_destination_credited": True,
    }
    new_amount_paid = amount_paid + receipt_amount
    new_balance = total - new_amount_paid
    fully_paid = new_balance == 0
    history = invoice.get("history")
    history = history if isinstance(history, list) else []
    updated_invoice = {
        **invoice,
        "status": "paid" if fully_paid else "partially_paid",
        "reconciliations": [*reconciliations, reconciliation],
        "amount_paid": format(new_amount_paid, "f"),
        "balance_due": format(new_balance, "f"),
        "paid_at": reconciled_at.isoformat() if fully_paid else None,
        "history": [*history, {
            "event_id": str(uuid4()),
            "event": "verified_receipt_reconciled",
            "recorded_at": reconciled_at.isoformat(),
            "ledger_entry_id": ledger_entry.id,
            "amount": format(receipt_amount, "f"),
            "currency": ledger_entry.currency,
            "evidence_note": payload.evidence_note,
            "event_source": "signature_verified_ledger",
        }],
    }

    if fully_paid:
        try:
            approved = transition_income_opportunity(
                {"status": lead.status, "actual_income_verified": False},
                "approved_for_payment",
                evidence=f"Invoice {invoice.get('invoice_number')} fully reconciled against verified receipts.",
            )
            received = transition_income_opportunity(
                {"status": approved["status"], "actual_income_verified": False},
                "received",
                evidence=(
                    f"Invoice {invoice.get('invoice_number')} fully paid using "
                    f"signature-verified ledger receipts: {payload.evidence_note}"
                ),
                payment_verified=True,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        lead.status = received["status"]

    ledger_entry.invoice_id = invoice["invoice_id"]
    ledger_entry.income_opportunity_id = lead.id
    lead.assessment = {
        **assessment,
        "invoice": updated_invoice,
        "actual_income_verified": fully_paid,
    }
    lead.actual_income_verified = fully_paid
    await session.commit()
    await session.refresh(lead)
    return lead


@app.get("/api/v1/income-opportunities/summary")
async def income_opportunity_summary(
    session: AsyncSession = Depends(get_session),
):
    """Summarize the lead queue separately from authenticated cash received."""
    grouped = await session.execute(
        select(IncomeOpportunityLead.status, func.count())
        .group_by(IncomeOpportunityLead.status)
    )
    by_status = {status: int(count) for status, count in grouped.all()}
    total = sum(by_status.values())
    incomplete = await session.scalar(
        select(func.count())
        .select_from(IncomeOpportunityLead)
        .where(IncomeOpportunityLead.economics_complete.is_(False))
    )
    last_seen = await session.scalar(
        select(func.max(IncomeOpportunityLead.last_seen_at))
    )
    cash = await get_income_ledger_summary(session)
    return {
        "total_leads": total,
        "leads_by_status": by_status,
        "leads_with_incomplete_economics": int(incomplete or 0),
        "last_discovery_at": last_seen,
        "verified_cash_received_by_currency": cash["received_by_currency"],
        "pending_payment_events": cash["pending_events"],
        "failed_payment_events": cash["failed_events"],
        "reversed_payment_events": cash["reversed_events"],
        "cash_and_lead_totals_are_separate": True,
    }


@app.get("/api/v1/auth/status")
async def application_auth_status():
    """Expose whether a key is required without disclosing any credential."""
    return {"required": bool(settings.app_api_key)}


@app.get("/api/v1/auth/check")
async def check_application_authentication():
    """Confirm the application bearer key without requiring a database query."""
    # The application-key middleware protects this route before it reaches the handler.
    return {"authenticated": True}


@app.get("/api/v1/capabilities")
async def capabilities():
    return {
        "web_search_configured": bool(settings.tavily_api_key),
        "web_search_provider": "Tavily",
    }


@app.get(
    "/api/v1/agent-configuration",
    response_model=WorkspaceAgentConfigurationOut,
)
async def get_agent_configuration(
    session: AsyncSession = Depends(get_session),
):
    configuration = await session.get(WorkspaceAgentConfiguration, "workspace")
    if configuration is None:
        configuration = WorkspaceAgentConfiguration(
            id="workspace",
            common_context="",
        )
        session.add(configuration)
        await session.commit()
        await session.refresh(configuration)
    return configuration


@app.put(
    "/api/v1/agent-configuration",
    response_model=WorkspaceAgentConfigurationOut,
)
async def update_agent_configuration(
    payload: WorkspaceAgentConfigurationUpdate,
    session: AsyncSession = Depends(get_session),
):
    configuration = await session.get(WorkspaceAgentConfiguration, "workspace")
    if configuration is None:
        configuration = WorkspaceAgentConfiguration(id="workspace")
        session.add(configuration)
    configuration.common_context = payload.common_context
    configuration.updated_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(configuration)
    return configuration


@app.get("/api/v1/providers", response_model=list[ProviderOut])
async def list_providers(session: AsyncSession = Depends(get_session)):
    providers = (
        await session.scalars(select(Provider).order_by(Provider.name.asc()))
    ).all()
    return [provider_output(item) for item in providers]


@app.get("/api/v1/providers/{provider_id}/api-key")
async def reveal_provider_api_key(provider_id: str, session: AsyncSession = Depends(get_session)):
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found.")
    if str(getattr(provider, "provider_type", "")).lower() == "github":
        raise HTTPException(
            status_code=409,
            detail="GitHub OAuth credentials cannot be revealed. Manage the connection in Tools.",
        )
    if not provider.api_key_encrypted:
        raise HTTPException(status_code=404, detail="No API key is saved for this provider.")
    try:
        secret = decrypt_secret(provider.api_key_encrypted)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"api_key": secret}


@app.post("/api/v1/providers", response_model=ProviderOut, status_code=201)
async def create_provider(payload: ProviderCreate, session: AsyncSession = Depends(get_session)):
    if str(payload.provider_type or "").strip().lower() == "github":
        raise HTTPException(
            status_code=409,
            detail="GitHub uses the account-selection OAuth connection in Tools; personal access tokens are not accepted here.",
        )
    existing = await session.scalar(
        select(Provider).where(Provider.provider_type == payload.provider_type)
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail="A provider with this model prefix already exists.",
        )

    encrypted = None
    if payload.api_key:
        try:
            encrypted = encrypt_secret(payload.api_key)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    provider = Provider(
        id=str(uuid4()),
        provider_type=payload.provider_type,
        name=payload.name,
        api_base=payload.api_base,
        api_key_encrypted=encrypted,
        enabled=payload.enabled,
    )
    session.add(provider)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail="A provider with this model prefix already exists.",
        ) from exc
    await session.refresh(provider)
    return provider_output(provider)


@app.put("/api/v1/providers/{provider_id}", response_model=ProviderOut)
async def update_provider(
    provider_id: str,
    payload: ProviderUpdate,
    session: AsyncSession = Depends(get_session),
):
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found.")
    if str(getattr(provider, "provider_type", "")).lower() == "github":
        raise HTTPException(
            status_code=409,
            detail="GitHub is managed through the OAuth connection in Tools. Use Connect GitHub to change accounts.",
        )

    changes = payload.model_dump(exclude_unset=True)
    secret = changes.pop("api_key", None)
    clear_api_key = changes.pop("clear_api_key", False)
    if clear_api_key:
        provider.api_key_encrypted = None
    elif secret is not None:
        try:
            provider.api_key_encrypted = encrypt_secret(secret)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    for field, value in changes.items():
        setattr(provider, field, value)
    provider.updated_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(provider)
    return provider_output(provider)


@app.delete("/api/v1/providers/{provider_id}", status_code=204)
async def delete_provider(provider_id: str, session: AsyncSession = Depends(get_session)):
    provider = await session.get(Provider, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found.")
    if str(getattr(provider, "provider_type", "")).lower() == "github":
        raise HTTPException(
            status_code=409,
            detail="Use Disconnect GitHub in Tools to remove the workspace connection.",
        )

    agents = list((await session.scalars(select(Agent))).all())
    using_provider = [
        agent.name
        for agent in agents
        if agent.model.partition("/")[0] == provider.provider_type
    ]
    if using_provider:
        sample = ", ".join(using_provider[:5])
        suffix = "…" if len(using_provider) > 5 else ""
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete this provider while agents use it: {sample}{suffix}. Reassign or delete those agents first.",
        )

    await session.delete(provider)
    await session.commit()
    return Response(status_code=204)


@app.get("/api/v1/workflow/diagram", response_model=WorkflowDiagramOut)
async def get_workflow_diagram(session: AsyncSession = Depends(get_session)):
    diagram = await session.get(WorkflowDiagram, "workspace")
    if diagram is None:
        return WorkflowDiagramOut(
            node_ids=[],
            positions={},
            scales={},
            connections=[],
            auto_spawn_enabled=True,
            operating_mode="unsupervised",
            updated_at=None,
        )
    return diagram


@app.put("/api/v1/workflow/diagram", response_model=WorkflowDiagramOut)
async def save_workflow_diagram(
    payload: WorkflowDiagramUpdate,
    session: AsyncSession = Depends(get_session),
):
    outgoing: dict[str, list[str]] = {agent_id: [] for agent_id in payload.node_ids}
    indegree: dict[str, int] = {agent_id: 0 for agent_id in payload.node_ids}
    for connection in payload.connections:
        outgoing[connection.source_id].append(connection.target_id)
        indegree[connection.target_id] += 1

    ready = [agent_id for agent_id, degree in indegree.items() if degree == 0]
    visited = 0
    while ready:
        current_id = ready.pop()
        visited += 1
        for target_id in outgoing[current_id]:
            indegree[target_id] -= 1
            if indegree[target_id] == 0:
                ready.append(target_id)
    if visited != len(payload.node_ids):
        raise HTTPException(
            status_code=400,
            detail="Diagram arrows cannot contain a cycle.",
        )

    # Acquire the same workflow -> Agent locks used by repository
    # authorization. Stable Agent ordering prevents competing graph mutations
    # from acquiring overlapping membership rows in opposite orders.
    diagram = await _get_or_create_locked_workflow_diagram(session)
    selected_agents = list(
        (
            await session.scalars(
                select(Agent)
                .where(Agent.id.in_(payload.node_ids))
                .order_by(Agent.id.asc())
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
    ) if payload.node_ids else []
    agent_by_id = {agent.id: agent for agent in selected_agents}
    if set(agent_by_id) != set(payload.node_ids):
        raise HTTPException(
            status_code=400,
            detail="The saved diagram contains an agent that no longer exists.",
        )

    diagram.node_ids = list(payload.node_ids)
    diagram.positions = {
        agent_id: point.model_dump()
        for agent_id, point in payload.positions.items()
    }
    diagram.scales = dict(payload.scales)
    diagram.connections = [
        connection.model_dump() for connection in payload.connections
    ]
    diagram.auto_spawn_enabled = payload.auto_spawn_enabled
    diagram.operating_mode = payload.operating_mode
    diagram.updated_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(diagram)
    return diagram


@app.get("/api/v1/agents", response_model=list[AgentOut])
async def list_agents(session: AsyncSession = Depends(get_session)):
    return list(
        (
            await session.scalars(
                select(Agent).order_by(Agent.created_at.asc(), Agent.name.asc())
            )
        ).all()
    )


def _agent_name_conflict(name: str) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail=f"An agent named '{name}' already exists. Agent names must be unique, ignoring capitalization.",
    )


async def _ensure_agent_name_is_available(
    session: AsyncSession,
    name: str,
    *,
    exclude_agent_id: str | None = None,
) -> None:
    statement = select(Agent.id).where(
        func.lower(func.trim(Agent.name)) == name.lower()
    )
    if exclude_agent_id is not None:
        statement = statement.where(Agent.id != exclude_agent_id)
    existing_id = await session.scalar(statement.limit(1))
    if existing_id is not None:
        raise _agent_name_conflict(name)


def _raise_agent_name_conflict_from_integrity_error(
    error: IntegrityError,
    name: str,
) -> None:
    if "uq_agents_name_normalized" in str(error.orig):
        raise _agent_name_conflict(name) from error
    raise error


@app.post("/api/v1/agents", response_model=AgentOut, status_code=201)
async def create_agent(payload: AgentCreate, session: AsyncSession = Depends(get_session)):
    await _ensure_agent_name_is_available(session, payload.name)
    await require_provider_for_model(payload.model, session)
    agent = Agent(id=str(uuid4()), **payload.model_dump())
    session.add(agent)
    await session.flush()
    await get_or_create_agent_private_repository(session, agent_id=agent.id)
    integrations = list((await session.scalars(
        select(IntegrationConnection).where(IntegrationConnection.enabled.is_(True))
    )).all())
    for integration in integrations:
        await ensure_workspace_agent_accesses(session, integration)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        _raise_agent_name_conflict_from_integrity_error(exc, payload.name)
    await session.refresh(agent)
    return agent


@app.put("/api/v1/agents/{agent_id}", response_model=AgentOut)
async def update_agent(
    agent_id: str,
    payload: AgentUpdate,
    session: AsyncSession = Depends(get_session),
):
    agent = await session.get(Agent, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found.")

    changes = payload.model_dump(exclude_unset=True)
    if "name" in changes:
        await _ensure_agent_name_is_available(
            session,
            changes["name"],
            exclude_agent_id=agent.id,
        )
    if "model" in changes:
        await require_provider_for_model(changes["model"], session)
    for field, value in changes.items():
        setattr(agent, field, value)
    agent.updated_at = datetime.now(timezone.utc)
    conflict_name = changes.get("name", agent.name)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        _raise_agent_name_conflict_from_integrity_error(exc, conflict_name)
    await session.refresh(agent)
    return agent


async def _revoke_pending_tool_actions(
    session: AsyncSession,
    actions: list[AgentToolAction],
    reason: str,
    *,
    agent_deleted: bool = False,
) -> list[tuple[str, RunCreate]]:
    """Revoke pending or authorized-but-undispatched actions and release affected runs.

    Acquire every affected run row before any action row to preserve the
    run-before-action lock order used by execution leases and connector writes.
    """
    pending_ids = {
        str(action.id)
        for action in actions
        if action.status in {"pending_permission", "pending_approval", "authorized"}
    }
    if not pending_ids:
        return []

    run_ids = sorted({
        str(action.run_id)
        for action in actions
        if action.id in pending_ids and action.run_id
    })
    runs: dict[str, RunRecord] = {}
    for run_id in run_ids:
        run = await session.scalar(
            select(RunRecord)
            .where(RunRecord.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if run is not None:
            runs[run_id] = run

    locked_actions: list[AgentToolAction] = []
    for action_id in sorted(pending_ids):
        action = await session.scalar(
            select(AgentToolAction)
            .where(AgentToolAction.id == action_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if action is not None and action.status in {"pending_permission", "pending_approval", "authorized"}:
            locked_actions.append(action)

    resumed: list[tuple[str, RunCreate]] = []
    completed_at = datetime.now(timezone.utc)
    for action in locked_actions:
        previous_status = action.status
        action.status = "revoked"
        # These statuses are all pre-dispatch. Release the unique fingerprint
        # so a later attempt can request fresh authorization against the
        # repaired integration, while the revoked audit row remains intact.
        action.invocation_fingerprint = None
        action.error = reason[:1000]
        action.result = reason[:12_000]
        action.completed_at = completed_at

        run = runs.get(str(action.run_id or ""))
        if run is None:
            continue
        exact_approval_pause = (
            run.status == "waiting_for_tool_approval"
            and (run.execution_state or {}).get("pending_tool_approval_action_id") == action.id
        )
        queued_authorization = previous_status == "authorized" and run.status == "queued"
        if agent_deleted and (exact_approval_pause or queued_authorization):
            run.status = "failed"
            run.result = (
                "The workflow was stopped because its agent was deleted while a connector "
                "write was awaiting authorization. No pending connector write was executed."
            )
            run.completed_at = completed_at
            run.execution_lease_token = None
            run.execution_lease_expires_at = None
            continue
        if not exact_approval_pause:
            # An authorized run-bound action is queued but not yet dispatched.
            # Revoking its ledger row is sufficient: the replay guard will
            # return this recorded decision instead of sending the write.
            continue

        try:
            saved_request = await _queue_tool_action_run_after_decision(
                session, run, action
            )
        except (HTTPException, TypeError, ValueError) as exc:
            detail = getattr(exc, "detail", None) or str(exc)
            run.status = "failed"
            run.result = (
                "The workflow could not safely resume after its pending connector action "
                "was revoked: " + str(detail)[:900]
            )
            run.completed_at = completed_at
            run.execution_lease_token = None
            run.execution_lease_expires_at = None
            continue

        if saved_request is not None:
            resumed.append((run.id, saved_request))

    return resumed


async def _revoke_pending_integration_actions(
    session: AsyncSession,
    integration_id: str,
    reason: str,
) -> list[tuple[str, RunCreate]]:
    """Revoke outstanding approvals after an integration's execution context changes."""
    pending_actions = list((await session.scalars(
        select(AgentToolAction).where(
            AgentToolAction.integration_id == integration_id,
            AgentToolAction.status.in_(["pending_approval", "pending_permission", "authorized"]),
        )
    )).all())
    return await _revoke_pending_tool_actions(session, pending_actions, reason)


async def _reset_integration_write_grants(
    session: AsyncSession,
    integration_id: str,
) -> None:
    """Require fresh owner grants after an API contract or service identity changes."""
    accesses = list((await session.scalars(
        select(AgentIntegrationAccess)
        .where(AgentIntegrationAccess.integration_id == integration_id)
        .order_by(AgentIntegrationAccess.agent_id.asc())
        .with_for_update()
    )).all())
    now = datetime.now(timezone.utc)
    for access in accesses:
        access.allowed_write_operations = []
        access.allow_write = False
        access.permissions_initialized = True
        access.updated_at = now


async def _invalidate_github_oauth_integration(
    session: AsyncSession,
    *,
    connected: bool,
    reason: str,
) -> list[tuple[str, RunCreate]]:
    """Invalidate GitHub write authority when its workspace OAuth identity changes."""
    integrations = list((await session.scalars(
        select(IntegrationConnection)
    )).all())
    integration = next(
        (item for item in integrations if is_github_oauth_integration(item)),
        None,
    )
    if integration is None:
        return []

    integration.enabled = connected
    integration.connection_status = "connected" if connected else "disconnected"
    integration.updated_at = datetime.now(timezone.utc)
    resumed_runs = await _revoke_pending_integration_actions(
        session,
        integration.id,
        reason,
    )
    # A reconnect replaces the workspace's single OAuth token and may change
    # its account or granted scopes. Never inherit saved write grants.
    await _reset_integration_write_grants(session, integration.id)
    return resumed_runs


@app.delete("/api/v1/agents/{agent_id}", status_code=204)
async def delete_agent(agent_id: str, session: AsyncSession = Depends(get_session)):
    # Use the global workflow -> Agent lock order. Repository authorization
    # locks these rows in the same order when checking active membership.
    diagram = await _get_or_create_locked_workflow_diagram(session)
    agent = await session.scalar(
        select(Agent)
        .where(Agent.id == agent_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found.")
    if agent_id in (diagram.node_ids or []):
        diagram.node_ids = [item for item in diagram.node_ids if item != agent_id]
        diagram.positions = {
            key: value for key, value in diagram.positions.items() if key != agent_id
        }
        diagram.scales = {
            key: value for key, value in diagram.scales.items() if key != agent_id
        }
        diagram.connections = [
            edge for edge in diagram.connections
            if edge.get("source_id") != agent_id and edge.get("target_id") != agent_id
        ]
        diagram.updated_at = datetime.now(timezone.utc)
    grants = list((await session.scalars(
        select(AgentIntegrationAccess).where(
            AgentIntegrationAccess.agent_id == agent_id
        )
    )).all())
    for grant in grants:
        await session.delete(grant)
    pending_actions = list((await session.scalars(
        select(AgentToolAction).where(
            AgentToolAction.agent_id == agent_id,
            AgentToolAction.status.in_(["pending_approval", "pending_permission", "authorized"]),
        )
    )).all())
    await _revoke_pending_tool_actions(
        session,
        pending_actions,
        "Agent was deleted before this action was approved.",
        agent_deleted=True,
    )
    await session.delete(agent)
    await session.commit()
    return Response(status_code=204)


@app.delete(
    "/api/v1/agents/{agent_id}/run-history",
    response_model=AgentRunHistoryDeleteOut,
)
async def delete_agent_run_history(
    agent_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Clear completed history while retaining active runs and unresolved approvals."""
    agent = await session.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found.")

    execution_scope = or_(
        AgentExecution.agent_id == agent.id,
        and_(
            AgentExecution.agent_id.is_(None),
            AgentExecution.agent_name == agent.name,
        ),
    )
    action_scope = or_(
        AgentToolAction.agent_id == agent.id,
        and_(
            AgentToolAction.agent_id.is_(None),
            AgentToolAction.agent_name == agent.name,
        ),
    )

    matched_execution_run_ids = set(
        (
            await session.scalars(
                select(AgentExecution.run_id)
                .where(execution_scope)
                .distinct()
            )
        ).all()
    )
    matched_action_run_ids = {
        run_id
        for run_id in (
            await session.scalars(
                select(AgentToolAction.run_id)
                .where(action_scope, AgentToolAction.run_id.is_not(None))
                .distinct()
            )
        ).all()
        if run_id is not None
    }
    matched_run_ids = matched_execution_run_ids | matched_action_run_ids

    active_statuses = (
        "queued",
        "running",
        "waiting_for_connection",
        "waiting_for_auth",
        "waiting_for_tool_approval",
        "awaiting_user_approval",
        "awaiting_agent_revision",
    )
    active_runs = list(
        (
            await session.scalars(
                select(RunRecord).where(RunRecord.status.in_(active_statuses))
            )
        ).all()
    )
    active_run_ids: set[str] = set()
    for run in active_runs:
        state = run.execution_state if isinstance(run.execution_state, dict) else {}
        request_state = state.get("request")
        request_state = request_state if isinstance(request_state, dict) else {}
        requested_agent_ids = request_state.get("agent_ids")
        requested_agent_ids = requested_agent_ids if isinstance(requested_agent_ids, list) else []
        completed_agent_ids = state.get("completed_agent_ids")
        completed_agent_ids = completed_agent_ids if isinstance(completed_agent_ids, list) else []
        belongs_to_agent = (
            run.id in matched_run_ids
            or agent.id in requested_agent_ids
            or state.get("current_agent_id") == agent.id
            or agent.id in completed_agent_ids
        )
        if belongs_to_agent:
            active_run_ids.add(run.id)

    pending_actions = list(
        (
            await session.scalars(
                select(AgentToolAction).where(
                    action_scope,
                    AgentToolAction.status.in_(["pending_approval", "pending_permission", "authorized"]),
                )
            )
        ).all()
    )
    uncertain_actions = list(
        (
            await session.scalars(
                select(AgentToolAction).where(
                    action_scope,
                    AgentToolAction.status.in_(["started", "outcome_unknown"]),
                )
            )
        ).all()
    )
    pending_action_run_ids = {
        action.run_id for action in pending_actions if action.run_id is not None
    }
    uncertain_action_run_ids = {
        action.run_id for action in uncertain_actions if action.run_id is not None
    }

    # Preserve unresolved external actions and their failed run checkpoints so
    # owners can inspect and resolve the remote outcome before recurrence/retry.
    protected_run_ids = (
        active_run_ids | pending_action_run_ids | uncertain_action_run_ids
    )
    deletable_run_ids = matched_run_ids - protected_run_ids

    execution_delete = delete(AgentExecution).where(execution_scope)
    if protected_run_ids:
        execution_delete = execution_delete.where(
            AgentExecution.run_id.not_in(protected_run_ids)
        )
    deleted_executions = await session.execute(execution_delete)

    action_delete = delete(AgentToolAction).where(
        action_scope,
        AgentToolAction.status.not_in([
            "pending_approval", "pending_permission", "authorized",
            "started", "outcome_unknown",
        ]),
    )
    if protected_run_ids:
        action_delete = action_delete.where(
            or_(
                AgentToolAction.run_id.is_(None),
                AgentToolAction.run_id.not_in(protected_run_ids),
            )
        )
    deleted_tool_actions = await session.execute(action_delete)

    # Keep shared run containers and any run still referenced by a remaining
    # execution/tool action. Artifacts and products are never deleted here.
    remaining_run_ids: set[str] = set()
    if deletable_run_ids:
        remaining_execution_ids = set(
            (
                await session.scalars(
                    select(AgentExecution.run_id).where(
                        AgentExecution.run_id.in_(deletable_run_ids)
                    )
                )
            ).all()
        )
        remaining_action_ids = {
            run_id
            for run_id in (
                await session.scalars(
                    select(AgentToolAction.run_id).where(
                        AgentToolAction.run_id.in_(deletable_run_ids)
                    )
                )
            ).all()
            if run_id is not None
        }
        remaining_run_ids = remaining_execution_ids | remaining_action_ids

    orphaned_run_ids = deletable_run_ids - remaining_run_ids
    if orphaned_run_ids:
        await session.execute(
            delete(RunRecord).where(RunRecord.id.in_(orphaned_run_ids))
        )

    await session.commit()
    return AgentRunHistoryDeleteOut(
        agent_id=agent.id,
        deleted_executions=int(deleted_executions.rowcount or 0),
        deleted_tool_actions=int(deleted_tool_actions.rowcount or 0),
        deleted_runs=len(orphaned_run_ids),
        preserved_shared_runs=len(deletable_run_ids - orphaned_run_ids),
        preserved_active_runs=len(active_run_ids),
        preserved_pending_tool_actions=len(pending_actions),
        preserved_uncertain_tool_actions=len(uncertain_actions),
    )


@app.delete(
    "/api/v1/run-history",
    response_model=AgentRunHistoryDeleteAllOut,
)
async def delete_all_agent_run_history(
    session: AsyncSession = Depends(get_session),
):
    """Clear completed run history across all agents, preserving in-flight work."""
    agents_included = int(
        await session.scalar(select(func.count()).select_from(Agent)) or 0
    )
    active_statuses = (
        "queued",
        "running",
        "waiting_for_connection",
        "waiting_for_auth",
        "waiting_for_tool_approval",
        "awaiting_user_approval",
        "awaiting_agent_revision",
    )
    active_run_ids = set(
        (
            await session.scalars(
                select(RunRecord.id).where(RunRecord.status.in_(active_statuses))
            )
        ).all()
    )
    pending_actions = list(
        (
            await session.scalars(
                select(AgentToolAction).where(
                    AgentToolAction.status.in_(["pending_approval", "pending_permission", "authorized"])
                )
            )
        ).all()
    )
    uncertain_actions = list(
        (
            await session.scalars(
                select(AgentToolAction).where(
                    AgentToolAction.status.in_(["started", "outcome_unknown"])
                )
            )
        ).all()
    )
    pending_run_ids = {
        action.run_id for action in pending_actions if action.run_id is not None
    }
    uncertain_run_ids = {
        action.run_id for action in uncertain_actions if action.run_id is not None
    }
    protected_run_ids = active_run_ids | pending_run_ids | uncertain_run_ids

    execution_delete = delete(AgentExecution)
    action_delete = delete(AgentToolAction).where(
        AgentToolAction.status.not_in([
            "pending_approval", "pending_permission", "authorized",
            "started", "outcome_unknown",
        ])
    )
    if protected_run_ids:
        execution_delete = execution_delete.where(
            AgentExecution.run_id.not_in(protected_run_ids)
        )
        action_delete = action_delete.where(
            or_(
                AgentToolAction.run_id.is_(None),
                AgentToolAction.run_id.not_in(protected_run_ids),
            )
        )
    deleted_executions = await session.execute(execution_delete)
    deleted_tool_actions = await session.execute(action_delete)

    run_delete = delete(RunRecord)
    if protected_run_ids:
        run_delete = run_delete.where(RunRecord.id.not_in(protected_run_ids))
    deleted_runs = await session.execute(run_delete)

    await session.commit()
    return AgentRunHistoryDeleteAllOut(
        agents_included=agents_included,
        deleted_executions=int(deleted_executions.rowcount or 0),
        deleted_tool_actions=int(deleted_tool_actions.rowcount or 0),
        deleted_runs=int(deleted_runs.rowcount or 0),
        preserved_active_runs=len(active_run_ids),
        preserved_pending_tool_actions=len(pending_actions),
        preserved_uncertain_tool_actions=len(uncertain_actions),
    )


@app.post("/api/v1/runs", response_model=RunOut, status_code=201)
async def create_run(payload: RunCreate, session: AsyncSession = Depends(get_session)):
    run_id = str(uuid4())
    lease_token = str(uuid4())
    heartbeat = asyncio.create_task(
        _execution_lease_heartbeat(
            run_id,
            lease_token,
            allow_unpersisted=True,
        ),
        name=f"workflow-direct-lease-heartbeat-{run_id}",
    )
    try:
        return await orchestrator.execute(
            session,
            payload,
            worker_lease_token=lease_token,
            preallocated_run_id=run_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)


async def _validate_workflow_request(
    session: AsyncSession,
    payload: RunCreate,
) -> str:
    selected_agents = list((await session.scalars(
        select(Agent).where(
            Agent.enabled.is_(True),
            Agent.id.in_(payload.agent_ids),
        )
    )).all())
    by_id = {agent.id: agent for agent in selected_agents}
    if set(by_id) != set(payload.agent_ids):
        raise HTTPException(
            status_code=400,
            detail="One or more workflow agents do not exist or are disabled.",
        )

    edge_pairs = (
        [
            (payload.agent_ids[index], payload.agent_ids[index + 1])
            for index in range(len(payload.agent_ids) - 1)
        ]
        if payload.connections is None
        else [
            (connection.source_id, connection.target_id)
            for connection in payload.connections
        ]
    )
    incoming: dict[str, list[str]] = {agent_id: [] for agent_id in payload.agent_ids}
    outgoing: dict[str, list[str]] = {agent_id: [] for agent_id in payload.agent_ids}
    for source_id, target_id in edge_pairs:
        if source_id not in by_id or target_id not in by_id or source_id == target_id:
            raise HTTPException(
                status_code=400,
                detail="Every workflow arrow must connect two different selected agents.",
            )
        if target_id not in outgoing[source_id]:
            outgoing[source_id].append(target_id)
            incoming[target_id].append(source_id)

    indegree = {agent_id: len(incoming[agent_id]) for agent_id in payload.agent_ids}
    ready = [agent_id for agent_id, degree in indegree.items() if degree == 0]
    visited = 0
    while ready:
        current_id = ready.pop()
        visited += 1
        for target_id in outgoing[current_id]:
            indegree[target_id] -= 1
            if indegree[target_id] == 0:
                ready.append(target_id)
    if visited != len(payload.agent_ids):
        raise HTTPException(
            status_code=400,
            detail="Workflow arrows cannot contain a cycle.",
        )

    source_agents = [
        by_id[agent_id]
        for agent_id in payload.agent_ids
        if not incoming[agent_id]
    ]
    prompt_parts = []
    for agent in source_agents:
        invocation_query = str((payload.agent_queries or {}).get(agent.id) or "").strip()
        source_query = invocation_query or str(agent.query or "").strip()
        if source_query:
            prompt_parts.append((agent.name, " ".join(source_query.split())))
    if not prompt_parts:
        raise HTTPException(
            status_code=400,
            detail="Every source box needs a query before the workflow can run.",
        )
    return (
        prompt_parts[0][1]
        if len(prompt_parts) == 1
        else "\n\n".join(f"## {name}\n{query_text}" for name, query_text in prompt_parts)
    )


async def _touch_workflow_session(
    session: AsyncSession,
    *,
    session_id: str | None,
    prompt: str,
    agent_ids: list[str],
    run_id: str,
) -> WorkflowSession | None:
    """Create or update durable workflow session metadata before queue commit."""
    if not session_id:
        return None

    item = await session.scalar(
        select(WorkflowSession)
        .where(WorkflowSession.id == session_id)
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    clean_prompt = " ".join(str(prompt or "").split())
    display_name = clean_prompt[:177] + ("..." if len(clean_prompt) > 180 else "")
    if item is None:
        item = WorkflowSession(
            id=session_id,
            name=display_name or "New session",
            agent_ids=list(dict.fromkeys(agent_ids)),
            run_count=0,
            created_at=now,
            updated_at=now,
        )
        session.add(item)
    else:
        if item.name.strip().casefold() in {"new session", "workflow session"} and display_name:
            item.name = display_name
        item.agent_ids = list(dict.fromkeys([*(item.agent_ids or []), *agent_ids]))
        item.archived = False

    item.run_count = int(item.run_count or 0) + 1
    item.last_run_id = run_id
    item.last_run_at = now
    item.updated_at = now
    await session.flush()
    return item


async def _queue_workflow_run(
    session: AsyncSession,
    payload: RunCreate,
    *,
    commit: bool = True,
) -> RunRecord:
    """Persist one queued workflow run; callers dispatch it only after commit."""
    # Lock the selected agent rows in a stable order before taking the
    # configuration snapshot. This freezes task instructions and model
    # selection at queue time, while the execution worker still rechecks live
    # enabled state, parent identity, provider credentials, and tool grants.
    selected_agents = list((await session.scalars(
        select(Agent)
        .where(
            Agent.enabled.is_(True),
            Agent.id.in_(payload.agent_ids),
        )
        .order_by(Agent.id.asc())
        .with_for_update()
        .execution_options(populate_existing=True)
    )).all())
    if {agent.id for agent in selected_agents} != set(payload.agent_ids):
        raise HTTPException(
            status_code=400,
            detail="One or more workflow agents do not exist or are disabled.",
        )
    workspace_configuration = None
    get_workspace_configuration = getattr(session, "get", None)
    if callable(get_workspace_configuration):
        workspace_configuration = await get_workspace_configuration(
            WorkspaceAgentConfiguration,
            "workspace",
            with_for_update=True,
            populate_existing=True,
        )
    workspace_common_context = str(
        getattr(workspace_configuration, "common_context", "") or ""
    ).strip()
    agent_runtime_snapshot = build_agent_runtime_snapshot(
        selected_agents,
        workspace_common_context=workspace_common_context,
    )

    # Validate and derive the display prompt while the same participant rows
    # remain locked, so the saved prompt and runtime snapshot agree.
    prompt = await _validate_workflow_request(session, payload)
    run_id = str(uuid4())
    workflow_snapshot = WorkflowExecutionSnapshot.from_request(run_id, payload)
    saved_payload = payload.model_copy(update={"connections": workflow_snapshot.connections})
    run = RunRecord(
        id=run_id,
        session_id=saved_payload.session_id,
        prompt=prompt,
        strategy="workflow",
        status="queued",
        workflow_snapshot=workflow_snapshot.model_dump(mode="json"),
        workflow_handoffs={},
        execution_state={
            "version": 1,
            "request": saved_payload.model_dump(mode="json"),
            "workflow_snapshot": workflow_snapshot.model_dump(mode="json"),
            "agent_runtime_snapshot": agent_runtime_snapshot,
            "completed_agent_ids": [],
            "outputs": {},
            "handoffs": {},
            "handoff_envelopes": {},
            "current_agent_id": None,
            "current_agent_state": None,
        },
    )
    session.add(run)
    await _touch_workflow_session(
        session,
        session_id=saved_payload.session_id,
        prompt=prompt,
        agent_ids=list(saved_payload.agent_ids),
        run_id=run_id,
    )
    if commit:
        await session.commit()
        await session.refresh(run, attribute_names=["steps"])
        schedule_queued_run(run.id, saved_payload)
    return run


def _validate_interrupted_workflow_checkpoint(
    checkpoint: dict,
    saved_request: RunCreate,
    *,
    expected_run_id: str | None = None,
) -> None:
    """Reject incompatible or internally inconsistent resume state before returning it to workers."""
    version = checkpoint.get("version")
    if type(version) is not int or version != 1:
        raise ValueError(
            "The workflow checkpoint version is missing or unsupported."
        )

    agent_ids = set(saved_request.agent_ids)
    completed = checkpoint.get("completed_agent_ids")
    outputs = checkpoint.get("outputs")
    handoffs = checkpoint.get("handoffs")

    if not isinstance(completed, list) or any(
        not isinstance(item, str) or not item for item in completed
    ):
        raise ValueError("Completed workflow agent IDs must be a list of nonblank IDs.")
    if len(completed) != len(set(completed)) or not set(completed).issubset(agent_ids):
        raise ValueError("Completed workflow agents do not match the saved workflow graph.")

    for label, values in (("outputs", outputs), ("handoffs", handoffs)):
        if not isinstance(values, dict):
            raise ValueError(f"Workflow checkpoint {label} must be an object.")
        if any(
            not isinstance(agent_id, str)
            or agent_id not in completed
            or not isinstance(value, str)
            for agent_id, value in values.items()
        ):
            raise ValueError(
                f"Workflow checkpoint {label} must contain text for completed agents only."
            )

    raw_snapshot = checkpoint.get("workflow_snapshot")
    if raw_snapshot is not None:
        snapshot = WorkflowExecutionSnapshot.model_validate(raw_snapshot)
        snapshot.assert_compatible_request(
            saved_request,
            expected_run_id=expected_run_id,
        )

    raw_envelopes = checkpoint.get("handoff_envelopes")
    if raw_envelopes is not None:
        if not isinstance(raw_envelopes, dict):
            raise ValueError("Workflow checkpoint handoff_envelopes must be an object.")
        expected_recipients = {agent_id: [] for agent_id in saved_request.agent_ids}
        expected_predecessors = {agent_id: [] for agent_id in saved_request.agent_ids}
        edge_pairs = (
            [
                (saved_request.agent_ids[index], saved_request.agent_ids[index + 1])
                for index in range(len(saved_request.agent_ids) - 1)
            ]
            if saved_request.connections is None
            else [
                (connection.source_id, connection.target_id)
                for connection in saved_request.connections
            ]
        )
        for source_id, target_id in edge_pairs:
            if source_id in expected_recipients and target_id in expected_predecessors:
                expected_recipients[source_id].append(target_id)
                expected_predecessors[target_id].append(source_id)
        required_exclusions = {
            "private_agent_configuration",
            "system_prompt",
            "private_repository_content",
            "private_working_memory",
            "raw_tool_transcripts",
            "credentials",
        }
        for agent_id, raw_envelope in raw_envelopes.items():
            if (
                not isinstance(agent_id, str)
                or agent_id not in completed
                or agent_id not in outputs
                or agent_id not in handoffs
            ):
                raise ValueError("A handoff envelope must belong to a completed producer with a saved output.")
            envelope = WorkflowHandoffEnvelope.model_validate(raw_envelope)
            if (
                envelope.source_agent_id != agent_id
                or envelope.handoff_id != f"{envelope.run_id}:{agent_id}:v1"
                or (expected_run_id is not None and envelope.run_id != expected_run_id)
                or envelope.response != outputs[agent_id]
                or envelope.rendered != handoffs[agent_id]
                or envelope.recipient_agent_ids != expected_recipients.get(agent_id, [])
                or not set(envelope.recipient_agent_ids).issubset(agent_ids)
            ):
                raise ValueError("A saved workflow handoff envelope failed provenance or recipient validation.")
            allowed_context_sources = set(expected_predecessors.get(agent_id, []))
            if any(
                item.source_agent_id is not None
                and item.source_agent_id not in allowed_context_sources
                for item in envelope.context
            ):
                raise ValueError("A saved workflow handoff context references a non-upstream agent.")
            if not required_exclusions.issubset(set(envelope.privacy.excluded_private_data)):
                raise ValueError("A saved workflow handoff is missing required privacy exclusions.")

    current_agent_id = checkpoint.get("current_agent_id")
    current_state = checkpoint.get("current_agent_state")
    if current_agent_id is None:
        if current_state is not None:
            raise ValueError("A current agent execution state has no matching agent ID.")
        return
    if (
        not isinstance(current_agent_id, str)
        or current_agent_id not in agent_ids
        or current_agent_id in completed
        or not isinstance(current_state, dict)
    ):
        raise ValueError("The current agent execution state does not match the saved workflow.")

    for label in ("tool_history", "pending_tool_calls"):
        value = current_state.get(label, [])
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise ValueError(f"The interrupted agent's {label} must be a list of objects.")

    pending_counted = current_state.get("pending_tool_calls_counted", 0)
    pending_calls = current_state.get("pending_tool_calls", [])
    if (
        isinstance(pending_counted, bool)
        or not isinstance(pending_counted, int)
        or pending_counted < 0
        or pending_counted > len(pending_calls)
    ):
        raise ValueError("The interrupted agent's pending tool-call counter is invalid.")

    for counter_name in (
        "tool_call_count",
        "tool_turns_used",
        "generated_image_count",
        "sent_email_count",
        "generated_video_count",
        "generated_video_seconds",
    ):
        counter = current_state.get(counter_name, 0)
        if isinstance(counter, bool) or not isinstance(counter, int) or counter < 0:
            raise ValueError(f"The interrupted agent's {counter_name} counter is invalid.")


@app.post(
    "/api/v1/runs/{run_id}/resume",
    response_model=RunOut,
    status_code=202,
)
async def resume_interrupted_run(
    run_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Queue a lease-expired workflow only when its checkpoint is safe to continue."""
    run = await session.scalar(
        select(RunRecord)
        .options(selectinload(RunRecord.steps))
        .where(RunRecord.id == run_id)
        .with_for_update()
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")

    if (
        run.status != "failed"
        or "worker lease expired" not in str(run.result or "").casefold()
    ):
        raise HTTPException(
            status_code=409,
            detail="Only a workflow stopped by worker-lease expiry can be resumed through this endpoint.",
        )

    checkpoint = run.execution_state
    if not isinstance(checkpoint, dict):
        raise HTTPException(
            status_code=409,
            detail="The interrupted workflow has no valid execution checkpoint.",
        )
    request_payload = checkpoint.get("request")
    if not isinstance(request_payload, dict):
        raise HTTPException(
            status_code=409,
            detail="The interrupted workflow is missing its saved request.",
        )
    if (
        not isinstance(checkpoint.get("completed_agent_ids"), list)
        or not isinstance(checkpoint.get("outputs"), dict)
        or not isinstance(checkpoint.get("handoffs"), dict)
    ):
        raise HTTPException(
            status_code=409,
            detail="The interrupted workflow checkpoint is incomplete or malformed.",
        )
    current_agent_id = checkpoint.get("current_agent_id")
    current_agent_state = checkpoint.get("current_agent_state")
    if (
        current_agent_id is not None
        and (
            not isinstance(current_agent_id, str)
            or not isinstance(current_agent_state, dict)
        )
    ):
        raise HTTPException(
            status_code=409,
            detail="The interrupted agent's execution state is incomplete.",
        )
    if current_agent_state is not None and not isinstance(current_agent_state, dict):
        raise HTTPException(
            status_code=409,
            detail="The interrupted agent's execution state is malformed.",
        )

    try:
        saved_request = RunCreate.model_validate(request_payload)
        _validate_interrupted_workflow_checkpoint(
            checkpoint,
            saved_request,
            expected_run_id=run.id,
        )
        await _validate_workflow_request(session, saved_request)
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=409,
            detail="The saved workflow request is no longer valid and must be repaired before resumption.",
        ) from exc
    except HTTPException as exc:
        raise HTTPException(
            status_code=409,
            detail="The saved workflow is no longer valid and must be repaired before resumption.",
        ) from exc

    # Preserve the same run-before-action lock ordering used by lease recovery
    # and external action commits. Any ambiguous dispatch blocks continuation:
    # a human must inspect the remote service before a replacement run is made.
    uncertain_actions = list((await session.scalars(
        select(AgentToolAction)
        .where(
            AgentToolAction.run_id == run.id,
            AgentToolAction.status.in_(["started", "outcome_unknown"]),
        )
        .order_by(AgentToolAction.created_at.asc(), AgentToolAction.id.asc())
        .with_for_update()
    )).all())
    if uncertain_actions:
        raise HTTPException(
            status_code=409,
            detail=(
                "This workflow has a started or outcome-unknown tool action. "
                "Inspect the external service and resolve that action before resuming; "
                "the runtime will not replay an uncertain operation."
            ),
        )

    # Queue only after validation and all action-ledger checks succeed. The
    # existing durable queue claimant will acquire the worker lease and load
    # the exact saved per-tool checkpoint on its next execution.
    run.status = "queued"
    run.result = None
    run.completed_at = None
    run.execution_lease_token = None
    run.execution_lease_expires_at = None
    await session.commit()
    await session.refresh(run, attribute_names=["steps"])
    schedule_queued_run(run.id, saved_request)
    return run


@app.get("/api/v1/workflow-sessions", response_model=list[WorkflowSessionOut])
async def list_workflow_sessions(
    limit: int = 50,
    include_archived: bool = False,
    session: AsyncSession = Depends(get_session),
):
    statement = select(WorkflowSession)
    if not include_archived:
        statement = statement.where(WorkflowSession.archived.is_(False))
    return list((await session.scalars(
        statement.order_by(
            WorkflowSession.updated_at.desc(),
            WorkflowSession.id.desc(),
        ).limit(max(1, min(limit, 100)))
    )).all())


@app.post(
    "/api/v1/workflow-sessions",
    response_model=WorkflowSessionOut,
    status_code=201,
)
async def create_workflow_session(
    payload: WorkflowSessionCreate,
    session: AsyncSession = Depends(get_session),
):
    session_id = payload.id or str(uuid4())
    existing = await session.get(WorkflowSession, session_id)
    if existing is not None:
        raise HTTPException(status_code=409, detail="A workflow session with this ID already exists.")
    now = datetime.now(timezone.utc)
    item = WorkflowSession(
        id=session_id,
        name=payload.name,
        agent_ids=[],
        run_count=0,
        created_at=now,
        updated_at=now,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


@app.get(
    "/api/v1/workflow-sessions/{session_id}",
    response_model=WorkflowSessionOut,
)
async def get_workflow_session(
    session_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Fetch one durable workflow session by its stable identifier."""
    item = await session.get(WorkflowSession, session_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Workflow session not found.")
    return item


@app.patch(
    "/api/v1/workflow-sessions/{session_id}",
    response_model=WorkflowSessionOut,
)
async def update_workflow_session(
    session_id: str,
    payload: WorkflowSessionUpdate,
    session: AsyncSession = Depends(get_session),
):
    item = await session.scalar(
        select(WorkflowSession)
        .where(WorkflowSession.id == session_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Workflow session not found.")
    if payload.name is not None:
        item.name = payload.name
    if payload.archived is not None:
        item.archived = payload.archived
    item.updated_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(item)
    return item


@app.get(
    "/api/v1/workflow-sessions/{session_id}/runs",
    response_model=list[RunOut],
)
async def list_workflow_session_runs(
    session_id: str,
    limit: int = 20,
    session: AsyncSession = Depends(get_session),
):
    """Return the newest execution records belonging to one durable session."""
    item = await session.get(WorkflowSession, session_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Workflow session not found.")
    return list((await session.scalars(
        select(RunRecord)
        .options(selectinload(RunRecord.steps))
        .where(RunRecord.session_id == session_id)
        .order_by(RunRecord.created_at.desc(), RunRecord.id.desc())
        .limit(max(1, min(limit, 100)))
    )).all())


@app.post("/api/v1/runs/start", response_model=RunOut, status_code=202)
async def start_run(payload: RunCreate, session: AsyncSession = Depends(get_session)):
    """Create a durable queued run and return immediately; execution continues in a managed task."""
    try:
        return await _queue_workflow_run(session, payload)
    except HTTPException:
        await session.rollback()
        raise


@app.post(
    "/api/v1/agents/{agent_id}/run",
    response_model=RunOut,
    status_code=202,
)
async def start_independent_agent_run(
    agent_id: str,
    payload: IndependentAgentRunCreate,
    session: AsyncSession = Depends(get_session),
):
    """Queue one agent with a fresh task, using the ordinary kernel and session memory."""
    request = RunCreate(
        agent_ids=[agent_id],
        connections=[],
        agent_queries={agent_id: payload.query},
        session_id=payload.session_id,
        operating_mode=payload.operating_mode,
        allow_auto_spawn=payload.allow_auto_spawn,
    )
    try:
        return await _queue_workflow_run(session, request)
    except HTTPException:
        await session.rollback()
        raise


@app.post("/api/v1/runs/{run_id}/decision", response_model=RunOut)
async def decide_run(
    run_id: str,
    payload: RunDecision,
    session: AsyncSession = Depends(get_session),
):
    """Approve a supervised deliverable or queue a feedback-driven revision."""
    run = await session.scalar(
        select(RunRecord)
        .options(selectinload(RunRecord.steps))
        .where(RunRecord.id == run_id)
        .with_for_update()
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    if run.status not in {"awaiting_user_approval", "awaiting_agent_revision"}:
        raise HTTPException(
            status_code=409,
            detail="This workflow is not waiting for an approval or reviewer-driven revision decision.",
        )
    waiting_for_agent_revision = run.status == "awaiting_agent_revision"
    if waiting_for_agent_revision and payload.approved:
        raise HTTPException(
            status_code=409,
            detail="The independent reviewer requested changes; the result cannot be approved yet.",
        )
    checkpoint = dict(run.execution_state or {})
    saved_request = checkpoint.get("request")
    if not isinstance(saved_request, dict):
        raise HTTPException(status_code=409, detail="The supervised workflow is missing its resumable request checkpoint.")
    if payload.approved:
        run.status = "completed"
        run.execution_state = None
        run.completed_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(run, attribute_names=["steps"])
        return run

    supervisor_review = checkpoint.get("supervisor_review")
    reviewer_feedback = ""
    if waiting_for_agent_revision:
        if (
            not isinstance(supervisor_review, dict)
            or supervisor_review.get("review_decision") != "REVISE"
        ):
            raise HTTPException(
                status_code=409,
                detail="The reviewer revision checkpoint is missing a valid REVISE decision.",
            )
        reviewer_feedback = str(supervisor_review.get("review_output") or "").strip()
        if not reviewer_feedback:
            raise HTTPException(
                status_code=409,
                detail="The independent reviewer did not provide actionable revision findings.",
            )
    revision_context = (
        "Previous reviewed draft (for revision; validate it rather than treating it as ground truth):\n"
        + str(run.result or "")[:7000]
        + (
            "\n\nIndependent reviewer findings and required agent changes:\n"
            + reviewer_feedback[:4000]
            if waiting_for_agent_revision else ""
        )
        + "\n\nUser-requested changes:\n"
        + str(payload.feedback or "").strip()[:4000]
    )[:12000]
    request_data = dict(saved_request)
    workflow_agent_ids = list(request_data.get("agent_ids") or [])
    requested_targets = (
        supervisor_review.get("target_agent_ids", [])
        if isinstance(supervisor_review, dict) else []
    )
    target_resolution_status = (
        str(supervisor_review.get("target_resolution_status") or "legacy")
        if isinstance(supervisor_review, dict) else "legacy"
    )
    if waiting_for_agent_revision and target_resolution_status == "invalid":
        # Never interpret an invalid reviewer declaration as "no target".
        # Re-run the complete workflow rather than guessing a terminal producer.
        requested_targets = workflow_agent_ids
    elif waiting_for_agent_revision and target_resolution_status == "resolved":
        allowed_targets = set(workflow_agent_ids)
        if (
            not isinstance(requested_targets, list)
            or not requested_targets
            or any(not isinstance(item, str) or item not in allowed_targets for item in requested_targets)
            or len(set(requested_targets)) != len(requested_targets)
        ):
            requested_targets = workflow_agent_ids
    direct_targets, recompute_scope = _workflow_revision_scope(
        workflow_agent_ids,
        request_data.get("connections"),
        requested_targets if isinstance(requested_targets, list) else [],
    )
    if waiting_for_agent_revision and target_resolution_status == "invalid":
        revision_context += (
            "\n\nRouting safety: the reviewer target declaration was invalid or ambiguous. "
            "This revision is intentionally sent to all workflow participants so no responsible producer is skipped."
        )
    request_data["user_feedback"] = revision_context
    request_data["user_feedback_target_agent_ids"] = direct_targets
    revised_request = RunCreate.model_validate(request_data)

    completed_agent_ids = set(checkpoint.get("completed_agent_ids") or [])
    completed_agent_ids.difference_update(recompute_scope)
    outputs = dict(checkpoint.get("outputs") or {})
    handoffs = dict(checkpoint.get("handoffs") or {})
    handoff_envelopes = dict(
        checkpoint.get("handoff_envelopes")
        or getattr(run, "workflow_handoffs", None)
        or {}
    )
    for target_agent_id in recompute_scope:
        outputs.pop(target_agent_id, None)
        handoffs.pop(target_agent_id, None)
        handoff_envelopes.pop(target_agent_id, None)
    checkpoint.update({
        "version": 1,
        "request": revised_request.model_dump(mode="json"),
        "completed_agent_ids": sorted(completed_agent_ids),
        "outputs": outputs,
        "handoffs": handoffs,
        "handoff_envelopes": handoff_envelopes,
        "revision_target_agent_ids": direct_targets,
        "revision_scope_agent_ids": recompute_scope,
        "current_agent_id": None,
        "current_agent_state": None,
    })
    checkpoint.pop("supervisor_review", None)
    run.execution_state = checkpoint
    run.workflow_handoffs = dict(handoff_envelopes)
    run.status = "queued"
    run.result = None
    run.completed_at = None
    await session.commit()
    await session.refresh(run, attribute_names=["steps"])
    schedule_queued_run(run.id, revised_request)
    return run


@app.post(
    "/api/v1/runs/{run_id}/review/retry",
    response_model=RunOut,
    status_code=202,
)
async def retry_workflow_review(
    run_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Retry a failed independent review without rerunning completed workflow agents."""
    run = await session.scalar(
        select(RunRecord)
        .options(selectinload(RunRecord.steps))
        .where(RunRecord.id == run_id)
        .with_for_update()
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    if run.status != "review_failed":
        raise HTTPException(
            status_code=409,
            detail="Only a workflow whose independent review failed can retry its review.",
        )

    checkpoint = dict(run.execution_state or {})
    saved_request = checkpoint.get("request")
    if not isinstance(saved_request, dict):
        raise HTTPException(
            status_code=409,
            detail="The failed review has no resumable workflow checkpoint.",
        )
    try:
        request = RunCreate.model_validate(saved_request)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=409,
            detail="The saved workflow request is invalid and cannot be reviewed again.",
        ) from exc

    if request.operating_mode != "supervised":
        raise HTTPException(
            status_code=409,
            detail="Independent review retry is available only for supervised workflows.",
        )

    expected_agent_ids = set(request.agent_ids)
    completed_agent_ids = {
        str(agent_id)
        for agent_id in (checkpoint.get("completed_agent_ids") or [])
        if str(agent_id)
    }
    outputs = checkpoint.get("outputs")
    handoffs = checkpoint.get("handoffs")
    if (
        not expected_agent_ids
        or not expected_agent_ids.issubset(completed_agent_ids)
        or not isinstance(outputs, dict)
        or not expected_agent_ids.issubset(outputs)
        or not isinstance(handoffs, dict)
        or not expected_agent_ids.issubset(handoffs)
    ):
        raise HTTPException(
            status_code=409,
            detail="The workflow does not have complete saved agent outputs for a review-only retry.",
        )

    incomplete_steps = _incomplete_workflow_step_summaries(run.steps or [])
    if incomplete_steps:
        raise HTTPException(
            status_code=409,
            detail=(
                "The workflow contains incomplete agent work and cannot retry only its reviewer: "
                + "; ".join(incomplete_steps)
            ),
        )

    checkpoint.pop("supervisor_review", None)
    checkpoint["current_agent_id"] = None
    checkpoint["current_agent_state"] = None
    run.execution_state = checkpoint
    run.status = "queued"
    run.result = None
    run.completed_at = None
    run.execution_lease_token = None
    run.execution_lease_expires_at = None
    await session.commit()
    await session.refresh(run, attribute_names=["steps"])
    schedule_queued_run(run.id, request)
    return run


@app.get(
    "/api/v1/autonomy/schedules",
    response_model=list[AgentAutonomyScheduleOut],
)
async def list_autonomy_schedules(session: AsyncSession = Depends(get_session)):
    schedules = list((await session.scalars(
        select(AgentAutonomySchedule).order_by(AgentAutonomySchedule.created_at.desc())
    )).all())
    return [_autonomy_schedule_payload(item) for item in schedules]


@app.post(
    "/api/v1/autonomy/schedules",
    response_model=AgentAutonomyScheduleOut,
    status_code=201,
)
async def create_autonomy_schedule(
    payload: AgentAutonomyScheduleCreate,
    session: AsyncSession = Depends(get_session),
):
    if payload.enabled:
        active_count = await session.scalar(
            select(func.count())
            .select_from(AgentAutonomySchedule)
            .where(AgentAutonomySchedule.enabled.is_(True))
        )
        if int(active_count or 0) >= _AUTONOMY_MAX_ENABLED_SCHEDULES:
            raise HTTPException(
                status_code=409,
                detail=f"At most {_AUTONOMY_MAX_ENABLED_SCHEDULES} autonomy schedules may be enabled.",
            )
    try:
        await _validate_workflow_request(session, payload.workflow_request)
    except HTTPException:
        await session.rollback()
        raise
    now = datetime.now(timezone.utc)
    schedule_id = str(uuid4())
    session_id = f"autonomy-{schedule_id}"
    schedule = AgentAutonomySchedule(
        id=schedule_id,
        session_id=session_id,
        name=payload.name,
        workflow_request=payload.workflow_request.model_dump(mode="json"),
        interval_seconds=payload.interval_seconds,
        max_runs=payload.max_runs,
        max_consecutive_failures=payload.max_consecutive_failures,
        consecutive_failures=0,
        runs_started=0,
        enabled=payload.enabled,
        next_run_at=now + timedelta(seconds=payload.interval_seconds),
    )
    session.add(schedule)
    await _ensure_autonomy_workflow_session(session, schedule, now=now)
    await session.commit()
    await session.refresh(schedule)
    return _autonomy_schedule_payload(schedule)


@app.patch(
    "/api/v1/autonomy/schedules/{schedule_id}",
    response_model=AgentAutonomyScheduleOut,
)
async def update_autonomy_schedule(
    schedule_id: str,
    payload: AgentAutonomyScheduleUpdate,
    session: AsyncSession = Depends(get_session),
):
    schedule = await session.get(
        AgentAutonomySchedule,
        schedule_id,
        with_for_update=True,
    )
    if schedule is None:
        raise HTTPException(status_code=404, detail="Autonomy schedule not found.")

    changes = payload.model_dump(exclude_unset=True)
    if changes.get("enabled") is True and not schedule.enabled:
        active_count = await session.scalar(
            select(func.count())
            .select_from(AgentAutonomySchedule)
            .where(
                AgentAutonomySchedule.enabled.is_(True),
                AgentAutonomySchedule.id != schedule_id,
            )
        )
        if int(active_count or 0) >= _AUTONOMY_MAX_ENABLED_SCHEDULES:
            raise HTTPException(
                status_code=409,
                detail=f"At most {_AUTONOMY_MAX_ENABLED_SCHEDULES} autonomy schedules may be enabled.",
            )
    new_request = payload.workflow_request
    if new_request is not None:
        try:
            await _validate_workflow_request(session, new_request)
        except HTTPException:
            await session.rollback()
            raise
        schedule.workflow_request = new_request.model_dump(mode="json")
    if "name" in changes and changes["name"] is not None:
        schedule.name = changes["name"]
        if schedule.session_id:
            workflow_session = await session.get(WorkflowSession, schedule.session_id)
            if workflow_session is not None:
                workflow_session.name = schedule.name
                workflow_session.updated_at = datetime.now(timezone.utc)
    interval_changed = (
        "interval_seconds" in changes
        and changes["interval_seconds"] is not None
        and changes["interval_seconds"] != schedule.interval_seconds
    )
    if interval_changed:
        schedule.interval_seconds = changes["interval_seconds"]
    if "max_runs" in changes and changes["max_runs"] is not None:
        schedule.max_runs = changes["max_runs"]
    if (
        "max_consecutive_failures" in changes
        and changes["max_consecutive_failures"] is not None
    ):
        schedule.max_consecutive_failures = changes["max_consecutive_failures"]
    was_enabled = schedule.enabled
    if "enabled" in changes and changes["enabled"] is not None:
        schedule.enabled = changes["enabled"]
    if schedule.enabled and not was_enabled:
        if schedule.runs_started >= schedule.max_runs:
            raise HTTPException(
                status_code=409,
                detail="This schedule has exhausted its run limit. Increase max_runs before resuming it.",
            )
        # An explicit owner resume is a deliberate retry after reviewing/fixing a
        # failure; reset the consecutive-failure circuit breaker, not the run count.
        schedule.consecutive_failures = 0
        schedule.last_error = None
    if new_request is not None:
        schedule.consecutive_failures = 0
        schedule.last_error = None
    if interval_changed or (schedule.enabled and not was_enabled) or new_request is not None:
        schedule.next_run_at = datetime.now(timezone.utc) + timedelta(
            seconds=schedule.interval_seconds
        )
    await session.commit()
    await session.refresh(schedule)
    return _autonomy_schedule_payload(schedule)


@app.delete("/api/v1/autonomy/schedules/{schedule_id}", status_code=204)
async def delete_autonomy_schedule(
    schedule_id: str,
    session: AsyncSession = Depends(get_session),
):
    schedule = await session.get(
        AgentAutonomySchedule,
        schedule_id,
        with_for_update=True,
    )
    if schedule is None:
        raise HTTPException(status_code=404, detail="Autonomy schedule not found.")
    await session.delete(schedule)
    await session.commit()
    return Response(status_code=204)


@app.get("/api/v1/runs", response_model=list[RunOut])
async def list_runs(limit: int = 20, session: AsyncSession = Depends(get_session)):
    safe_limit = max(1, min(limit, 100))
    runs = list(
        (
            await session.scalars(
                select(RunRecord)
                .options(selectinload(RunRecord.steps))
                .order_by(RunRecord.created_at.desc())
                .limit(safe_limit)
            )
        ).all()
    )
    return runs


@app.get("/api/v1/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: str, session: AsyncSession = Depends(get_session)):
    run = await session.scalar(
        select(RunRecord)
        .options(selectinload(RunRecord.steps))
        .where(RunRecord.id == run_id)
    )
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")
    return run


def _validated_run_workflow_handoffs(run: RunRecord) -> list[WorkflowHandoffOut]:
    """Validate provenance and the privacy contract before exposing archived handoffs."""
    raw_envelopes = run.workflow_handoffs or {}
    if not isinstance(raw_envelopes, dict):
        raise ValueError("The saved workflow handoff archive is malformed.")

    handoffs: list[WorkflowHandoffOut] = []
    for source_agent_id, raw_envelope in raw_envelopes.items():
        try:
            envelope = WorkflowHandoffEnvelope.model_validate(raw_envelope)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "A saved workflow handoff failed schema or privacy validation."
            ) from exc

        if (
            not isinstance(source_agent_id, str)
            or envelope.source_agent_id != source_agent_id
            or envelope.run_id != run.id
            or envelope.handoff_id != f"{run.id}:{source_agent_id}:v1"
        ):
            raise ValueError(
                "A saved workflow handoff failed run or source provenance validation."
            )

        handoffs.append(
            WorkflowHandoffOut.model_validate(
                envelope.model_dump(exclude={"rendered"})
            )
        )

    return sorted(handoffs, key=lambda item: (item.created_at, item.source_agent_id))


@app.get(
    "/api/v1/runs/{run_id}/handoffs",
    response_model=list[WorkflowHandoffOut],
)
async def list_run_workflow_handoffs(
    run_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Return the validated, privacy-filtered handoff archive for one run."""
    run = await session.get(RunRecord, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    try:
        return _validated_run_workflow_handoffs(run)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get(
    "/api/v1/workflow-sessions/{session_id}/handoffs",
    response_model=list[WorkflowSessionHandoffOut],
)
async def list_workflow_session_handoffs(
    session_id: str,
    limit: int = 100,
    session: AsyncSession = Depends(get_session),
):
    """Return recent handoffs across runs in one session, newest run first.

    At most the newest 100 runs are inspected and at most 200 handoffs are
    returned. The session ID is applied in the database query before any
    archive is read, so another session's context cannot enter the response.
    """
    workflow_session = await session.get(WorkflowSession, session_id)
    if workflow_session is None:
        raise HTTPException(status_code=404, detail="Workflow session not found.")

    safe_limit = max(1, min(int(limit), 200))
    runs = list((await session.scalars(
        select(RunRecord)
        .where(RunRecord.session_id == session_id)
        .order_by(RunRecord.created_at.desc(), RunRecord.id.desc())
        .limit(100)
    )).all())

    records: list[WorkflowSessionHandoffOut] = []
    for run in runs:
        try:
            handoffs = _validated_run_workflow_handoffs(run)
        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail=str(exc),
            ) from exc

        for handoff in handoffs:
            records.append(
                WorkflowSessionHandoffOut(
                    run_id=run.id,
                    run_prompt=str(run.prompt or "")[:2000],
                    run_created_at=run.created_at,
                    handoff=handoff,
                )
            )

    records.sort(
        key=lambda item: (
            item.run_created_at,
            item.handoff.created_at,
            item.run_id,
            item.handoff.source_agent_id,
        ),
        reverse=True,
    )
    return records[:safe_limit]





@app.get("/api/v1/budget", response_model=EcosystemBudgetOut)
async def get_ecosystem_budget(session: AsyncSession = Depends(get_session)):
    snapshot = await ecosystem_budget_snapshot(session)
    await session.commit()
    return snapshot


@app.put("/api/v1/budget", response_model=EcosystemBudgetOut)
async def configure_ecosystem_budget(
    payload: EcosystemBudgetUpdate,
    session: AsyncSession = Depends(get_session),
):
    try:
        await update_ecosystem_budget(
            session,
            total_limit=payload.total_limit,
            currency=payload.currency,
        )
        await session.commit()
        return await ecosystem_budget_snapshot(session)
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc




@app.get("/api/v1/usage", response_model=EcosystemUsageOut)
async def get_ecosystem_usage(session: AsyncSession = Depends(get_session)):
    return await ecosystem_usage_snapshot(session)


@app.get("/api/v1/budget/transactions", response_model=list[BudgetTransactionOut])
async def list_budget_transactions(
    limit: int = 100,
    session: AsyncSession = Depends(get_session),
):
    safe_limit = max(1, min(limit, 500))
    return list((await session.scalars(
        select(BudgetTransaction)
        .order_by(BudgetTransaction.created_at.desc())
        .limit(safe_limit)
    )).all())


@app.get("/api/v1/metrics")
async def metrics(session: AsyncSession = Depends(get_session)):
    providers = await session.scalar(select(func.count()).select_from(Provider))
    configured = await session.scalar(
        select(func.count())
        .select_from(Provider)
        .where(
            Provider.enabled.is_(True),
            (Provider.api_key_encrypted.is_not(None))
            | (Provider.provider_type == "ollama"),
        )
    )
    agents = await session.scalar(select(func.count()).select_from(Agent))
    runs = await session.scalar(select(func.count()).select_from(RunRecord))
    return {
        "providers": providers or 0,
        "configured_providers": configured or 0,
        "agents": agents or 0,
        "runs": runs or 0,
    }









def workspace_asset_output(asset: WorkspaceAsset) -> WorkspaceAssetSummaryOut:
    return WorkspaceAssetSummaryOut(
        id=asset.id,
        name=asset.name,
        mime_type=asset.mime_type,
        size_bytes=asset.size_bytes,
        run_id=asset.run_id,
        agent_id=asset.agent_id,
        agent_name=asset.agent_name,
        integration_name=asset.integration_name,
        created_at=asset.created_at,
        has_binary=bool(asset.data),
        source_url=asset.source_url,
    )


@app.get("/api/v1/assets", response_model=list[WorkspaceAssetSummaryOut])
async def list_workspace_assets(
    limit: int = 100,
    session: AsyncSession = Depends(get_session),
):
    safe_limit = max(1, min(limit, 200))
    assets = list((await session.scalars(
        select(WorkspaceAsset)
        .order_by(WorkspaceAsset.created_at.desc())
        .limit(safe_limit)
    )).all())
    return [workspace_asset_output(asset) for asset in assets]


@app.get("/api/v1/assets/{asset_id}/content")
async def download_workspace_asset(
    asset_id: str,
    session: AsyncSession = Depends(get_session),
):
    asset = await session.get(WorkspaceAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found.")
    if not asset.data:
        if asset.source_url:
            raise HTTPException(
                status_code=409,
                detail="This asset is hosted by its source service and is not stored in the workspace.",
            )
        raise HTTPException(status_code=404, detail="Asset content is not available.")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", asset.name).strip("-._") or "asset"
    safe_name = safe_name[:150]
    return StreamingResponse(
        BytesIO(asset.data),
        media_type=asset.mime_type,
        headers={
            "Content-Disposition": f'inline; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


def workspace_product_output(
    product: WorkspaceProduct,
    include_files: bool = False,
):
    # Product summaries expose metadata only. Do not validate every file's
    # contents here: one legacy source bundle must not break the whole listing.
    stored_files = product.files or {}
    if not isinstance(stored_files, dict):
        raise ValueError("Stored product files are not a JSON object.")
    if any(not isinstance(path, str) for path in stored_files):
        raise ValueError("Stored product file paths must be strings.")

    # Detailed reads still validate paths, credentials, file sizes and total
    # size. The legacy file-count cap applies only to new writes.
    files = (
        validate_product_files(
            stored_files,
            enforce_file_count_limit=False,
            allow_empty=True,
        )
        if include_files
        else stored_files
    )
    stored_metadata = product.file_metadata if isinstance(product.file_metadata, dict) else {}

    def metadata_timestamp(value, fallback: datetime) -> datetime:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                pass
        return fallback

    file_metadata = {}
    for path in files:
        entry = stored_metadata.get(path)
        if not isinstance(entry, dict):
            entry = {}
        file_metadata[path] = {
            "created_at": metadata_timestamp(entry.get("created_at"), product.created_at),
            "updated_at": metadata_timestamp(entry.get("updated_at"), product.updated_at),
        }

    payload = {
        "id": product.id,
        "name": product.name,
        "description": product.description or "",
        "file_count": len(files),
        "file_paths": sorted(files),
        "file_metadata": file_metadata,
        "created_by_agent_id": product.created_by_agent_id,
        "created_by_agent_name": product.created_by_agent_name,
        "run_id": product.run_id,
        "git_remote_repository": product.git_remote_repository,
        "git_remote_branch": product.git_remote_branch,
        "git_remote_sha": product.git_remote_sha,
        "git_auto_push_enabled": bool(product.git_auto_push_enabled),
        "git_auto_draft_pr_enabled": bool(product.git_auto_draft_pr_enabled),
        "created_at": product.created_at,
        "updated_at": product.updated_at,
    }
    if include_files:
        payload["files"] = files
        return WorkspaceProductDetailOut(**payload)
    return WorkspaceProductSummaryOut(**payload)


@app.post(
    "/api/v1/products",
    response_model=WorkspaceProductSummaryOut,
    status_code=201,
)
async def create_workspace_product(
    payload: WorkspaceProductCreate,
    session: AsyncSession = Depends(get_session),
):
    """Create a user-uploaded source bundle inside the selected agent repository."""
    agent = await session.get(Agent, payload.agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="The selected agent repository was not found.")

    try:
        name = validate_product_name(payload.name)
        description = validate_product_description(payload.description)
        files = validate_product_files(payload.files)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    product = WorkspaceProduct(
        name=name,
        description=description,
        files=files,
        created_by_agent_id=agent.id,
        created_by_agent_name=agent.name,
        run_id=None,
    )
    session.add(product)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="The uploaded repository bundle could not be saved.") from exc
    await session.refresh(product)
    return workspace_product_output(product)


@app.get("/api/v1/products", response_model=list[WorkspaceProductSummaryOut])
async def list_workspace_products(
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
):
    safe_limit = max(1, min(limit, 100))
    products = list((await session.scalars(
        select(WorkspaceProduct).order_by(
            WorkspaceProduct.updated_at.desc()
        ).limit(safe_limit)
    )).all())
    return [workspace_product_output(product) for product in products]


@app.get("/api/v1/products/{product_id}", response_model=WorkspaceProductDetailOut)
async def get_workspace_product(
    product_id: str,
    session: AsyncSession = Depends(get_session),
):
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    try:
        return workspace_product_output(product, include_files=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



@app.get(
    "/api/v1/products/{product_id}/validation-evidence",
    response_model=list[WorkspaceProductValidationEvidenceOut],
)
async def list_workspace_product_validation_evidence(
    product_id: str,
    limit: int = 50,
    offset: int = 0,
    session: AsyncSession = Depends(get_session),
):
    """List owner-attested validation observations for an agent-owned private product."""
    if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
        raise HTTPException(status_code=400, detail="Validation evidence pagination is outside supported bounds.")
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    if not product.created_by_agent_id:
        raise HTTPException(
            status_code=409,
            detail="Buyer-validation evidence requires a product assigned to an agent's private workspace.",
        )
    statement = (
        select(WorkspaceProductValidationEvidence)
        .where(WorkspaceProductValidationEvidence.product_id == product_id)
        .order_by(
            WorkspaceProductValidationEvidence.occurred_at.desc(),
            WorkspaceProductValidationEvidence.recorded_at.desc(),
            WorkspaceProductValidationEvidence.id.asc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return list((await session.scalars(statement)).all())


@app.post(
    "/api/v1/products/{product_id}/validation-evidence",
    response_model=WorkspaceProductValidationEvidenceOut,
    status_code=201,
)
async def record_workspace_product_validation_evidence(
    product_id: str,
    payload: WorkspaceProductValidationEvidenceIn,
    session: AsyncSession = Depends(get_session),
):
    """Append one owner-confirmed, anonymised buyer observation; do not infer demand or revenue."""
    product = await session.get(WorkspaceProduct, product_id, with_for_update=True)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    if not product.created_by_agent_id:
        raise HTTPException(
            status_code=409,
            detail="Buyer-validation evidence requires a product assigned to an agent's private workspace.",
        )
    if payload.owner_confirmed is not True:
        raise HTTPException(
            status_code=422,
            detail="Explicit owner confirmation is required to record buyer-validation evidence.",
        )

    evidence = WorkspaceProductValidationEvidence(
        product_id=product.id,
        event_type=payload.event_type,
        outcome=payload.outcome,
        buyer_segment=payload.buyer_segment,
        buyer_count=payload.buyer_count,
        evidence_note=payload.evidence_note,
        evidence_url=payload.evidence_url,
        occurred_at=payload.occurred_at or datetime.now(timezone.utc),
        owner_confirmed=True,
        event_source="owner_attestation",
    )
    session.add(evidence)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="The validation evidence could not be recorded.") from exc
    await session.refresh(evidence)
    return evidence


@app.get("/api/v1/products/{product_id}/channel-performance")
async def list_workspace_product_channel_performance(
    product_id: str,
    plan_id: str,
    limit: int = 200,
    session: AsyncSession = Depends(get_session),
):
    """Summarize latest cumulative owner-attested channel snapshots for one private product plan."""
    if not 1 <= limit <= 500:
        raise HTTPException(status_code=400, detail="Channel performance limit must be between 1 and 500.")
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    if not product.created_by_agent_id:
        raise HTTPException(
            status_code=409,
            detail="Channel performance is scoped to a product assigned to an agent's private workspace.",
        )
    try:
        selected_plan_channel_ids(product, plan_id)
    except ChannelPerformanceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    statement = (
        select(WorkspaceProductChannelPerformanceSnapshot)
        .where(
            WorkspaceProductChannelPerformanceSnapshot.product_id == product_id,
            WorkspaceProductChannelPerformanceSnapshot.plan_id == plan_id,
        )
        .order_by(
            WorkspaceProductChannelPerformanceSnapshot.observed_at.desc(),
            WorkspaceProductChannelPerformanceSnapshot.recorded_at.desc(),
            WorkspaceProductChannelPerformanceSnapshot.id.asc(),
        )
        .limit(limit)
    )
    snapshots = list((await session.scalars(statement)).all())
    return summarize_channel_performance(snapshots, plan_id=plan_id)


@app.post(
    "/api/v1/products/{product_id}/channel-performance",
    response_model=WorkspaceProductChannelPerformanceSnapshotOut,
    status_code=201,
)
async def record_workspace_product_channel_performance(
    product_id: str,
    payload: WorkspaceProductChannelPerformanceSnapshotIn,
    session: AsyncSession = Depends(get_session),
):
    """Append a user-confirmed cumulative channel snapshot; this is not proof of verified cash revenue."""
    product = await session.get(WorkspaceProduct, product_id, with_for_update=True)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    try:
        snapshot, _created = await append_channel_performance_snapshot(session, product, payload)
    except ChannelPerformanceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return snapshot


@app.post(
    "/api/v1/products/{product_id}/prospect-stages",
    response_model=WorkspaceProductProspectStageEventOut,
    status_code=201,
)
async def record_workspace_product_prospect_stage(
    product_id: str,
    payload: WorkspaceProductProspectStageEventIn,
    session: AsyncSession = Depends(get_session),
):
    """Append an owner-confirmed anonymised prospect stage for a private product."""
    product = await session.get(WorkspaceProduct, product_id, with_for_update=True)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    try:
        event, _created = await append_prospect_stage_event(session, product, payload)
    except ProspectPipelineError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return event


@app.get("/api/v1/products/{product_id}/prospect-pipeline")
async def get_workspace_product_prospect_pipeline(
    product_id: str,
    plan_id: str,
    limit: int = 1000,
    session: AsyncSession = Depends(get_session),
):
    """Return anonymised funnel progression and linked commercial/verified-cash outcomes."""
    if not 1 <= limit <= 2000:
        raise HTTPException(status_code=400, detail="Prospect pipeline limit must be between 1 and 2000.")
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    try:
        return await load_product_prospect_pipeline(session, product, plan_id=plan_id, limit=limit)
    except ProspectPipelineError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.get(
    "/api/v1/products/{product_id}/commercial-pilots",
    response_model=list[WorkspaceProductCommercialPilotOut],
)
async def list_workspace_product_commercial_pilots(
    product_id: str,
    limit: int = 50,
    session: AsyncSession = Depends(get_session),
):
    """List owner-attested paid pilots linked to one agent-owned private product."""
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=400, detail="Commercial-pilot limit must be between 1 and 100.")
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    if not product.created_by_agent_id:
        raise HTTPException(
            status_code=409,
            detail="Commercial pilots require a product assigned to an agent's private workspace.",
        )
    statement = (
        select(WorkspaceProductCommercialPilot)
        .where(WorkspaceProductCommercialPilot.product_id == product_id)
        .order_by(
            WorkspaceProductCommercialPilot.accepted_at.desc(),
            WorkspaceProductCommercialPilot.recorded_at.desc(),
        )
        .limit(limit)
    )
    return list((await session.scalars(statement)).all())


@app.post(
    "/api/v1/products/{product_id}/commercial-pilots",
    response_model=WorkspaceProductCommercialPilotOut,
    status_code=201,
)
async def record_workspace_product_commercial_pilot(
    product_id: str,
    payload: WorkspaceProductCommercialPilotIn,
    session: AsyncSession = Depends(get_session),
):
    """Record an already accepted paid pilot and connect it to normal delivery/invoicing."""
    product = await session.get(WorkspaceProduct, product_id, with_for_update=True)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    if not product.created_by_agent_id:
        raise HTTPException(
            status_code=409,
            detail="Commercial pilots require a product assigned to an agent's private workspace.",
        )
    if payload.owner_confirmed is not True:
        raise HTTPException(
            status_code=422,
            detail="Explicit owner confirmation of an already accepted paid agreement is required.",
        )

    canonical_reference = payload.agreement_reference.casefold()
    pilot_id = str(uuid5(
        NAMESPACE_URL,
        f"ai-ecosystem:product-commercial-pilot:{product.id}:{canonical_reference}",
    ))
    existing = await session.get(WorkspaceProductCommercialPilot, pilot_id)
    if existing is not None:
        existing_accepted_at = existing.accepted_at
        if existing_accepted_at.tzinfo is None:
            existing_accepted_at = existing_accepted_at.replace(tzinfo=timezone.utc)
        else:
            existing_accepted_at = existing_accepted_at.astimezone(timezone.utc)
        same_terms = (
            existing.product_id == product.id
            and existing.agreement_reference.casefold() == canonical_reference
            and existing.title == payload.title
            and existing.buyer_segment == payload.buyer_segment
            and existing.scope_of_work == payload.scope_of_work
            and Decimal(str(existing.amount)) == payload.amount
            and existing.currency == payload.currency
            and existing.payment_terms == payload.payment_terms
            and list(existing.milestones or []) == payload.milestones
            and existing_accepted_at == payload.accepted_at
            and existing.evidence_note == payload.evidence_note
            and existing.evidence_url == payload.evidence_url
            and existing.owner_confirmed is True
            and existing.prospect_reference == payload.prospect_reference
            and existing.source_plan_id == payload.source_plan_id
            and existing.source_channel_id == payload.source_channel_id
        )
        if same_terms:
            return existing
        raise HTTPException(
            status_code=409,
            detail="This product already has a paid pilot with that agreement reference and different terms.",
        )

    lead_id = hashlib.sha256(
        f"ai-ecosystem:product-commercial-pilot:{product.id}:{pilot_id}".encode("utf-8")
    ).hexdigest()
    if await session.get(IncomeOpportunityLead, lead_id) is not None:
        raise HTTPException(
            status_code=409,
            detail="A conflicting income workflow already uses this commercial-pilot reference.",
        )

    recorded_at = datetime.now(timezone.utc)
    accepted_at = payload.accepted_at.astimezone(timezone.utc)
    attempt_id = str(uuid4())
    amount_text = format(payload.amount, "f")
    private_destination = f"private-product-pilot://{pilot_id}"
    preparation = {
        "destination_url": private_destination,
        "recipient_name": payload.buyer_segment,
        "subject": payload.title,
        "proposed_compensation": f"{payload.currency} {amount_text}",
        "payment_terms": payload.payment_terms,
        "opening": (
            "The owner reports that this paid pilot has already been accepted by the buyer. "
            "The ecosystem did not send the proposal or contact the buyer."
        ),
        "proposal_body": payload.scope_of_work,
        "delivery_plan": (
            "Deliver the owner-recorded accepted scope through the agreed milestones. "
            "Record evidence for each milestone before preparing an invoice."
        ),
        "milestones": list(payload.milestones),
        "risks_and_assumptions": (
            "Acceptance is owner-attested, not independently verified. Contract value is "
            "not earned cash; only a reconciled trusted receipt can establish received income."
        ),
    }
    draft_hash = _income_opportunity_preparation_hash(preparation)
    attempt = {
        "attempt_id": attempt_id,
        "draft_hash": draft_hash,
        "destination_url": private_destination,
        "status": "owner_reported_submitted",
        "started_at": accepted_at.isoformat(),
        "owner_confirmed": True,
        "evidence_note": payload.evidence_note,
        "external_submission_performed": True,
        "outcome": "submitted",
        "reported_at": accepted_at.isoformat(),
        "outcome_evidence": payload.evidence_note,
        "outcome_source": "owner_attestation",
        "submission_method": "owner_reported_external_agreement",
    }
    preparation.update({
        "version": 1,
        "draft_hash": draft_hash,
        "prepared_at": accepted_at.isoformat(),
        "approval": {
            "status": "consumed_for_handoff",
            "owner_confirmed": True,
            "draft_hash": draft_hash,
            "destination_url": private_destination,
            "evidence_note": "Owner confirmed that the exact paid-pilot agreement was accepted.",
            "approved_at": accepted_at.isoformat(),
            "scope": "Record an already accepted paid pilot; no outbound submission.",
            "submission_performed": False,
            "consumed_at": accepted_at.isoformat(),
            "attempt_id": attempt_id,
        },
        "approval_history": [],
        "submission_attempt": attempt,
        "submission_attempts": [attempt],
    })
    acceptance = {
        "response_id": str(uuid4()),
        "attempt_id": attempt_id,
        "response": "accepted",
        "owner_confirmed": True,
        "evidence_note": payload.evidence_note,
        "recorded_at": recorded_at.isoformat(),
        "response_source": "owner_attestation",
        "acceptance_type": "already_accepted_paid_pilot",
    }
    pilot_assessment = {
        "version": 1,
        "assessment_status": "incomplete",
        "missing_fields": ["estimated_hours", "direct_cost", "platform_fees", "delivery_effort"],
        "inputs": {
            "source_verified": False,
            "acceptance_source": "owner_attestation",
            "amount_is_contract_value_not_received_cash": True,
        },
        "score": None,
        "actual_income_verified": False,
        "score_is_not_authorization": True,
        "commercial_origin": "private_workspace_product",
        "product_id": product.id,
        "commercial_pilot": {
            "pilot_id": pilot_id,
            "agreement_reference": payload.agreement_reference,
            "title": payload.title,
            "buyer_segment": payload.buyer_segment,
            "scope_of_work": payload.scope_of_work,
            "amount": amount_text,
            "currency": payload.currency,
            "payment_terms": payload.payment_terms,
            "milestones": list(payload.milestones),
            "accepted_at": accepted_at.isoformat(),
            "owner_confirmed": True,
            "event_source": "owner_attestation",
        },
        "preparation": preparation,
        "client_response": acceptance,
        "client_response_history": [acceptance],
    }
    lead = IncomeOpportunityLead(
        id=lead_id,
        name=payload.title,
        category="product_pilot",
        source_name="private_product_commercial_pilot",
        source_url="",
        evidence_id=pilot_id,
        evidence_title="Owner-attested accepted paid pilot",
        evidence_excerpt=payload.evidence_note,
        published_at=None,
        expires_at=None,
        expires_at_utc=None,
        gross_payout=payload.amount,
        payout_currency=payload.currency,
        estimated_hours=None,
        payment_terms=payload.payment_terms,
        payment_timing=None,
        eligibility="Already accepted according to owner attestation; not independently verified.",
        location=None,
        required_capabilities=[],
        economics_complete=False,
        status="accepted",
        actual_income_verified=False,
        assessment=pilot_assessment,
        assessment_evidence=payload.evidence_note,
        assessed_at=accepted_at,
        first_run_id=None,
        last_run_id=None,
        discovered_at=accepted_at,
        last_seen_at=accepted_at,
        created_at=recorded_at,
        updated_at=recorded_at,
    )
    pilot = WorkspaceProductCommercialPilot(
        id=pilot_id,
        product_id=product.id,
        income_opportunity_id=lead_id,
        agreement_reference=payload.agreement_reference,
        title=payload.title,
        buyer_segment=payload.buyer_segment,
        scope_of_work=payload.scope_of_work,
        amount=payload.amount,
        currency=payload.currency,
        payment_terms=payload.payment_terms,
        milestones=list(payload.milestones),
        accepted_at=accepted_at,
        evidence_note=payload.evidence_note,
        evidence_url=payload.evidence_url,
        owner_confirmed=True,
        event_source="owner_attestation",
        prospect_reference=payload.prospect_reference,
        source_plan_id=payload.source_plan_id,
        source_channel_id=payload.source_channel_id,
    )
    session.add(lead)
    session.add(pilot)
    if payload.prospect_reference:
        try:
            await create_accepted_pilot_stage_event(session, product, pilot)
        except ProspectPipelineError as exc:
            await session.rollback()
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail="The paid pilot conflicted with an existing agreement reference; refresh and review its status.",
        ) from exc
    await session.refresh(pilot)
    return pilot


@app.patch(
    "/api/v1/products/{product_id}/files/rename",
    response_model=WorkspaceProductDetailOut,
)
async def rename_workspace_product_file(
    product_id: str,
    payload: WorkspaceProductFileRename,
    session: AsyncSession = Depends(get_session),
):
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")

    try:
        files = validate_product_files(
            product.files or {},
            enforce_file_count_limit=False,
            allow_empty=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if payload.old_path not in files:
        raise HTTPException(status_code=404, detail="Resource file not found.")
    if payload.old_path == payload.new_path:
        raise HTTPException(status_code=422, detail="The new path must be different from the current path.")

    try:
        validated_target = validate_product_files({
            payload.new_path: files[payload.old_path],
        })
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    new_path = next(iter(validated_target))

    remaining_files = {
        path: content for path, content in files.items()
        if path != payload.old_path
    }
    for existing_path in remaining_files:
        if (
            existing_path == new_path
            or existing_path.startswith(new_path + "/")
            or new_path.startswith(existing_path + "/")
        ):
            raise HTTPException(
                status_code=409,
                detail="The new path conflicts with an existing file or directory.",
            )

    renamed_files = dict(remaining_files)
    renamed_files[new_path] = files[payload.old_path]
    try:
        renamed_files = validate_product_files(
            renamed_files,
            enforce_file_count_limit=False,
            allow_empty=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    old_metadata = (product.file_metadata or {}).get(payload.old_path, {})
    created_at = old_metadata.get("created_at") or product.created_at.isoformat()
    now = datetime.now(timezone.utc)
    product.files = renamed_files
    updated_metadata = dict(product.file_metadata or {})
    updated_metadata[new_path] = {
        "created_at": created_at,
        "updated_at": now.isoformat(),
    }
    product.file_metadata = updated_metadata
    product.updated_at = now
    await session.commit()
    await session.refresh(product)
    try:
        return workspace_product_output(product, include_files=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete(
    "/api/v1/products/{product_id}/files",
    response_model=WorkspaceProductDetailOut,
)
async def delete_workspace_product_file(
    product_id: str,
    path: str,
    session: AsyncSession = Depends(get_session),
):
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    cleaned_path = path.strip()
    if not cleaned_path:
        raise HTTPException(status_code=422, detail="A resource file path is required.")

    try:
        files = validate_product_files(
            product.files or {},
            enforce_file_count_limit=False,
            allow_empty=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if cleaned_path not in files:
        raise HTTPException(status_code=404, detail="Resource file not found.")

    remaining_files = {
        file_path: content for file_path, content in files.items()
        if file_path != cleaned_path
    }
    product.files = remaining_files
    product.updated_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(product)
    try:
        return workspace_product_output(product, include_files=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post(
    "/api/v1/products/bulk-delete-files",
    response_model=WorkspaceProductBulkFileDeleteOut,
)
async def bulk_delete_workspace_product_files(
    payload: WorkspaceProductBulkFileDelete,
    session: AsyncSession = Depends(get_session),
):
    products_by_id: dict[str, WorkspaceProduct] = {}
    files_by_id: dict[str, dict[str, str]] = {}
    paths_by_id: dict[str, set[str]] = {}

    # Resolve and validate every target before mutating any product. A missing
    # project or file therefore rejects the entire request without partial deletion.
    for resource in payload.resources:
        product = products_by_id.get(resource.product_id)
        if product is None:
            product = await session.get(WorkspaceProduct, resource.product_id)
            if product is None:
                raise HTTPException(
                    status_code=404,
                    detail="Product not found: " + resource.product_id,
                )
            try:
                files_by_id[resource.product_id] = validate_product_files(
                    product.files or {},
                    enforce_file_count_limit=False,
                    allow_empty=True,
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            products_by_id[resource.product_id] = product
            paths_by_id[resource.product_id] = set()

        product_files = files_by_id[resource.product_id]
        if resource.path not in product_files:
            raise HTTPException(
                status_code=404,
                detail="Resource file not found: " + resource.path,
            )
        paths_by_id[resource.product_id].add(resource.path)

    now = datetime.now(timezone.utc)
    for product_id, product in products_by_id.items():
        deleted_paths = paths_by_id[product_id]
        product.files = {
            path: content
            for path, content in files_by_id[product_id].items()
            if path not in deleted_paths
        }
        product.updated_at = now

    await session.commit()

    updated_products = []
    for product in products_by_id.values():
        await session.refresh(product)
        try:
            updated_products.append(workspace_product_output(product))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return WorkspaceProductBulkFileDeleteOut(
        deleted_count=len(payload.resources),
        products=updated_products,
    )


@app.put(
    "/api/v1/products/{product_id}/git-automation",
    response_model=WorkspaceProductSummaryOut,
)
async def update_workspace_product_git_automation(
    product_id: str,
    payload: WorkspaceProductGitAutomationUpdate,
    session: AsyncSession = Depends(get_session),
):
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    if payload.git_auto_push_enabled:
        if not product.git_remote_repository or not product.git_remote_branch:
            raise HTTPException(
                status_code=409,
                detail="Clone or connect this product to its exact GitHub repository before enabling automation.",
            )
        github_provider = await session.scalar(
            select(Provider).where(Provider.provider_type == "github")
        )
        if (
            github_provider is None
            or not github_provider.enabled
            or not github_provider.api_key_encrypted
        ):
            raise HTTPException(
                status_code=409,
                detail="An enabled official GitHub credential must already be saved before granting automatic publishing.",
            )
        from urllib.parse import urlsplit
        github_base = str(github_provider.api_base or "https://api.github.com").strip()
        try:
            parsed = urlsplit(github_base)
            port = parsed.port
        except ValueError:
            parsed = None
            port = None
        if not (
            parsed is not None
            and parsed.scheme == "https"
            and parsed.hostname == "api.github.com"
            and port in (None, 443)
            and parsed.username is None
            and parsed.password is None
            and parsed.path.rstrip("/") in {"", "/"}
            and not parsed.query
            and not parsed.fragment
        ):
            raise HTTPException(
                status_code=409,
                detail="Automatic GitHub publishing only supports the official https://api.github.com endpoint.",
            )
    product.git_auto_push_enabled = payload.git_auto_push_enabled
    product.git_auto_draft_pr_enabled = payload.git_auto_draft_pr_enabled
    product.updated_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(product)
    return workspace_product_output(product)


@app.get("/api/v1/products/{product_id}/archive")
async def download_workspace_product(
    product_id: str,
    session: AsyncSession = Depends(get_session),
):
    product = await session.get(WorkspaceProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    try:
        archive = build_product_archive(
            product.name,
            product.files or {},
            enforce_file_count_limit=False,
            allow_empty=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    filename = re.sub(r"[^A-Za-z0-9._-]+", "-", product.name.strip()).strip("-._") or "product"
    filename = filename[:80] + ".zip"
    return StreamingResponse(
        BytesIO(archive),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def workspace_repository_output(
    repository: WorkspaceRepository,
    files: list[WorkspaceRepositoryFile] | None = None,
) -> WorkspaceRepositorySummaryOut:
    ordered_files = sorted(files or [], key=lambda item: item.path.casefold())
    return WorkspaceRepositorySummaryOut(
        id=repository.id,
        name=repository.name,
        description=repository.description or "",
        scope=repository.scope,
        agent_ids=list(repository.agent_ids or []),
        file_count=len(ordered_files),
        total_bytes=sum(int(item.size_bytes or 0) for item in ordered_files),
        files=[
            WorkspaceRepositoryFileOut(
                path=item.path,
                mime_type=item.mime_type or "application/octet-stream",
                size_bytes=int(item.size_bytes or 0),
                source_type=item.source_type or "upload",
                source_url=item.source_url,
                uploader_name=item.uploader_name or "Workspace user",
                agent_id=item.agent_id,
                agent_name=item.agent_name,
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item in ordered_files
        ],
        created_at=repository.created_at,
        updated_at=repository.updated_at,
    )


async def _saved_workflow_agent_ids(session: AsyncSession) -> list[str]:
    diagram = await session.get(WorkflowDiagram, "workspace")
    configured_ids = list(getattr(diagram, "node_ids", None) or []) if diagram else []
    if not configured_ids:
        return []
    enabled_ids = set((await session.scalars(
        select(Agent.id).where(
            Agent.enabled.is_(True),
            Agent.id.in_(configured_ids),
        )
    )).all())
    return [agent_id for agent_id in dict.fromkeys(configured_ids) if agent_id in enabled_ids]


async def _validate_group_repository_members(
    session: AsyncSession,
    requested_agent_ids: list[str],
) -> list[str]:
    member_ids = [str(value).strip() for value in requested_agent_ids]
    if len(member_ids) < 2 or len(member_ids) != len(set(member_ids)):
        raise HTTPException(
            status_code=422,
            detail="Select at least two different workflow agents.",
        )
    workflow_ids = await _saved_workflow_agent_ids(session)
    if len(workflow_ids) < 3:
        raise HTTPException(
            status_code=409,
            detail="The saved workflow must contain at least three enabled agents to create a group repository.",
        )
    if not set(member_ids).issubset(set(workflow_ids)):
        raise HTTPException(
            status_code=422,
            detail="Every group member must be an enabled agent on the saved workflow.",
        )
    if len(member_ids) >= len(workflow_ids):
        raise HTTPException(
            status_code=422,
            detail="A group repository must include fewer than all agents in the saved workflow.",
        )
    return member_ids


async def _shared_repository_files(
    session: AsyncSession,
    repository_id: str,
) -> list[WorkspaceRepositoryFile]:
    return list((await session.scalars(
        select(WorkspaceRepositoryFile)
        .where(WorkspaceRepositoryFile.repository_id == repository_id)
        .order_by(WorkspaceRepositoryFile.path.asc())
    )).all())


WORKSPACE_SHARED_REPOSITORY_ID = "workspace-shared-repo"


async def _get_or_create_workspace_shared_repository(
    session: AsyncSession,
) -> WorkspaceRepository:
    repository = await session.get(WorkspaceRepository, WORKSPACE_SHARED_REPOSITORY_ID)
    if repository is not None:
        if repository.scope != "workspace":
            raise HTTPException(status_code=409, detail="The workspace shared repository ID is already in use.")
        return repository

    candidate = WorkspaceRepository(
        id=WORKSPACE_SHARED_REPOSITORY_ID,
        name="Workspace shared repository",
        description="Shared data repository available to every enabled agent in the saved workflow and the workspace user.",
        scope="workspace",
        agent_ids=[],
    )
    # Multiple API replicas may initialize the singleton at the same time.
    # Keep a duplicate-key race inside a savepoint so the surrounding request
    # transaction remains usable, then return the row created by the winner.
    try:
        async with session.begin_nested():
            session.add(candidate)
            await session.flush()
        return candidate
    except IntegrityError:
        repository = await session.scalar(
            select(WorkspaceRepository)
            .where(WorkspaceRepository.id == WORKSPACE_SHARED_REPOSITORY_ID)
            .execution_options(populate_existing=True)
        )
        if repository is None:
            raise
        if repository.scope != "workspace":
            raise HTTPException(
                status_code=409,
                detail="The workspace shared repository ID is already in use.",
            )
        return repository


async def _upsert_workspace_repository_file(
    session: AsyncSession,
    repository: WorkspaceRepository,
    path: str,
    content: str,
    *,
    source_type: str,
    source_url: str | None,
    uploader_name: str,
    agent_id: str | None = None,
    agent_name: str | None = None,
) -> WorkspaceRepositoryFile:
    safe_files = validate_product_files({path: content})
    safe_path, safe_content = next(iter(safe_files.items()))
    data = (
        decode_binary_product_file(safe_content, path=safe_path)
        if is_binary_product_file(safe_content)
        else safe_content.encode("utf-8")
    )
    locked_repository = await session.scalar(
        workspace_repository_lock_statement(repository.id)
    )
    if locked_repository is None:
        raise HTTPException(status_code=404, detail="The target repository no longer exists.")
    repository = locked_repository
    rows = await _shared_repository_files(session, repository.id)
    by_path = {item.path: item for item in rows}
    existing = by_path.get(safe_path)
    file_count = len(rows) + (0 if existing else 1)
    total_bytes = sum(
        int(item.size_bytes or 0)
        for item in rows if item.path != safe_path
    ) + len(data)
    if file_count > MAX_PRODUCT_FILES:
        raise HTTPException(status_code=422, detail=f"A shared workspace repository can contain at most {MAX_PRODUCT_FILES} files.")
    if len(data) > MAX_PRODUCT_FILE_BYTES:
        raise HTTPException(status_code=422, detail=f"File '{safe_path}' exceeds the {MAX_PRODUCT_FILE_BYTES}-byte limit.")
    if total_bytes > MAX_PRODUCT_TOTAL_BYTES:
        raise HTTPException(status_code=422, detail=f"A shared workspace repository cannot exceed {MAX_PRODUCT_TOTAL_BYTES} bytes.")

    now = datetime.now(timezone.utc)
    row = existing or WorkspaceRepositoryFile(
        id=str(uuid4()),
        repository_id=repository.id,
        path=safe_path,
        created_at=now,
    )
    if existing is None:
        session.add(row)
        row.version_number = await next_repository_file_version(
            session, repository_id=repository.id, path=safe_path
        )
    else:
        await archive_and_advance_repository_file(session, row)
    row.mime_type = mimetypes.guess_type(safe_path)[0] or "application/octet-stream"
    row.data = data
    row.size_bytes = len(data)
    row.source_type = source_type
    row.source_url = source_url
    row.uploader_name = str(uploader_name or "Workspace user")[:180]
    row.agent_id = agent_id
    row.agent_name = agent_name
    row.updated_at = now
    repository.updated_at = now
    return row


@app.get(
    "/api/v1/workspace-repository",
    response_model=WorkspaceRepositorySummaryOut,
)
async def get_workspace_shared_repository(
    session: AsyncSession = Depends(get_session),
):
    repository = await _get_or_create_workspace_shared_repository(session)
    await session.commit()
    await session.refresh(repository)
    return workspace_repository_output(
        repository,
        await _shared_repository_files(session, repository.id),
    )


@app.post(
    "/api/v1/workspace-repository/files",
    response_model=WorkspaceRepositorySummaryOut,
)
async def upload_workspace_shared_repository_files(
    payload: WorkspaceRepositoryFilesUpload,
    session: AsyncSession = Depends(get_session),
):
    try:
        safe_files = validate_product_files(payload.files)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    repository = await _get_or_create_workspace_shared_repository(session)
    repository = await session.scalar(
        workspace_repository_lock_statement(repository.id)
    )
    if repository is None or repository.scope != "workspace":
        raise HTTPException(status_code=404, detail="Workspace shared repository not found.")
    existing = await _shared_repository_files(session, repository.id)
    existing_by_path = {item.path: item for item in existing}
    new_paths = set(safe_files).difference(existing_by_path)
    if len(existing_by_path) + len(new_paths) > MAX_PRODUCT_FILES:
        raise HTTPException(status_code=422, detail=f"A shared workspace repository can contain at most {MAX_PRODUCT_FILES} files.")
    resulting_total = sum(
        int(item.size_bytes or 0)
        for item in existing
        if item.path not in safe_files
    ) + sum(product_file_size(value, path=path) for path, value in safe_files.items())
    if resulting_total > MAX_PRODUCT_TOTAL_BYTES:
        raise HTTPException(status_code=422, detail=f"A shared workspace repository cannot exceed {MAX_PRODUCT_TOTAL_BYTES} bytes.")

    now = datetime.now(timezone.utc)
    for path, value in safe_files.items():
        data = (
            decode_binary_product_file(value, path=path)
            if is_binary_product_file(value)
            else value.encode("utf-8")
        )
        row = existing_by_path.get(path)
        if row is None:
            row = WorkspaceRepositoryFile(
                id=str(uuid4()),
                repository_id=repository.id,
                path=path,
                created_at=now,
            )
            session.add(row)
            row.version_number = await next_repository_file_version(
                session, repository_id=repository.id, path=path
            )
        else:
            await archive_and_advance_repository_file(session, row)
        row.mime_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        row.data = data
        row.size_bytes = len(data)
        row.source_type = "upload"
        row.source_url = None
        row.uploader_name = "Workspace user"
        row.agent_id = None
        row.agent_name = None
        row.updated_at = now
    repository.updated_at = now
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="A shared workspace repository file could not be saved.") from exc
    await session.refresh(repository)
    return workspace_repository_output(
        repository,
        await _shared_repository_files(session, repository.id),
    )


@app.get("/api/v1/workspace-repository/files/{file_path:path}")
async def download_workspace_shared_repository_file(
    file_path: str,
    session: AsyncSession = Depends(get_session),
):
    repository = await _get_or_create_workspace_shared_repository(session)
    file_row = await session.scalar(
        select(WorkspaceRepositoryFile).where(
            WorkspaceRepositoryFile.repository_id == repository.id,
            WorkspaceRepositoryFile.path == file_path,
        )
    )
    if file_row is None:
        raise HTTPException(status_code=404, detail="Shared workspace repository file not found.")
    filename = re.sub(r"[^A-Za-z0-9._-]+", "-", file_path.rsplit("/", 1)[-1]).strip("-._") or "repository-file"
    return StreamingResponse(
        BytesIO(file_row.data),
        media_type=file_row.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{filename[:150]}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@app.post(
    "/api/v1/workspace-repository/share-assets/{asset_id}",
    response_model=WorkspaceRepositorySummaryOut,
)
async def share_workspace_asset_to_shared_repository(
    asset_id: str,
    session: AsyncSession = Depends(get_session),
):
    asset = await session.get(WorkspaceAsset, asset_id)
    if asset is None or not asset.data:
        raise HTTPException(status_code=404, detail="A stored generated asset with binary data was not found.")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", asset.name or "generated-asset").strip("-._")[:120] or "generated-asset"
    path = f"generated-media/{asset.id}/{safe_name}"
    encoded = BINARY_PRODUCT_FILE_PREFIX + base64.b64encode(asset.data).decode("ascii")
    repository = await _get_or_create_workspace_shared_repository(session)
    try:
        await _upsert_workspace_repository_file(
            session,
            repository,
            path,
            encoded,
            source_type="agent-generated",
            source_url=asset.source_url,
            uploader_name=asset.agent_name or "Agent",
            agent_id=asset.agent_id,
            agent_name=asset.agent_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="The generated asset could not be shared to the repository.") from exc
    await session.refresh(repository)
    return workspace_repository_output(
        repository,
        await _shared_repository_files(session, repository.id),
    )



@app.get("/api/v1/workspace-repository/google-drive/files")
async def search_google_drive_for_workspace_repository(
    query: str = "",
    limit: int = 10,
    session: AsyncSession = Depends(get_session),
):
    """Search the linked owner's Drive for files that may be copied into shared storage."""
    account = await session.get(WorkspaceOAuthAccount, GOOGLE_PROVIDER)
    if account is None:
        raise HTTPException(status_code=409, detail="Connect Google Workspace before importing Drive files.")
    if GOOGLE_DRIVE_READ_SCOPE not in set(account.granted_scopes or []):
        raise HTTPException(status_code=403, detail="The linked Google account has no Drive read-only permission. Reconnect Google.")

    search_text = str(query or "").strip()
    if len(search_text) > 200 or "\x00" in search_text:
        raise HTTPException(status_code=422, detail="Drive search text must contain at most 200 valid characters.")
    if not 1 <= int(limit) <= 20:
        raise HTTPException(status_code=422, detail="Drive search result limit must be between 1 and 20.")
    # Treat the input as a literal filename fragment, not as raw Drive query syntax.
    escaped = search_text.replace("\\", "\\\\").replace("'", "\\'")
    drive_query = f"name contains '{escaped}'" if escaped else ""
    try:
        result = await execute_google_workspace_operation(
            session,
            account,
            "search_drive",
            {"query": drive_query, "limit": int(limit)},
        )
        # Token refresh rotates encrypted credentials; persist them even though
        # a Drive search itself does not otherwise mutate workspace data.
        await session.commit()
    except GoogleReauthorizationRequired as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GoogleWorkspaceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    files = []
    for item in result.get("files") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        mime_type = str(item.get("mimeType") or "")
        import_format = google_drive_import_format(mime_type)
        files.append({
            "id": str(item["id"]),
            "name": str(item.get("name") or "Untitled Drive file")[:500],
            "mime_type": mime_type,
            "modified_time": item.get("modifiedTime"),
            "web_view_link": item.get("webViewLink"),
            "size_bytes": int(item.get("size") or 0),
            "importable": import_format is not None,
            "import_extension": import_format[1] if import_format else "",
        })
    return {
        "files": files,
        "next_page_available": bool(result.get("next_page_available")),
        "scope": "Drive read-only. Search does not modify Drive files.",
    }


@app.post(
    "/api/v1/workspace-repository/import-google-drive",
    response_model=WorkspaceRepositorySummaryOut,
)
async def import_google_drive_file_into_workspace_repository(
    payload: WorkspaceGoogleDriveImport,
    session: AsyncSession = Depends(get_session),
):
    """Copy one supported Drive document into the workspace repository; leave Drive unchanged."""
    account = await session.get(WorkspaceOAuthAccount, GOOGLE_PROVIDER)
    if account is None:
        raise HTTPException(status_code=409, detail="Connect Google Workspace before importing Drive files.")
    if GOOGLE_DRIVE_READ_SCOPE not in set(account.granted_scopes or []):
        raise HTTPException(status_code=403, detail="The linked Google account has no Drive read-only permission. Reconnect Google.")

    try:
        downloaded = await download_google_drive_file(
            session,
            account,
            payload.file_id,
            max_bytes=MAX_PRODUCT_FILE_BYTES,
        )
    except GoogleReauthorizationRequired as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GoogleWorkspaceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    raw_content = downloaded.get("content")
    if not isinstance(raw_content, bytes):
        raise HTTPException(status_code=502, detail="Google Drive did not return a valid file payload.")
    encoded_content = BINARY_PRODUCT_FILE_PREFIX + base64.b64encode(raw_content).decode("ascii")
    source_url = str((downloaded.get("file") or {}).get("webViewLink") or "").strip()
    if not source_url.startswith("https://"):
        source_url = None

    repository = await _get_or_create_workspace_shared_repository(session)
    try:
        await _upsert_workspace_repository_file(
            session,
            repository,
            payload.path,
            encoded_content,
            source_type="google-drive",
            source_url=source_url[:2000] if source_url else None,
            uploader_name=f"Imported from Google Drive ({account.account_email})",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="The Drive document could not be saved to the shared repository.") from exc
    await session.refresh(repository)
    return workspace_repository_output(
        repository,
        await _shared_repository_files(session, repository.id),
    )


@app.post(
    "/api/v1/workspace-repository/import",
    response_model=WorkspaceRepositorySummaryOut,
)
async def import_workspace_repository_file_from_integration(
    payload: WorkspaceRepositoryImport,
    session: AsyncSession = Depends(get_session),
):
    integration = await session.get(IntegrationConnection, payload.integration_id)
    if integration is None or not integration.enabled:
        raise HTTPException(status_code=404, detail="The selected external service integration is unavailable.")
    if integration.connector_type != "openapi" or not integration.openapi_spec:
        raise HTTPException(status_code=422, detail="Repository imports currently require a connected OpenAPI integration.")
    try:
        operations = validate_openapi_spec(integration.openapi_spec)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="The selected integration has an invalid API specification: " + str(exc)) from exc
    operation = next(
        (item for item in operations if item["operation_id"] == payload.operation_id),
        None,
    )
    if operation is None:
        raise HTTPException(status_code=404, detail="The selected read operation was not found on this integration.")
    if operation["method"] != "GET":
        raise HTTPException(status_code=403, detail="Only GET operations can import file content into the shared repository.")
    try:
        credential = decrypt_secret(integration.credential_encrypted)
        result = await execute_openapi_operation(
            integration,
            operation,
            payload.arguments,
            credential,
            capture_binary=True,
            max_file_bytes=MAX_PRODUCT_FILE_BYTES,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail="The external service request failed: " + str(exc)[:500]) from exc

    status_code = int(result.get("status_code") or 0)
    if not 200 <= status_code < 300:
        raise HTTPException(status_code=502, detail=f"The external service returned HTTP {status_code}.")
    if result.get("truncated"):
        raise HTTPException(status_code=422, detail=f"The external response exceeds the {MAX_PRODUCT_FILE_BYTES}-byte per-file limit.")
    file_content = result.get("file_content")
    if isinstance(file_content, dict) and isinstance(file_content.get("data"), str):
        try:
            raw_bytes = base64.b64decode(file_content["data"], validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise HTTPException(status_code=502, detail="The external service returned invalid binary content.") from exc
        encoded_content = BINARY_PRODUCT_FILE_PREFIX + base64.b64encode(raw_bytes).decode("ascii")
    else:
        body = result.get("body")
        if isinstance(body, (dict, list)):
            encoded_content = json.dumps(body, ensure_ascii=False, indent=2)
        elif isinstance(body, str):
            encoded_content = body
        else:
            encoded_content = json.dumps(body, ensure_ascii=False, indent=2)
    try:
        safe_files = validate_product_files({payload.path: encoded_content})
        path = next(iter(safe_files))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    source_url = integration.base_url.rstrip("/") + "/" + str(operation["path"]).lstrip("/")
    repository = await _get_or_create_workspace_shared_repository(session)
    await _upsert_workspace_repository_file(
        session,
        repository,
        path,
        encoded_content,
        source_type="external-service",
        source_url=source_url[:2000],
        uploader_name=f"Imported by workspace user from {integration.name}",
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="The external file could not be saved to the shared repository.") from exc
    await session.refresh(repository)
    return workspace_repository_output(
        repository,
        await _shared_repository_files(session, repository.id),
    )


@app.get(
    "/api/v1/agents/{agent_id}/private-repository",
    status_code=403,
)
async def get_agent_private_repository(agent_id: str):
    """Private repository manifests are available only to the owning agent runtime."""
    raise HTTPException(
        status_code=403,
        detail="Agent-private repository manifests are not available to workspace users.",
    )


@app.post(
    "/api/v1/agents/{agent_id}/private-repository/files",
    response_model=AgentPrivateRepositoryUploadOut,
)
async def upload_agent_private_repository_files(
    agent_id: str,
    payload: WorkspaceRepositoryFilesUpload,
    session: AsyncSession = Depends(get_session),
):
    """Allow the workspace owner to upload source material for exactly one agent."""
    try:
        safe_files = validate_product_files(payload.files) if payload.files else {}
        if not safe_files and payload.description is None:
            raise ValueError("Choose files or enter a repository description to save.")
        repository = await get_or_create_agent_private_repository(session, agent_id=agent_id)
        repository = await lock_agent_private_repository(
            session,
            repository_id=repository.id,
        )
        if payload.description is not None:
            repository.description = payload.description
        for path, content in safe_files.items():
            await _upsert_workspace_repository_file(
                session,
                repository,
                path,
                content,
                source_type="upload",
                source_url=None,
                uploader_name="Workspace user",
            )
        await session.commit()
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="A private repository file could not be saved.") from exc
    await session.refresh(repository)
    return AgentPrivateRepositoryUploadOut(
        agent_id=agent_id,
        files_uploaded=len(safe_files),
        description_updated=payload.description is not None,
        message="The files were contributed to the selected agent's private repository. Only that agent can inspect or retrieve them.",
    )


@app.get(
    "/api/v1/agents/{agent_id}/private-repository/files/{file_path:path}",
    status_code=403,
)
async def download_agent_private_repository_file(agent_id: str, file_path: str):
    """Private repository contents are available only to the owning agent runtime."""
    raise HTTPException(
        status_code=403,
        detail="Agent-private repository contents are not available to workspace users.",
    )


@app.get(
    "/api/v1/shared-repositories",
    response_model=list[WorkspaceRepositorySummaryOut],
)
async def list_shared_group_repositories(
    limit: int = 100,
    session: AsyncSession = Depends(get_session),
):
    repositories = list((await session.scalars(
        select(WorkspaceRepository)
        .where(WorkspaceRepository.scope == "group")
        .order_by(WorkspaceRepository.updated_at.desc())
        .limit(max(1, min(limit, 100)))
    )).all())
    repository_ids = [repository.id for repository in repositories]
    file_rows = list((await session.scalars(
        select(WorkspaceRepositoryFile)
        .where(WorkspaceRepositoryFile.repository_id.in_(repository_ids))
        .order_by(WorkspaceRepositoryFile.path.asc())
    )).all()) if repository_ids else []
    files_by_repository: dict[str, list[WorkspaceRepositoryFile]] = {}
    for item in file_rows:
        files_by_repository.setdefault(item.repository_id, []).append(item)
    return [
        workspace_repository_output(repository, files_by_repository.get(repository.id, []))
        for repository in repositories
    ]


@app.post(
    "/api/v1/shared-repositories",
    response_model=WorkspaceRepositorySummaryOut,
    status_code=201,
)
async def create_shared_group_repository(
    payload: WorkspaceRepositoryCreate,
    session: AsyncSession = Depends(get_session),
):
    member_ids = await _validate_group_repository_members(session, payload.agent_ids)
    try:
        name = validate_product_name(payload.name)
        description = validate_product_description(payload.description)
        safe_files = validate_product_files(payload.files, allow_empty=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if HANDOFF_MANIFEST_PATH in safe_files:
        raise HTTPException(status_code=422, detail="The handoff manifest path is reserved for immutable product snapshots.")

    repository = WorkspaceRepository(
        id=str(uuid4()),
        name=name,
        description=description,
        scope="group",
        agent_ids=member_ids,
    )
    session.add(repository)
    await session.flush()
    for path, content in safe_files.items():
        data = (
            decode_binary_product_file(content, path=path)
            if is_binary_product_file(content)
            else content.encode("utf-8")
        )
        session.add(WorkspaceRepositoryFile(
            id=str(uuid4()),
            repository_id=repository.id,
            path=path,
            mime_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
            data=data,
            size_bytes=len(data),
            source_type="upload",
            uploader_name="Workspace user",
        ))
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="The shared repository could not be created.") from exc
    await session.refresh(repository)
    return workspace_repository_output(
        repository,
        await _shared_repository_files(session, repository.id),
    )


@app.post(
    "/api/v1/shared-repositories/{repository_id}/files",
    response_model=WorkspaceRepositorySummaryOut,
)
async def upload_shared_group_repository_files(
    repository_id: str,
    payload: WorkspaceRepositoryFilesUpload,
    session: AsyncSession = Depends(get_session),
):
    repository = await session.scalar(
        workspace_repository_lock_statement(repository_id).where(
            WorkspaceRepository.scope == "group"
        )
    )
    if repository is None:
        raise HTTPException(status_code=404, detail="Shared group repository not found.")
    if await is_product_handoff_snapshot(session, repository_id=repository.id):
        raise HTTPException(
            status_code=409,
            detail="Product handoff snapshots are read-only; create a separate repository to publish a revision.",
        )
    try:
        safe_files = validate_product_files(payload.files)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if HANDOFF_MANIFEST_PATH in safe_files:
        raise HTTPException(status_code=422, detail="The handoff manifest path is reserved for immutable product snapshots.")

    existing = await _shared_repository_files(session, repository.id)
    existing_by_path = {item.path: item for item in existing}
    new_paths = set(safe_files).difference(existing_by_path)
    if len(existing_by_path) + len(new_paths) > MAX_PRODUCT_FILES:
        raise HTTPException(status_code=422, detail=f"A shared repository can contain at most {MAX_PRODUCT_FILES} files.")
    resulting_total = sum(
        int(item.size_bytes or 0)
        for item in existing
        if item.path not in safe_files
    ) + sum(product_file_size(content, path=path) for path, content in safe_files.items())
    if resulting_total > MAX_PRODUCT_TOTAL_BYTES:
        raise HTTPException(
            status_code=422,
            detail=f"A shared repository cannot exceed {MAX_PRODUCT_TOTAL_BYTES} bytes.",
        )

    now = datetime.now(timezone.utc)
    for path, content in safe_files.items():
        data = (
            decode_binary_product_file(content, path=path)
            if is_binary_product_file(content)
            else content.encode("utf-8")
        )
        row = existing_by_path.get(path)
        if row is None:
            row = WorkspaceRepositoryFile(
                id=str(uuid4()),
                repository_id=repository.id,
                path=path,
                created_at=now,
            )
            session.add(row)
            row.version_number = await next_repository_file_version(
                session, repository_id=repository.id, path=path
            )
        else:
            await archive_and_advance_repository_file(session, row)
        row.mime_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        row.data = data
        row.size_bytes = len(data)
        row.source_type = "upload"
        row.source_url = None
        row.uploader_name = "Workspace user"
        row.agent_id = None
        row.agent_name = None
        row.updated_at = now

    repository.updated_at = now
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="A shared repository file path could not be saved.") from exc
    await session.refresh(repository)
    return workspace_repository_output(
        repository,
        await _shared_repository_files(session, repository.id),
    )


@app.get("/api/v1/shared-repositories/{repository_id}/files/{file_path:path}")
async def download_shared_group_repository_file(
    repository_id: str,
    file_path: str,
    session: AsyncSession = Depends(get_session),
):
    repository = await session.get(WorkspaceRepository, repository_id)
    if repository is None or repository.scope != "group":
        raise HTTPException(status_code=404, detail="Shared group repository not found.")
    file_row = await session.scalar(
        select(WorkspaceRepositoryFile).where(
            WorkspaceRepositoryFile.repository_id == repository.id,
            WorkspaceRepositoryFile.path == file_path,
        )
    )
    if file_row is None:
        raise HTTPException(status_code=404, detail="Shared repository file not found.")
    filename = re.sub(
        r"[^A-Za-z0-9._-]+",
        "-",
        file_path.rsplit("/", 1)[-1],
    ).strip("-._") or "repository-file"
    return StreamingResponse(
        BytesIO(file_row.data),
        media_type=file_row.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{filename[:150]}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )



def _mcp_registry_field_requirements(
    server: dict,
    field_name: str,
) -> list[dict]:
    raw_definitions = server.get(field_name)
    if isinstance(raw_definitions, dict):
        definitions = [
            {"name": name, **(definition if isinstance(definition, dict) else {})}
            for name, definition in raw_definitions.items()
        ]
    elif isinstance(raw_definitions, list):
        definitions = raw_definitions
    else:
        definitions = []
    result = []
    for item in definitions:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        secret = bool(item.get("isSecret"))
        result.append({
            "name": name[:100],
            "description": str(item.get("description") or "")[:300],
            "required": bool(item.get("isRequired")),
            "secret": secret,
            # Never disclose a secret default to the browser.
            "has_default": bool(item.get("default") is not None) and not secret,
        })
    return result


def _mcp_registry_remote_config(integration: IntegrationConnection) -> dict:
    config = integration.remote_config if isinstance(integration.remote_config, dict) else {}
    return config


def integration_output(
    integration: IntegrationConnection,
    accesses: list[AgentIntegrationAccess] | None = None,
    agent_names: dict[str, str] | None = None,
) -> IntegrationOut:
    access_views = []
    for access in accesses or []:
        access_views.append({
            "id": access.id,
            "agent_id": access.agent_id,
            "agent_name": (agent_names or {}).get(access.agent_id, "Unknown agent"),
            "allowed_operations": access.allowed_operations or [],
            "allowed_write_operations": access.allowed_write_operations or [],
            "allow_write": access.allow_write,
        })
    operation_ids = integration_operation_ids(integration)
    return IntegrationOut(
        id=integration.id,
        name=integration.name,
        base_url=integration.base_url,
        connector_type=integration.connector_type,
        remote_url=integration.remote_url,
        registry_name=integration.registry_name,
        registry_version=integration.registry_version,
        registry_headers=_mcp_registry_remote_config(integration).get("registry_headers") or [],
        registry_variables=_mcp_registry_remote_config(integration).get("registry_variables") or [],
        connection_status=integration.connection_status,
        auth_type=integration.auth_type,
        credential_header=integration.credential_header,
        credential_prefix=integration.credential_prefix,
        allow_private_network=integration.allow_private_network,
        enabled=integration.enabled,
        has_credential=(
            bool(integration.credential_encrypted)
            or (integration.connector_type == "builtin" and integration.enabled)
        ),
        operation_ids=operation_ids,
        write_operation_ids=integration_write_operation_ids(integration),
        operations=integration_operation_details(integration),
        read_operations=(
            [
                {
                    "operation_id": item["operation_id"],
                    "method": item["method"],
                    "path": item["path"],
                    "summary": item["summary"],
                }
                for item in validate_openapi_spec(integration.openapi_spec)
                if item["method"] == "GET"
            ]
            if integration.connector_type == "openapi" and integration.openapi_spec
            else []
        ),
        accesses=access_views,
        created_at=integration.created_at,
        last_connected_at=integration.last_connected_at,
        last_health_check_at=integration.last_health_check_at,
        last_health_error=integration.last_health_error,
    )


@app.get("/api/v1/mcp-registry/search", response_model=list[MCPRegistryServerOut])
async def search_mcp_registry_servers(
    query: str,
    limit: int = 8,
):
    search_text = " ".join(str(query or "").split())[:120]
    if len(search_text) < 3:
        raise HTTPException(status_code=422, detail="Enter at least three characters to search the MCP Registry.")
    try:
        results = await search_mcp_registry(search_text, limit=max(1, min(limit, 10)))
    except Exception as exc:
        logger.warning("MCP Registry discovery failed (%s)", exc.__class__.__name__)
        raise HTTPException(
            status_code=502,
            detail="The MCP Registry could not be searched right now.",
        ) from exc
    return [
        MCPRegistryServerOut(
            name=item["name"],
            title=item["title"],
            description=item["description"],
            version=item["version"],
            repository_url=item["repository_url"],
            website_url=item["website_url"],
            headers=_mcp_registry_field_requirements(item, "headers"),
            variables=_mcp_registry_field_requirements(item, "variables"),
        )
        for item in results
    ]


@app.get("/api/v1/integrations", response_model=list[IntegrationOut])
async def list_integrations(session: AsyncSession = Depends(get_session)):
    google_account = await session.get(WorkspaceOAuthAccount, GOOGLE_PROVIDER)
    if google_account is not None:
        google_integration = await ensure_google_workspace_integration(session)
        await ensure_workspace_agent_accesses(session, google_integration)

    await ensure_provider_tool_integrations(session)

    integrations = list(
        (await session.scalars(select(IntegrationConnection).order_by(IntegrationConnection.name.asc()))).all()
    )
    if not integrations:
        return []
    for integration in integrations:
        if integration.enabled or integration.connector_type == "builtin":
            await ensure_workspace_agent_accesses(session, integration)
    await session.commit()
    integration_ids = [item.id for item in integrations]
    accesses = list(
        (await session.scalars(
            select(AgentIntegrationAccess).where(
                AgentIntegrationAccess.integration_id.in_(integration_ids)
            )
        )).all()
    )
    agents = list((await session.scalars(select(Agent))).all())
    names = {agent.id: agent.name for agent in agents}
    by_integration: dict[str, list[AgentIntegrationAccess]] = {}
    for access in accesses:
        by_integration.setdefault(access.integration_id, []).append(access)
    return [
        integration_output(item, by_integration.get(item.id, []), names)
        for item in integrations
    ]


@app.get(
    "/api/v1/tools/catalog",
    response_model=list[ToolCatalogEntryOut],
)
async def list_tool_catalog(
    q: str | None = None,
    agent_id: str | None = None,
    limit: int = 250,
    session: AsyncSession = Depends(get_session),
):
    """Search the shared connected-tool inventory with explicit per-agent grant status."""
    search = str(q or "").strip().casefold()
    if len(search) > 200:
        raise HTTPException(status_code=422, detail="Tool catalogue search cannot exceed 200 characters.")
    safe_limit = max(1, min(limit, 500))

    selected_agent = None
    if agent_id is not None:
        selected_agent = await session.get(Agent, agent_id)
        if selected_agent is None:
            raise HTTPException(status_code=404, detail="Agent not found.")

    google_account = await session.get(WorkspaceOAuthAccount, GOOGLE_PROVIDER)
    if google_account is not None:
        google_integration = await ensure_google_workspace_integration(session)
        await ensure_workspace_agent_accesses(session, google_integration)
    await ensure_provider_tool_integrations(session)

    integrations = list((await session.scalars(
        select(IntegrationConnection).order_by(IntegrationConnection.name.asc())
    )).all())
    for integration in integrations:
        if integration.enabled or integration.connector_type == "builtin":
            await ensure_workspace_agent_accesses(session, integration)
    await session.commit()

    integration_ids = [item.id for item in integrations]
    accesses = (
        list((await session.scalars(
            select(AgentIntegrationAccess).where(
                AgentIntegrationAccess.integration_id.in_(integration_ids)
            )
        )).all())
        if integration_ids else []
    )
    agents = [selected_agent] if selected_agent is not None else list(
        (await session.scalars(select(Agent).order_by(Agent.name.asc()))).all()
    )
    agent_names = {item.id: item.name for item in agents}
    access_by_pair = {
        (item.integration_id, item.agent_id): item
        for item in accesses
    }

    catalogue: list[ToolCatalogEntryOut] = []
    for integration in integrations:
        try:
            operations = integration_operation_details(integration)
            write_ids = set(integration_write_operation_ids(integration))
        except ValueError:
            # A stale/invalid connector document must not break discovery for
            # the other healthy services in the shared inventory.
            continue

        for operation in operations:
            operation_id = str(operation.get("operation_id") or "")
            if not operation_id:
                continue
            if search:
                searchable = " ".join((
                    integration.name or "",
                    integration.registry_name or "",
                    integration.connector_type or "",
                    operation_id,
                    str(operation.get("method") or ""),
                    str(operation.get("path") or ""),
                    str(operation.get("summary") or ""),
                    str(operation.get("permission") or ""),
                )).casefold()
                if search not in searchable:
                    continue

            permission = str(operation.get("permission") or "read")
            is_write = operation_id in write_ids
            grants: list[dict[str, Any]] = []
            for agent in agents:
                access = access_by_pair.get((integration.id, agent.id))
                allowed_operations = set(access.allowed_operations or []) if access else set()
                operation_granted = bool(
                    integration.enabled
                    and access is not None
                    and ("*" in allowed_operations or operation_id in allowed_operations)
                )
                write_authorized = bool(
                    operation_granted
                    and is_write
                    and has_integration_write_permission(access, operation_id)
                )
                grants.append({
                    "agent_id": agent.id,
                    "agent_name": agent_names.get(agent.id, "Unknown agent"),
                    "operation_granted": operation_granted,
                    "write_authorized": write_authorized,
                    "requires_owner_approval": bool(
                        operation_granted and is_write and not write_authorized
                    ),
                })

            catalogue.append(ToolCatalogEntryOut(
                integration_id=integration.id,
                integration_name=integration.name,
                connector_type=integration.connector_type,
                registry_name=integration.registry_name,
                enabled=integration.enabled,
                connection_status=integration.connection_status,
                operation_id=operation_id,
                method=str(operation.get("method") or ""),
                path=str(operation.get("path") or ""),
                summary=str(operation.get("summary") or operation_id)[:1200],
                permission=permission,
                agent_grants=grants,
            ))
            if len(catalogue) >= safe_limit:
                return catalogue
    return catalogue


@app.post(
    "/api/v1/integrations/{integration_id}/refresh",
    response_model=IntegrationOut,
)
async def refresh_mcp_integration(
    integration_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Refresh one registry-backed MCP service against its latest live tool inventory."""
    integration = await session.get(IntegrationConnection, integration_id)
    if integration is None:
        raise HTTPException(status_code=404, detail="Integration not found.")
    if integration.connector_type != "mcp" or not integration.registry_name:
        raise HTTPException(
            status_code=409,
            detail="Only registry-backed MCP connections can refresh their live tool inventory.",
        )

    original_state = {
        "registry_name": integration.registry_name,
        "registry_version": integration.registry_version,
        "remote_url": integration.remote_url,
        "remote_config": integration.remote_config,
        "credential_encrypted": integration.credential_encrypted,
        "credential_header": integration.credential_header,
        "credential_prefix": integration.credential_prefix,
        "enabled": integration.enabled,
    }

    async def reload_unchanged_connection() -> IntegrationConnection:
        current = await session.scalar(
            select(IntegrationConnection)
            .where(IntegrationConnection.id == integration_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if current is None:
            raise HTTPException(status_code=404, detail="Integration was removed during refresh.")
        if any(getattr(current, key) != value for key, value in original_state.items()):
            raise HTTPException(
                status_code=409,
                detail="The connection changed during refresh. Reload it and retry against the current credentials and version.",
            )
        return current

    checked_at = datetime.now(timezone.utc)
    credential_headers: dict[str, str] = {}
    credential_variables: dict[str, str] = {}
    try:
        if integration.credential_encrypted:
            saved_credential = decrypt_secret(integration.credential_encrypted)
            if saved_credential and integration.credential_header == "__mcp_registry_bundle__":
                try:
                    bundle = json.loads(saved_credential)
                except json.JSONDecodeError as exc:
                    raise ValueError("Stored MCP Registry credential bundle is invalid.") from exc
                if (
                    not isinstance(bundle, dict)
                    or bundle.get("kind") != "mcp_registry_credentials_v1"
                    or not isinstance(bundle.get("headers"), dict)
                    or not isinstance(bundle.get("variables"), dict)
                ):
                    raise ValueError("Stored MCP Registry credential bundle is invalid.")
                credential_headers = {
                    str(name): str(value)
                    for name, value in bundle["headers"].items()
                }
                credential_variables = {
                    str(name): str(value)
                    for name, value in bundle["variables"].items()
                }
            elif saved_credential:
                # Backward compatibility for MCP connections created with one header credential.
                credential_headers[integration.credential_header] = (
                    str(integration.credential_prefix or "") + saved_credential
                )
        registry_record = await get_mcp_registry_server(integration.registry_name)
        if registry_record.get("name") != original_state["registry_name"]:
            raise ValueError("MCP Registry identity did not match the saved connection.")
        saved_config = integration.remote_config if isinstance(integration.remote_config, dict) else {}
        provided_variables = {
            **(saved_config.get("variables") or {}),
            **credential_variables,
        }
        endpoint, safe_headers = resolve_remote_configuration(
            registry_record,
            provided_headers={**(saved_config.get("headers") or {}), **credential_headers},
            provided_variables=provided_variables,
            allow_missing_secrets=True,
        )
        missing_secret = any(
            isinstance(item, dict)
            and item.get("isRequired")
            and item.get("isSecret")
            and not credential_headers.get(str(item.get("name") or "").strip())
            for item in (registry_record.get("headers") or [])
        )
        if missing_secret:
            current = await reload_unchanged_connection()
            current.connection_status = "needs_auth"
            current.last_health_check_at = checked_at
            current.last_health_error = "A required MCP connection credential is missing."
            current.updated_at = checked_at
            await session.commit()
            return integration_output(current)

        discovered_tools, remote_config = await initialize_mcp_server(endpoint, safe_headers)
    except HTTPException:
        raise
    except Exception as exc:
        current = await reload_unchanged_connection()
        status_code = getattr(exc, "status_code", None)
        diagnostic = str(exc).casefold()
        authentication_required = (
            status_code in {401, 403}
            or any(marker in diagnostic for marker in (
                "http 401", "http 403", "unauthorized", "authentication required",
            ))
        )
        current.connection_status = "needs_auth" if authentication_required else "unavailable"
        current.last_health_check_at = checked_at
        current.last_health_error = (
            "The remote MCP service requires valid authentication."
            if authentication_required
            else "The MCP Registry entry or remote service could not be refreshed."
        )
        current.updated_at = checked_at
        await session.commit()
        return integration_output(current)

    current = await reload_unchanged_connection()
    remote_config = remote_config if isinstance(remote_config, dict) else {}
    secret_header_names = {
        str(item.get("name") or "").strip().lower()
        for item in (registry_record.get("headers") or [])
        if isinstance(item, dict) and item.get("isSecret")
    }
    user_supplied_header_names = {name.lower() for name in credential_headers}
    stored_headers = {
        name: value for name, value in safe_headers.items()
        if name.lower() not in secret_header_names
        and name.lower() not in user_supplied_header_names
    }
    stored_variables = {
        str(name): str(value)[:1000]
        for name, value in (registry_record.get("variables") or {}).items()
        if not (isinstance(value, dict) and value.get("isSecret"))
        and str(name) not in credential_variables
        and (provided_variables.get(str(name)) is not None)
    }
    stored_remote_config = {
        "headers": stored_headers,
        "variables": stored_variables,
        "registry_headers": _mcp_registry_field_requirements(registry_record, "headers"),
        "registry_variables": _mcp_registry_field_requirements(registry_record, "variables"),
        "protocol_version": remote_config.get("protocol_version"),
        "server_instructions": str(remote_config.get("server_instructions") or "")[:2000],
    }

    def inventory_digest(value: list[dict]) -> str:
        canonical = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    new_version = str(registry_record.get("version") or "")[:80]
    contract_changed = (
        current.registry_version != new_version
        or current.remote_url != endpoint
        or inventory_digest(list(current.mcp_tools or [])) != inventory_digest(discovered_tools)
    )
    resumed_runs: list[tuple[str, RunCreate]] = []
    if contract_changed:
        resumed_runs = await _revoke_pending_integration_actions(
            session,
            current.id,
            "The MCP Registry version, endpoint, or tool contract changed during inventory refresh.",
        )
        await _reset_integration_write_grants(session, current.id)

    current.name = str(registry_record.get("title") or current.name)[:120]
    current.base_url = endpoint[:1000]
    current.remote_url = endpoint[:2000]
    current.registry_version = new_version
    current.remote_config = stored_remote_config
    current.mcp_tools = discovered_tools
    current.connection_status = "connected"
    current.last_connected_at = checked_at
    current.last_health_check_at = checked_at
    current.last_health_error = None
    current.updated_at = checked_at

    accesses = (
        await ensure_workspace_agent_accesses(session, current)
        if current.enabled else list((await session.scalars(
            select(AgentIntegrationAccess).where(
                AgentIntegrationAccess.integration_id == current.id
            )
        )).all())
    )
    agents = list((await session.scalars(select(Agent))).all())
    names = {agent.id: agent.name for agent in agents}
    await session.commit()
    await session.refresh(current)
    for run_id, saved_request in resumed_runs:
        schedule_queued_run(run_id, saved_request)
    return integration_output(current, accesses, names)


@app.post("/api/v1/integrations/mcp", response_model=IntegrationOut, status_code=201)
async def connect_mcp_registry_server(
    payload: MCPRegistryConnect,
    session: AsyncSession = Depends(get_session),
):
    existing = await session.scalar(
        select(IntegrationConnection).where(
            IntegrationConnection.connector_type == "mcp",
            IntegrationConnection.registry_name == payload.registry_name,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail="This MCP Registry server is already installed. Refresh it or update its registry credentials.",
        )
    try:
        registry_record = await get_mcp_registry_server(payload.registry_name)
        endpoint, resolved_headers = resolve_remote_configuration(
            registry_record,
            provided_headers=payload.headers,
            provided_variables=payload.variables,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("MCP Registry server resolution failed (%s)", exc.__class__.__name__)
        raise HTTPException(status_code=502, detail="The selected MCP Registry entry could not be resolved.") from exc

    secret_header_names = {
        str(item.get("name") or "").strip().lower()
        for item in registry_record.get("headers", [])
        if isinstance(item, dict) and item.get("isSecret")
    }
    stored_default_headers = {
        name: value
        for name, value in resolved_headers.items()
        if name.lower() not in secret_header_names and name not in payload.headers
    }
    stored_default_variables = {}
    for name, definition in (registry_record.get("variables") or {}).items():
        definition = definition if isinstance(definition, dict) else {}
        if not definition.get("isSecret") and name not in payload.variables and definition.get("default") is not None:
            stored_default_variables[str(name)] = str(definition["default"])[:1000]

    remote_config = {
        "headers": stored_default_headers,
        "variables": stored_default_variables,
        "registry_headers": _mcp_registry_field_requirements(registry_record, "headers"),
        "registry_variables": _mcp_registry_field_requirements(registry_record, "variables"),
    }
    credential_bundle = {
        "kind": "mcp_registry_credentials_v1",
        "headers": payload.headers,
        "variables": payload.variables,
    }
    credential_encrypted = None
    if payload.headers or payload.variables:
        try:
            credential_encrypted = encrypt_secret(json.dumps(
                credential_bundle,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    now = datetime.now(timezone.utc)
    integration = IntegrationConnection(
        id=str(uuid4()),
        name=str(registry_record.get("title") or registry_record["name"])[:120],
        base_url=endpoint[:1000],
        connector_type="mcp",
        remote_url=endpoint[:2000],
        registry_name=registry_record["name"],
        registry_version=str(registry_record.get("version") or "")[:80],
        remote_config=remote_config,
        mcp_tools=[],
        connection_status="unavailable",
        auth_type="api_key" if credential_encrypted else "none",
        credential_encrypted=credential_encrypted,
        credential_header="__mcp_registry_bundle__",
        credential_prefix="",
        allow_private_network=False,
        enabled=True,
        last_health_check_at=now,
        last_health_error="The service has not completed its initial inventory handshake.",
        created_at=now,
        updated_at=now,
    )
    session.add(integration)
    await session.commit()
    # Reuse the same change-aware refresh path used by the Tools UI and scheduler.
    return await refresh_mcp_integration(integration.id, session)


@app.put(
    "/api/v1/integrations/{integration_id}/registry-configuration",
    response_model=IntegrationOut,
)
async def update_mcp_registry_configuration(
    integration_id: str,
    payload: MCPRegistryConnectionValues,
    session: AsyncSession = Depends(get_session),
):
    integration = await session.get(IntegrationConnection, integration_id)
    if integration is None:
        raise HTTPException(status_code=404, detail="Integration not found.")
    if integration.connector_type != "mcp" or not integration.registry_name:
        raise HTTPException(status_code=409, detail="Only registry-backed MCP services accept registry credentials.")
    credential_bundle = {
        "kind": "mcp_registry_credentials_v1",
        "headers": payload.headers,
        "variables": payload.variables,
    }
    try:
        integration.credential_encrypted = (
            encrypt_secret(json.dumps(
                credential_bundle,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ))
            if payload.headers or payload.variables else None
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    integration.auth_type = "api_key" if integration.credential_encrypted else "none"
    integration.credential_header = "__mcp_registry_bundle__"
    integration.credential_prefix = ""
    integration.updated_at = datetime.now(timezone.utc)
    await _revoke_pending_integration_actions(
        session,
        integration.id,
        "MCP Registry credentials changed while a tool action was awaiting owner approval.",
    )
    await _reset_integration_write_grants(session, integration.id)
    await session.commit()
    return await refresh_mcp_integration(integration_id, session)


@app.post("/api/v1/integrations", response_model=IntegrationOut, status_code=201)
async def create_integration(
    payload: IntegrationCreate,
    session: AsyncSession = Depends(get_session),
):
    try:
        openapi_spec = payload.openapi_spec
        if payload.openapi_url:
            openapi_spec = await fetch_openapi_document(
                payload.openapi_url,
                allow_private_network=payload.allow_private_network,
            )
        if openapi_spec is None:
            raise ValueError("An OpenAPI specification is required.")
        validate_openapi_spec(openapi_spec)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail="Could not fetch the OpenAPI document: " + str(exc)[:500],
        ) from exc

    encrypted = None
    if payload.credential:
        try:
            encrypted = encrypt_secret(payload.credential)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    integration = await session.scalar(
        select(IntegrationConnection).where(
            IntegrationConnection.connector_type == "openapi",
            func.lower(IntegrationConnection.base_url) == payload.base_url.lower(),
        )
    )
    resumed_runs: list[tuple[str, RunCreate]] = []
    if integration is not None:
        spec_changed = integration.openapi_spec != openapi_spec
        auth_context_changed = (
            integration.auth_type != payload.auth_type
            or integration.credential_header != payload.credential_header
            or integration.credential_prefix != payload.credential_prefix
            or payload.credential is not None
            or (
                payload.auth_type == "none"
                and bool(integration.credential_encrypted)
            )
        )
        approval_context_changed = (
            not payload.enabled
            or integration.enabled != payload.enabled
            or spec_changed
            or auth_context_changed
            or integration.allow_private_network != payload.allow_private_network
        )
        integration.name = payload.name
        integration.openapi_spec = openapi_spec
        integration.auth_type = payload.auth_type
        if payload.auth_type == "none":
            integration.credential_encrypted = None
        elif encrypted is not None:
            integration.credential_encrypted = encrypted
        integration.credential_header = payload.credential_header
        integration.credential_prefix = payload.credential_prefix
        integration.allow_private_network = payload.allow_private_network
        integration.enabled = payload.enabled
        integration.connection_status = "connected"
        integration.last_connected_at = datetime.now(timezone.utc)
        integration.updated_at = datetime.now(timezone.utc)

        if approval_context_changed:
            resumed_runs = await _revoke_pending_integration_actions(
                session,
                integration.id,
                "Integration configuration changed while this action was awaiting owner approval.",
            )
        if spec_changed or auth_context_changed:
            # An operation ID can survive a changed schema or a new service
            # account while referring to materially different write authority.
            # Preserve read/operation visibility, but require the owner to
            # explicitly re-grant all writes against the new execution context.
            await _reset_integration_write_grants(session, integration.id)
    else:
        integration = IntegrationConnection(
            id=str(uuid4()),
            name=payload.name,
            base_url=payload.base_url,
            openapi_spec=openapi_spec,
            auth_type=payload.auth_type,
            credential_encrypted=encrypted,
            credential_header=payload.credential_header,
            credential_prefix=payload.credential_prefix,
            allow_private_network=payload.allow_private_network,
            enabled=payload.enabled,
        )
        session.add(integration)
    await session.flush()
    await ensure_workspace_agent_accesses(session, integration)
    await session.commit()
    await session.refresh(integration)
    for run_id, saved_request in resumed_runs:
        schedule_queued_run(run_id, saved_request)
    return integration_output(integration)


@app.put("/api/v1/integrations/{integration_id}/credential", response_model=IntegrationOut)
async def reconnect_integration_credential(
    integration_id: str,
    payload: IntegrationCredentialUpdate,
    session: AsyncSession = Depends(get_session),
):
    integration = await session.get(IntegrationConnection, integration_id)
    if integration is None:
        raise HTTPException(status_code=404, detail="Integration not found.")
    try:
        integration.credential_encrypted = encrypt_secret(payload.credential)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not re.fullmatch(r"[A-Za-z0-9-]{1,100}", payload.credential_header):
        raise HTTPException(status_code=422, detail="The credential header name is invalid.")
    integration.auth_type = payload.auth_type
    integration.credential_header = payload.credential_header
    integration.credential_prefix = payload.credential_prefix
    integration.connection_status = "connected"
    integration.enabled = True
    integration.last_connected_at = datetime.now(timezone.utc)
    integration.updated_at = datetime.now(timezone.utc)

    service_key = "integration:" + integration.id
    notifications = list((await session.scalars(select(ServiceNotification).where(
        ServiceNotification.service == service_key,
        ServiceNotification.status.in_(["active", "dismissed"]),
    ))).all())
    resume_run_ids = {
        notification.run_id for notification in notifications if notification.run_id
    }
    # A credential reconnect changes the service identity under which a
    # previously approved write would execute. Revoke outstanding approvals
    # and clear saved write grants before resuming any affected workflow.
    resumed_runs = await _revoke_pending_integration_actions(
        session,
        integration.id,
        "Integration credentials changed while this action was awaiting owner approval.",
    )
    await _reset_integration_write_grants(session, integration.id)
    resolved_at = datetime.now(timezone.utc)
    for notification in notifications:
        notification.status = "resolved"
        notification.resolved_at = resolved_at
    await session.commit()
    await session.refresh(integration)
    queued_run_ids = set()
    for run_id, saved_request in resumed_runs:
        queued_run_ids.add(run_id)
        schedule_queued_run(run_id, saved_request)
    for run_id in resume_run_ids - queued_run_ids:
        schedule_paused_run_resume(run_id)
    return integration_output(integration)


@app.delete("/api/v1/integrations/{integration_id}", status_code=204)
async def delete_integration(
    integration_id: str,
    session: AsyncSession = Depends(get_session),
):
    integration = await session.get(IntegrationConnection, integration_id)
    if integration is None:
        raise HTTPException(status_code=404, detail="Integration not found.")
    accesses = list((await session.scalars(
        select(AgentIntegrationAccess).where(
            AgentIntegrationAccess.integration_id == integration_id
        )
    )).all())
    for access in accesses:
        await session.delete(access)
    pending_actions = list((await session.scalars(
        select(AgentToolAction).where(
            AgentToolAction.integration_id == integration_id,
            AgentToolAction.status.in_(["pending_approval", "pending_permission", "authorized"]),
        )
    )).all())
    resumed_runs = await _revoke_pending_tool_actions(
        session,
        pending_actions,
        "Integration was deleted before this action was approved.",
    )
    await session.delete(integration)
    await session.commit()
    for run_id, saved_request in resumed_runs:
        schedule_queued_run(run_id, saved_request)
    return Response(status_code=204)


@app.put(
    "/api/v1/integrations/{integration_id}/agents/{agent_id}",
    response_model=AgentIntegrationAccessOut,
)
async def set_agent_integration_access(
    integration_id: str,
    agent_id: str,
    payload: AgentIntegrationAccessUpsert,
    session: AsyncSession = Depends(get_session),
):
    integration = await session.get(IntegrationConnection, integration_id)
    if integration is None:
        raise HTTPException(status_code=404, detail="Integration not found.")
    agent = await session.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found.")

    valid_operations = set(integration_operation_ids(integration))
    valid_write_operations = set(integration_write_operation_ids(integration))
    if "*" not in payload.allowed_operations:
        unknown = set(payload.allowed_operations) - valid_operations
        if unknown:
            raise HTTPException(
                status_code=422,
                detail="Unknown integration operation(s): " + ", ".join(sorted(unknown)[:10]),
            )
    if "*" not in payload.allowed_write_operations:
        unknown_writes = set(payload.allowed_write_operations) - valid_write_operations
        if unknown_writes:
            raise HTTPException(
                status_code=422,
                detail="Unknown or read-only write operation(s): " + ", ".join(sorted(unknown_writes)[:10]),
            )

    access = await session.scalar(
        select(AgentIntegrationAccess).where(
            AgentIntegrationAccess.integration_id == integration_id,
            AgentIntegrationAccess.agent_id == agent_id,
        )
    )
    if access is None:
        access = AgentIntegrationAccess(
            id=str(uuid4()),
            integration_id=integration_id,
            agent_id=agent_id,
            allowed_operations=payload.allowed_operations,
            allowed_write_operations=payload.allowed_write_operations,
            allow_write=payload.allow_write,
            permissions_initialized=True,
        )
        session.add(access)
    else:
        access.allowed_operations = payload.allowed_operations
        access.allowed_write_operations = payload.allowed_write_operations
        access.allow_write = payload.allow_write
        access.permissions_initialized = True
        access.updated_at = datetime.now(timezone.utc)

    allowed_operations = set(payload.allowed_operations)
    allowed_write_operations = set(payload.allowed_write_operations)
    pending_actions = list((await session.scalars(
        select(AgentToolAction).where(
            AgentToolAction.integration_id == integration_id,
            AgentToolAction.agent_id == agent_id,
            AgentToolAction.status.in_(["pending_approval", "pending_permission", "authorized"]),
        )
    )).all())
    revoked_actions = []
    for action in pending_actions:
        operation_allowed = (
            "*" in allowed_operations or action.operation_id in allowed_operations
        )
        write_allowed = (
            action.status in {"pending_permission", "authorized"}
            or payload.allow_write
            or "*" in allowed_write_operations
            or action.operation_id in allowed_write_operations
        )
        if not (operation_allowed and write_allowed):
            revoked_actions.append(action)

    resumed_runs = await _revoke_pending_tool_actions(
        session,
        revoked_actions,
        "Agent integration permissions changed before approval.",
    )
    await session.commit()
    await session.refresh(access)
    for run_id, saved_request in resumed_runs:
        schedule_queued_run(run_id, saved_request)
    return access


@app.get("/api/v1/tool-actions/pending", response_model=list[ToolActionOut])
async def list_pending_tool_actions(
    session: AsyncSession = Depends(get_session),
):
    actions = list((await session.scalars(
        select(AgentToolAction)
        .where(AgentToolAction.status.in_(["pending_permission", "pending_approval"]))
        .order_by(AgentToolAction.created_at.asc())
        .limit(100)
    )).all())
    return actions


@app.get("/api/v1/runs/{run_id}/tool-actions", response_model=list[ToolActionOut])
async def list_run_tool_actions(
    run_id: str,
    session: AsyncSession = Depends(get_session),
):
    actions = list((await session.scalars(
        select(AgentToolAction)
        .where(AgentToolAction.run_id == run_id)
        .order_by(AgentToolAction.created_at.asc())
    )).all())
    return actions


@app.post("/api/v1/tool-actions/{action_id}/resolve", response_model=ToolActionOut)
async def resolve_uncertain_tool_action(
    action_id: str,
    payload: ToolActionResolution,
    session: AsyncSession = Depends(get_session),
):
    """Record an owner's inspected outcome without ever replaying the external action."""
    candidate_run_id = await session.scalar(
        select(AgentToolAction.run_id).where(AgentToolAction.id == action_id)
    )
    run = None
    if candidate_run_id:
        run = await session.scalar(
            select(RunRecord)
            .where(RunRecord.id == candidate_run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    action = await session.scalar(
        select(AgentToolAction)
        .where(AgentToolAction.id == action_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if action is None:
        raise HTTPException(status_code=404, detail="Tool action not found.")
    if action.run_id and (run is None or run.id != action.run_id):
        raise HTTPException(status_code=409, detail="The originating workflow is no longer available.")
    if action.status not in {"started", "outcome_unknown"}:
        raise HTTPException(
            status_code=409,
            detail="Only a started or outcome-unknown action can be resolved.",
        )
    if run is not None and run.status not in {"failed", "cancelled"}:
        raise HTTPException(
            status_code=409,
            detail="The originating workflow must be failed or cancelled before an ambiguous action can be resolved.",
        )

    resolved_at = datetime.now(timezone.utc)
    owner_note = payload.note.strip()[:1000]
    if payload.resolution == "executed":
        action.status = "executed"
        action.error = None
        action.result = (
            "Workspace owner resolution: the external side effect was confirmed on the "
            "remote service. This result is an owner attestation, not a new dispatch.\n"
            "Inspection note: " + owner_note
        )[:12_000]
        # Keep the fingerprint so the original run can consume this attested result
        # instead of repeating the remote operation.
    else:
        action.status = "not_dispatched"
        action.error = (
            "Workspace owner confirmed that no external side effect was applied. "
            "Inspection note: " + owner_note
        )[:1000]
        action.result = (
            "Workspace owner resolution: no external side effect was applied. "
            "The workflow may request fresh authorization before a retry.\n"
            "Inspection note: " + owner_note
        )[:12_000]
        # A confirmed non-effect is retryable; release the unique invocation identity.
        action.invocation_fingerprint = None

    action.approval_note = owner_note
    action.completed_at = resolved_at
    await session.commit()
    await session.refresh(action)
    return action


async def _queue_tool_action_run_after_decision(
    session: AsyncSession,
    run: RunRecord | None,
    action: AgentToolAction,
) -> RunCreate | None:
    """Queue the paused run only when this exact action owns its approval checkpoint."""
    if run is None:
        return None
    checkpoint = dict(run.execution_state or {})
    if (
        run.status != "waiting_for_tool_approval"
        or checkpoint.get("pending_tool_approval_action_id") != action.id
    ):
        raise HTTPException(
            status_code=409,
            detail="The originating workflow is not waiting for approval of this exact tool action.",
        )
    request_payload = checkpoint.get("request")
    if not isinstance(request_payload, dict):
        raise HTTPException(
            status_code=409,
            detail="The paused workflow has no valid saved request and cannot be resumed.",
        )
    try:
        saved_request = RunCreate.model_validate(request_payload)
        _validate_interrupted_workflow_checkpoint(
            checkpoint,
            saved_request,
            expected_run_id=run.id,
        )
        await _validate_workflow_request(session, saved_request)
    except HTTPException as exc:
        raise HTTPException(
            status_code=409,
            detail="The paused workflow is no longer valid and must be repaired before continuation.",
        ) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=409,
            detail="The paused workflow checkpoint is invalid and cannot be resumed.",
        ) from exc

    checkpoint.pop("pending_tool_approval_action_id", None)
    run.execution_state = checkpoint
    run.status = "queued"
    run.result = None
    run.completed_at = None
    run.execution_lease_token = None
    run.execution_lease_expires_at = None
    return saved_request


@app.post("/api/v1/tool-actions/{action_id}/decision", response_model=ToolActionOut)
async def decide_tool_action(
    action_id: str,
    payload: ToolActionDecision,
    session: AsyncSession = Depends(get_session),
):
    # Use the same run-before-action lock order as worker checkpoints and
    # external action commits. The remote side effect is dispatched only by
    # the resumed worker after its durable replay reservation is committed.
    candidate_run_id = await session.scalar(
        select(AgentToolAction.run_id).where(AgentToolAction.id == action_id)
    )
    run = None
    if candidate_run_id:
        run = await session.scalar(
            select(RunRecord)
            .where(RunRecord.id == candidate_run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    action = await session.scalar(
        select(AgentToolAction)
        .where(AgentToolAction.id == action_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if action is None:
        raise HTTPException(status_code=404, detail="Tool action not found.")
    if action.run_id and (run is None or run.id != action.run_id):
        raise HTTPException(status_code=409, detail="The originating workflow is no longer available.")
    if action.run_id and (
        run.status != "waiting_for_tool_approval"
        or (run.execution_state or {}).get("pending_tool_approval_action_id") != action.id
    ):
        raise HTTPException(
            status_code=409,
            detail="The originating workflow is not waiting for approval of this exact tool action.",
        )
    if action.status not in {"pending_permission", "pending_approval"}:
        raise HTTPException(status_code=409, detail="This tool action is no longer awaiting authorization.")

    permission_request = action.status == "pending_permission"
    action.approval_note = payload.note.strip() or None

    async def queue_resumed_run():
        return await _queue_tool_action_run_after_decision(session, run, action)

    if not payload.approved:
        action.status = "denied"
        action.completed_at = datetime.now(timezone.utc)
        action.result = "The workspace owner denied this action."
        resume_request = await queue_resumed_run()
        await session.commit()
        await session.refresh(action)
        if resume_request is not None:
            schedule_queued_run(run.id, resume_request)
        return action

    async def revoke_pending_action(reason: str):
        action.status = "revoked"
        action.error = reason[:1000]
        action.completed_at = datetime.now(timezone.utc)
        resume_request = await queue_resumed_run()
        await session.commit()
        await session.refresh(action)
        if resume_request is not None:
            schedule_queued_run(run.id, resume_request)
        return action

    integration = await session.get(IntegrationConnection, action.integration_id)
    access = await session.scalar(
        select(AgentIntegrationAccess).where(
            AgentIntegrationAccess.integration_id == action.integration_id,
            AgentIntegrationAccess.agent_id == action.agent_id,
        )
    )
    if (
        integration is None
        or not integration.enabled
        or integration.connection_status != "connected"
    ):
        return await revoke_pending_action("Integration is no longer enabled or healthy.")
    if access is None:
        return await revoke_pending_action("The agent's integration access has been revoked.")

    if integration.connector_type == "mcp":
        operation = next(
            (
                item for item in (integration.mcp_tools or [])
                if isinstance(item, dict) and item.get("name") == action.operation_id
            ),
            None,
        )
        is_write = operation is not None and not mcp_tool_is_read_only(operation)
    else:
        operation = next(
            (
                item for item in validate_openapi_spec(integration.openapi_spec or {})
                if item["operation_id"] == action.operation_id
                and item["method"] == action.http_method
                and item["path"] == action.path
            ),
            None,
        )
        is_write = operation is not None and operation["method"].lower() not in {"get", "head", "options"}

    if operation is None:
        return await revoke_pending_action("The service operation changed after this action was requested.")
    allowed_operations = set(access.allowed_operations or [])
    if "*" not in allowed_operations and action.operation_id not in allowed_operations:
        return await revoke_pending_action("This operation is no longer enabled for the agent.")

    has_saved_write_permission = has_integration_write_permission(access, action.operation_id)
    if is_write and not permission_request and not has_saved_write_permission:
        return await revoke_pending_action("The agent's write permission has been revoked.")

    if permission_request and is_write:
        if payload.grant_all_write_operations:
            access.allowed_write_operations = ["*"]
            access.allow_write = False
        elif payload.persist_operation_permission:
            granted = set(access.allowed_write_operations or [])
            granted.add(action.operation_id)
            access.allowed_write_operations = sorted(granted)
            access.allow_write = False
        access.updated_at = datetime.now(timezone.utc)

    if run is not None:
        if is_write and not action.invocation_fingerprint and not (
            payload.persist_operation_permission or payload.grant_all_write_operations
        ):
            raise HTTPException(
                status_code=409,
                detail=(
                    "This legacy action has no durable invocation identity for a one-time grant. "
                    "Persist this operation's permission or start a fresh workflow."
                ),
            )
        action.status = "authorized"
        action.result = (
            "The workspace owner authorized this exact invocation. "
            "The paused workflow has been queued to execute it through the durable action ledger."
        )
        action.error = None
        action.completed_at = datetime.now(timezone.utc)
        resume_request = await queue_resumed_run()
        await session.commit()
        await session.refresh(action)
        if resume_request is not None:
            schedule_queued_run(run.id, resume_request)
        return action

    # Standalone legacy action rows have no originating workflow to resume.
    # Commit the started state before dispatch so a process crash cannot leave
    # the action looking pending and make the same remote write approvable again.
    action.status = "started"
    action.result = None
    action.error = None
    action.completed_at = None
    await session.commit()

    try:
        if integration.connector_type == "mcp":
            credential_headers = {
                name: value
                for name, value in ((integration.remote_config or {}).get("headers") or {}).items()
            }
            if integration.credential_encrypted:
                credential_headers[integration.credential_header] = (
                    str(integration.credential_prefix or "")
                    + str(decrypt_secret(integration.credential_encrypted))
                )
            result = await call_mcp_tool(
                str(integration.remote_url or integration.base_url),
                action.operation_id,
                action.arguments,
                credential_headers,
                protocol_version=str(
                    (integration.remote_config or {}).get("protocol_version") or "2025-11-25"
                ),
                input_schema=operation.get("input_schema"),
            )
            import json
            action.result = json.dumps(result, ensure_ascii=False, default=str)[:48_000]
            action.status = "failed" if result.get("isError") else "executed"
            if action.status == "failed":
                action.error = "The MCP service reported an error while executing the tool."
        else:
            credential = decrypt_secret(integration.credential_encrypted)
            result = await execute_openapi_operation(
                integration,
                operation,
                action.arguments,
                credential,
            )
            import json
            action.result = json.dumps(result, ensure_ascii=False, default=str)[:48_000]
            status_code = int(result.get("status_code", 0) or 0)
            action.status = "executed" if 200 <= status_code < 300 else "failed"
            if action.status == "failed":
                action.error = f"External API returned HTTP {status_code}."
    except Exception as exc:
        action.error = (
            "The remote outcome could not be confirmed after dispatch. Inspect the service "
            "before any retry. " + str(exc)[:700]
        )
        action.status = "outcome_unknown"
    action.completed_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(action)
    return action
