"""Database-backed leases for resumable workflow runs.

PostgreSQL workers claim rows with FOR UPDATE SKIP LOCKED. The conditional
updates are also safe on databases that ignore row-level locking (for example,
SQLite test databases). A run is at-least-once across worker crashes; external
tool adapters must still use their own idempotency keys for side effects.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RunRecord


DEFAULT_LEASE_SECONDS = 120
DEFAULT_MAX_ATTEMPTS = 5


class RunLeaseLost(RuntimeError):
    """Raised when a worker no longer owns the durable run lease."""


@dataclass(frozen=True)
class RunLease:
    run_id: str
    token: str
    attempt: int
    max_attempts: int


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _eligible_run_filter(now: datetime):
    due = or_(
        RunRecord.execution_next_attempt_at.is_(None),
        RunRecord.execution_next_attempt_at <= now,
    )
    queued_or_expired = or_(
        RunRecord.status == "queued",
        and_(
            RunRecord.status == "running",
            RunRecord.execution_lease_token.is_not(None),
            or_(
                RunRecord.execution_lease_expires_at.is_(None),
                RunRecord.execution_lease_expires_at <= now,
            ),
        ),
    )
    return and_(
        queued_or_expired,
        due,
        RunRecord.execution_attempts < RunRecord.execution_max_attempts,
    )


async def claim_next_run(
    session: AsyncSession,
    worker_id: str,
    *,
    now: datetime | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> RunLease | None:
    """Atomically claim the oldest due run or reclaim an expired worker lease."""
    moment = now or utc_now()
    candidate = await session.scalar(
        select(RunRecord)
        .where(_eligible_run_filter(moment))
        .order_by(RunRecord.created_at.asc(), RunRecord.id.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if candidate is None:
        await session.rollback()
        return None

    token = str(uuid4())
    attempt = int(candidate.execution_attempts or 0) + 1
    max_attempts = int(candidate.execution_max_attempts or DEFAULT_MAX_ATTEMPTS)
    # Repeat the eligibility predicate in the UPDATE as a compare-and-set.
    # This protects against races on databases without SELECT FOR UPDATE.
    claimed = await session.execute(
        update(RunRecord)
        .where(
            RunRecord.id == candidate.id,
            _eligible_run_filter(moment),
        )
        .execution_options(synchronize_session=False)
        .values(
            status="running",
            execution_lease_owner=worker_id[:120],
            execution_lease_token=token,
            execution_lease_expires_at=moment + timedelta(seconds=lease_seconds),
            execution_heartbeat_at=moment,
            execution_attempts=RunRecord.execution_attempts + 1,
            execution_next_attempt_at=None,
        )
    )
    if claimed.rowcount != 1:
        await session.rollback()
        return None

    await session.commit()
    return RunLease(candidate.id, token, attempt, max_attempts)


async def renew_run_lease(
    session: AsyncSession,
    run_id: str,
    token: str,
    *,
    now: datetime | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Renew only a still-live lease; an expired token can never revive itself."""
    moment = now or utc_now()
    result = await session.execute(
        update(RunRecord)
        .where(
            RunRecord.id == run_id,
            RunRecord.status == "running",
            RunRecord.execution_lease_token == token,
            RunRecord.execution_lease_expires_at > moment,
        )
        .values(
            execution_lease_expires_at=moment + timedelta(seconds=lease_seconds),
            execution_heartbeat_at=moment,
        )
    )
    await session.commit()
    return result.rowcount == 1


async def run_lease_is_live(
    session: AsyncSession,
    run_id: str,
    token: str,
    *,
    now: datetime | None = None,
) -> bool:
    moment = now or utc_now()
    found = await session.scalar(
        select(RunRecord.id).where(
            RunRecord.id == run_id,
            RunRecord.status == "running",
            RunRecord.execution_lease_token == token,
            RunRecord.execution_lease_expires_at > moment,
        )
    )
    return found is not None


async def release_run_lease(
    session: AsyncSession,
    run_id: str,
    token: str,
    *,
    now: datetime | None = None,
) -> bool:
    """Clear a still-live lease after a terminal result or authentication pause."""
    moment = now or utc_now()
    result = await session.execute(
        update(RunRecord)
        .where(
            RunRecord.id == run_id,
            RunRecord.execution_lease_token == token,
            RunRecord.execution_lease_expires_at > moment,
        )
        .values(
            execution_lease_owner=None,
            execution_lease_token=None,
            execution_lease_expires_at=None,
            execution_heartbeat_at=None,
        )
    )
    await session.commit()
    return result.rowcount == 1


async def retry_or_fail_owned_run(
    session: AsyncSession,
    run_id: str,
    token: str,
    error: str,
    *,
    now: datetime | None = None,
) -> str:
    """Requeue a failed attempt only when a resumable checkpoint still exists."""
    moment = now or utc_now()
    run = await session.scalar(
        select(RunRecord)
        .where(
            RunRecord.id == run_id,
            RunRecord.execution_lease_token == token,
            RunRecord.execution_lease_expires_at > moment,
        )
        .with_for_update()
    )
    if run is None:
        await session.rollback()
        return "lease_lost"

    has_checkpoint = isinstance(run.execution_state, dict)
    has_request = has_checkpoint and isinstance(
        run.execution_state.get("request"), dict
    )
    current_agent_id = run.execution_state.get("current_agent_id") if has_checkpoint else None
    # A worker crash inside an agent step is not safely replayable: its model
    # budget and external side effects may have advanced beyond the checkpoint.
    can_retry = (
        run.execution_attempts < run.execution_max_attempts
        and has_request
        and not current_agent_id
        and run.status in {"failed", "running"}
    )
    run.execution_lease_owner = None
    run.execution_lease_token = None
    run.execution_lease_expires_at = None
    run.execution_heartbeat_at = None
    run.execution_last_error = str(error)[:1800]

    if can_retry:
        delay_seconds = min(60, 2 ** max(0, run.execution_attempts - 1))
        run.status = "queued"
        run.completed_at = None
        run.execution_next_attempt_at = moment + timedelta(seconds=delay_seconds)
        run.result = (
            "A worker attempt failed; the saved checkpoint is queued for a bounded retry. "
            + str(error)[:900]
        )
        await session.commit()
        return "queued"

    run.status = "failed"
    run.execution_state = None
    run.execution_next_attempt_at = None
    run.result = (
        "Workflow execution failed and no safe retry remains. "
        + str(error)[:1400]
    )
    run.completed_at = moment
    await session.commit()
    return "failed"


async def fail_exhausted_runs(
    session: AsyncSession, *, now: datetime | None = None
) -> int:
    """Terminalize queued/abandoned runs whose bounded attempt budget is spent."""
    moment = now or utc_now()
    result = await session.execute(
        update(RunRecord)
        .where(
            RunRecord.execution_attempts >= RunRecord.execution_max_attempts,
            or_(
                RunRecord.status == "queued",
                and_(
                    RunRecord.status == "running",
                    RunRecord.execution_lease_token.is_not(None),
                    or_(
                        RunRecord.execution_lease_expires_at.is_(None),
                        RunRecord.execution_lease_expires_at <= moment,
                    ),
                ),
            ),
        )
        .values(
            status="failed",
            execution_state=None,
            execution_next_attempt_at=None,
            execution_lease_owner=None,
            execution_lease_token=None,
            execution_lease_expires_at=None,
            execution_heartbeat_at=None,
            execution_last_error="Maximum worker attempts exhausted.",
            result="Workflow execution stopped after the maximum worker attempts were exhausted.",
            completed_at=moment,
        )
    )
    await session.commit()
    return int(result.rowcount or 0)
