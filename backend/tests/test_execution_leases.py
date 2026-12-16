import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from fastapi import HTTPException

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, AgentToolAction, Base, RunRecord
from app.schemas import RunOut
from app.orchestrator import (
    RUN_EXECUTION_LEASE_SECONDS,
    AgentOrchestrator,
    RunExecutionLeaseLost,
    _assert_run_execution_lease,
    _external_action_fingerprint,
    _persist_external_action_result,
    _persist_external_action_start,
    DuplicateToolCall,
)


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _checkpoint():
    return {
        "version": 1,
        "request": {"agent_ids": ["agent-a"], "connections": []},
        "completed_agent_ids": ["agent-a"],
        "outputs": {"agent-a": "Completed research"},
        "handoffs": {"agent-a": "Research handoff"},
        "current_agent_id": None,
        "current_agent_state": None,
    }


def _run(
    run_id: str,
    *,
    status: str = "running",
    token: str | None = "worker-token",
    expires_at: datetime | None = None,
    created_at: datetime | None = None,
):
    return RunRecord(
        id=run_id,
        prompt="Review the service operating status.",
        strategy="workflow",
        status=status,
        execution_state=_checkpoint(),
        execution_lease_token=token,
        execution_lease_expires_at=expires_at,
        execution_attempts=2,
        created_at=created_at or datetime.now(timezone.utc),
    )


def test_expired_worker_leases_fail_safely_and_preserve_checkpoints():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
        checkpoint = _checkpoint()
        async with sessions() as session:
            session.add_all([
                _run(
                    "expired-run",
                    token="expired-token",
                    expires_at=now - timedelta(seconds=1),
                ),
                AgentToolAction(
                    id="expired-in-flight-action",
                    run_id="expired-run",
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="external-api",
                    integration_name="External API",
                    tool_name="create_record",
                    operation_id="createRecord",
                    http_method="POST",
                    path="/records",
                    arguments={"name": "Example"},
                    status="started",
                ),
                AgentToolAction(
                    id="active-in-flight-action",
                    run_id="active-run",
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="external-api",
                    integration_name="External API",
                    tool_name="create_record",
                    operation_id="createRecord",
                    http_method="POST",
                    path="/records",
                    arguments={"name": "Active"},
                    status="started",
                ),
                _run(
                    "active-run",
                    token="active-token",
                    expires_at=now + timedelta(seconds=30),
                ),
                _run(
                    "missing-expiry-run",
                    token="orphaned-token",
                    expires_at=None,
                    created_at=now - timedelta(minutes=2),
                ),
                _run(
                    "legacy-running-run",
                    token=None,
                    expires_at=None,
                    created_at=now - timedelta(hours=1),
                ),
                _run(
                    "stale-legacy-run",
                    token=None,
                    expires_at=None,
                    created_at=now - timedelta(hours=7),
                ),
            ])
            await session.commit()

        recovered = await main.recover_expired_running_runs(
            sessions,
            now=now,
        )
        assert set(recovered) == {
            "expired-run",
            "missing-expiry-run",
            "stale-legacy-run",
        }

        async with sessions() as session:
            expired = await session.get(RunRecord, "expired-run")
            missing_expiry = await session.get(RunRecord, "missing-expiry-run")
            active = await session.get(RunRecord, "active-run")
            legacy = await session.get(RunRecord, "legacy-running-run")
            stale_legacy = await session.get(RunRecord, "stale-legacy-run")
            uncertain_action = await session.get(
                AgentToolAction, "expired-in-flight-action"
            )
            active_action = await session.get(
                AgentToolAction, "active-in-flight-action"
            )
            assert expired is not None
            assert expired.status == "failed"
            assert "lease expired" in expired.result.lower()
            assert "without automatic replay" in expired.result.lower()
            assert expired.execution_state == checkpoint
            assert expired.execution_attempts == 2
            public_run = RunOut(
                id=expired.id,
                prompt=expired.prompt,
                strategy=expired.strategy,
                status=expired.status,
                result=expired.result,
                created_at=expired.created_at,
                completed_at=expired.completed_at,
                execution_attempts=expired.execution_attempts,
                steps=[],
            )
            assert public_run.execution_attempts == 2
            assert "execution_lease_token" not in public_run.model_dump()
            assert "execution_lease_expires_at" not in public_run.model_dump()
            assert expired.execution_lease_token is None
            assert expired.execution_lease_expires_at is None
            assert missing_expiry is not None
            assert missing_expiry.status == "failed"
            assert missing_expiry.execution_state == checkpoint
            assert missing_expiry.execution_lease_token is None
            assert missing_expiry.execution_lease_expires_at is None
            assert uncertain_action is not None
            assert uncertain_action.status == "outcome_unknown"
            assert "inspect service state before retrying" in uncertain_action.error.lower()
            assert main._as_utc(uncertain_action.completed_at) == now
            assert active_action is not None
            assert active_action.status == "started"
            assert active is not None and active.status == "running"
            assert legacy is not None and legacy.status == "running"
            assert stale_legacy is not None and stale_legacy.status == "failed"
            assert stale_legacy.execution_state == checkpoint

        # Repeated watchdog iterations are idempotent.
        assert await main.recover_expired_running_runs(sessions, now=now) == []
        await engine.dispose()

    asyncio.run(scenario())


def test_worker_heartbeat_renews_only_the_current_lease_owner():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime(2026, 12, 15, 11, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add_all([
                _run(
                    "owned-run",
                    token="current-worker",
                    expires_at=now + timedelta(seconds=30),
                ),
                _run(
                    "expired-owner-run",
                    token="expired-worker",
                    expires_at=now - timedelta(seconds=10),
                ),
                _run(
                    "other-worker-run",
                    token="different-worker",
                    expires_at=now + timedelta(seconds=30),
                ),
                _run(
                    "queued-run",
                    status="queued",
                    token=None,
                    expires_at=None,
                ),
            ])
            await session.commit()

        renewed = await main._renew_execution_lease_once(
            "owned-run",
            "current-worker",
            sessions,
            now=now,
        )
        expired_owner = await main._renew_execution_lease_once(
            "expired-owner-run",
            "expired-worker",
            sessions,
            now=now,
        )
        wrong_owner = await main._renew_execution_lease_once(
            "other-worker-run",
            "stale-worker",
            sessions,
            now=now,
        )
        waiting_for_claim = await main._renew_execution_lease_once(
            "queued-run",
            "new-worker",
            sessions,
            now=now,
        )
        missing_without_opt_in = await main._renew_execution_lease_once(
            "not-created-run",
            "direct-worker",
            sessions,
            now=now,
        )
        missing_during_direct_setup = await main._renew_execution_lease_once(
            "not-created-run",
            "direct-worker",
            sessions,
            now=now,
            allow_unpersisted=True,
        )
        assert renewed is True
        assert expired_owner is False
        assert wrong_owner is False
        assert waiting_for_claim is True
        assert missing_without_opt_in is False
        assert missing_during_direct_setup is True

        async with sessions() as session:
            owned = await session.get(RunRecord, "owned-run")
            expired = await session.get(RunRecord, "expired-owner-run")
            other = await session.get(RunRecord, "other-worker-run")
            queued = await session.get(RunRecord, "queued-run")
            assert main._as_utc(owned.execution_lease_expires_at) == (
                now + timedelta(seconds=RUN_EXECUTION_LEASE_SECONDS)
            )
            assert main._as_utc(expired.execution_lease_expires_at) == (
                now - timedelta(seconds=10)
            )
            assert main._as_utc(other.execution_lease_expires_at) == (
                now + timedelta(seconds=30)
            )
            assert queued.status == "queued"
            assert queued.execution_lease_expires_at is None

        await engine.dispose()

    asyncio.run(scenario())


def test_lease_recovery_does_not_claim_unleased_or_non_running_records():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add_all([
                _run(
                    "paused-run",
                    status="waiting_for_connection",
                    token=None,
                    expires_at=now - timedelta(seconds=5),
                ),
                _run(
                    "queued-run",
                    status="queued",
                    token=None,
                    expires_at=now - timedelta(seconds=5),
                ),
            ])
            await session.commit()

        recovered = await main.recover_expired_running_runs(sessions, now=now)
        assert recovered == []
        async with sessions() as session:
            paused = await session.get(RunRecord, "paused-run")
            queued = await session.get(RunRecord, "queued-run")
            assert paused.status == "waiting_for_connection"
            assert queued.status == "queued"

        await engine.dispose()

    asyncio.run(scenario())



def test_stale_worker_cannot_overwrite_reaper_action_outcome():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run(
                "reaped-result-run",
                status="failed",
                token=None,
                expires_at=None,
            ))
            session.add(AgentToolAction(
                id="reaped-unknown-action",
                run_id="reaped-result-run",
                agent_id="agent-a",
                agent_name="Research agent",
                integration_id="remote-service",
                integration_name="Remote service",
                tool_name="create_record",
                operation_id="createRecord",
                http_method="POST",
                path="/records",
                arguments={"name": "Example"},
                status="outcome_unknown",
                error=(
                    "The workflow worker lease expired while this action was in progress. "
                    "Inspect service state before retrying."
                ),
                completed_at=datetime.now(timezone.utc),
            ))
            await session.commit()

        async with sessions() as session:
            action = await session.get(AgentToolAction, "reaped-unknown-action")
            assert action is not None
            # Simulate a stale request coroutine returning after the reaper
            # committed outcome_unknown. Its ORM object must not overwrite it.
            action.status = "executed"
            action.result = '{"success": true}'
            with pytest.raises(RunExecutionLeaseLost, match="no longer owns"):
                await _persist_external_action_result(
                    session,
                    "reaped-result-run",
                    "expired-worker-token",
                )
            await session.rollback()

        async with sessions() as session:
            persisted = await session.get(
                AgentToolAction, "reaped-unknown-action"
            )
            run = await session.get(RunRecord, "reaped-result-run")
            assert persisted is not None
            assert persisted.status == "outcome_unknown"
            assert "lease expired" in persisted.error.lower()
            assert persisted.result is None
            assert run is not None
            assert run.status == "failed"

        await engine.dispose()

    asyncio.run(scenario())


def test_revoked_lease_fences_stale_worker_from_continuing():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(
                _run(
                    "revoked-run",
                    status="failed",
                    token=None,
                    expires_at=None,
                )
            )
            session.add_all([
                _run(
                    "owned-run",
                    status="running",
                    token="current-worker",
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
                ),
                _run(
                    "expired-but-not-reaped-run",
                    status="running",
                    token="expired-worker-token",
                    expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
                ),
            ])
            await session.commit()

        async with sessions() as session:
            await _assert_run_execution_lease(
                session,
                "owned-run",
                "current-worker",
                lock=True,
            )
            with pytest.raises(RunExecutionLeaseLost, match="no longer owns"):
                await _assert_run_execution_lease(
                    session,
                    "revoked-run",
                    "old-worker",
                    lock=True,
                )
            with pytest.raises(RunExecutionLeaseLost, match="unexpired"):
                await _assert_run_execution_lease(
                    session,
                    "expired-but-not-reaped-run",
                    "expired-worker-token",
                    lock=True,
                )

        await engine.dispose()

    asyncio.run(scenario())



def test_stale_worker_terminal_cleanup_cannot_overwrite_reaper_decision():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            stale = _run(
                "reaped-run",
                status="failed",
                token=None,
                expires_at=None,
            )
            stale.result = "Worker lease expired; checkpoint retained."
            session.add(stale)
            await session.commit()

        async with sessions() as session:
            await AgentOrchestrator._mark_run_terminal(
                session,
                "reaped-run",
                "cancelled",
                expected_lease_token="old-worker-token",
            )

        async with sessions() as session:
            persisted = await session.get(RunRecord, "reaped-run")
            assert persisted.status == "failed"
            assert persisted.result == "Worker lease expired; checkpoint retained."
            assert persisted.execution_lease_token is None

        await engine.dispose()

    asyncio.run(scenario())



def test_worker_failure_cleanup_only_finalizes_the_current_owner_or_unclaimed_queue(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([
                _run(
                    "claimed-run",
                    token="new-worker-token",
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
                ),
                _run(
                    "unclaimed-run",
                    status="queued",
                    token=None,
                    expires_at=None,
                ),
                AgentToolAction(
                    id="failed-worker-in-flight-action",
                    run_id="claimed-run",
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="external-api",
                    integration_name="External API",
                    tool_name="create_record",
                    operation_id="createRecord",
                    http_method="POST",
                    path="/records",
                    arguments={"name": "Possibly created"},
                    status="started",
                ),
            ])
            await session.commit()

        monkeypatch.setattr(main, "SessionLocal", sessions)
        await main._fail_owned_run(
            "claimed-run",
            "stale-worker-token",
            "late failure from a previous worker",
        )
        async with sessions() as session:
            still_owned = await session.get(RunRecord, "claimed-run")
            assert still_owned.status == "running"
            assert still_owned.execution_lease_token == "new-worker-token"

        await main._fail_owned_run(
            "claimed-run",
            "new-worker-token",
            "current worker failed",
        )
        await main._fail_owned_run(
            "unclaimed-run",
            "new-queue-worker",
            "worker failed before claim",
            allow_queued=True,
        )

        async with sessions() as session:
            claimed = await session.get(RunRecord, "claimed-run")
            unclaimed = await session.get(RunRecord, "unclaimed-run")
            action = await session.get(
                AgentToolAction, "failed-worker-in-flight-action"
            )
            assert claimed.status == "failed"
            assert "current worker failed" in claimed.result
            assert claimed.execution_lease_token is None
            assert action.status == "outcome_unknown"
            assert "inspect service state before retrying" in action.error.lower()
            assert unclaimed.status == "failed"
            assert unclaimed.execution_state == _checkpoint()

        await engine.dispose()

    asyncio.run(scenario())



def test_terminal_worker_cleanup_marks_in_flight_connector_actions_unknown():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run(
                "stopped-run",
                token="stopped-worker",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
            ))
            session.add(AgentToolAction(
                id="stopped-in-flight-action",
                run_id="stopped-run",
                agent_id="agent-a",
                agent_name="Research agent",
                integration_id="external-api",
                integration_name="External API",
                tool_name="create_record",
                operation_id="createRecord",
                http_method="POST",
                path="/records",
                arguments={"name": "Possibly created"},
                status="started",
            ))
            await session.commit()

        async with sessions() as session:
            await AgentOrchestrator._mark_run_terminal(
                session,
                "stopped-run",
                "cancelled",
                expected_lease_token="stopped-worker",
            )

        async with sessions() as session:
            run = await session.get(RunRecord, "stopped-run")
            action = await session.get(
                AgentToolAction, "stopped-in-flight-action"
            )
            assert run.status == "cancelled"
            assert run.execution_lease_token is None
            assert action.status == "outcome_unknown"
            assert "inspect service state before retrying" in action.error.lower()
            assert main._as_utc(action.completed_at) <= datetime.now(timezone.utc)

        await engine.dispose()

    asyncio.run(scenario())



def test_external_action_start_fences_completed_and_unknown_durable_actions():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime.now(timezone.utc)
        fingerprints = {
            "executed-run": ("executed", '{"id": "remote-123"}'),
            "unknown-run": ("outcome_unknown", None),
        }
        async with sessions() as session:
            for run_id in fingerprints:
                session.add(_run(
                    run_id,
                    token="current-worker",
                    expires_at=now + timedelta(minutes=2),
                ))
            for run_id, (status, result) in fingerprints.items():
                session.add(AgentToolAction(
                    id=f"{run_id}-prior-action",
                    run_id=run_id,
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="remote-service",
                    integration_name="Remote service",
                    tool_name="create_record",
                    operation_id="createRecord",
                    http_method="POST",
                    path="/records",
                    arguments={"name": "Example"},
                    invocation_fingerprint=f"{run_id}-fingerprint",
                    status=status,
                    result=result,
                ))
            await session.commit()

        for run_id, (status, result) in fingerprints.items():
            async with sessions() as session:
                candidate = AgentToolAction(
                    id=f"{run_id}-duplicate-action",
                    run_id=run_id,
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="remote-service",
                    integration_name="Remote service",
                    tool_name="create_record",
                    operation_id="createRecord",
                    http_method="POST",
                    path="/records",
                    arguments={"name": "Example"},
                    status="started",
                )
                session.add(candidate)
                with pytest.raises(DuplicateToolCall) as duplicate:
                    await _persist_external_action_start(
                        session,
                        run_id,
                        "current-worker",
                        candidate,
                        f"{run_id}-fingerprint",
                    )
                assert duplicate.value.previous_status == status
                if result:
                    assert duplicate.value.previous_result == result
                else:
                    assert '"status": "outcome_unknown"' in duplicate.value.previous_result
                    assert "inspect the target service" in duplicate.value.previous_result.lower()
                assert candidate not in session.sync_session
                await session.commit()

        async with sessions() as session:
            actions = list((await session.scalars(
                select(AgentToolAction).order_by(AgentToolAction.id)
            )).all())
            assert len(actions) == 2
            assert {action.status for action in actions} == {"executed", "outcome_unknown"}
        await engine.dispose()

    asyncio.run(scenario())


def test_external_action_start_releases_fingerprint_for_safe_auth_and_pre_dispatch_retries():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime.now(timezone.utc)
        async with sessions() as session:
            session.add(_run(
                "safe-retry-run",
                token="current-worker",
                expires_at=now + timedelta(minutes=2),
            ))
            session.add_all([
                AgentToolAction(
                    id="auth-paused-action",
                    run_id="safe-retry-run",
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="remote-service",
                    integration_name="Remote service",
                    tool_name="create_record",
                    operation_id="createRecord",
                    http_method="POST",
                    path="/records",
                    arguments={"name": "After auth"},
                    invocation_fingerprint="auth-fingerprint",
                    status="waiting_for_auth",
                ),
                AgentToolAction(
                    id="pre-dispatch-action",
                    run_id="safe-retry-run",
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="remote-service",
                    integration_name="Remote service",
                    tool_name="update_record",
                    operation_id="updateRecord",
                    http_method="PATCH",
                    path="/records/1",
                    arguments={"name": "Safe retry"},
                    invocation_fingerprint="dispatch-fingerprint",
                    status="not_dispatched",
                ),
            ])
            await session.commit()

        async with sessions() as session:
            for action_id, tool_name, fingerprint in [
                ("auth-retry-action", "create_record", "auth-fingerprint"),
                ("dispatch-retry-action", "update_record", "dispatch-fingerprint"),
            ]:
                action = AgentToolAction(
                    id=action_id,
                    run_id="safe-retry-run",
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="remote-service",
                    integration_name="Remote service",
                    tool_name=tool_name,
                    operation_id=tool_name,
                    http_method="POST",
                    path="/records",
                    arguments={"retry": True},
                    status="started",
                )
                session.add(action)
                await _persist_external_action_start(
                    session,
                    "safe-retry-run",
                    "current-worker",
                    action,
                    fingerprint,
                )

        async with sessions() as session:
            auth_prior = await session.get(AgentToolAction, "auth-paused-action")
            dispatch_prior = await session.get(AgentToolAction, "pre-dispatch-action")
            auth_retry = await session.get(AgentToolAction, "auth-retry-action")
            dispatch_retry = await session.get(AgentToolAction, "dispatch-retry-action")
            assert auth_prior.invocation_fingerprint is None
            assert dispatch_prior.invocation_fingerprint is None
            assert auth_retry.invocation_fingerprint == "auth-fingerprint"
            assert dispatch_retry.invocation_fingerprint == "dispatch-fingerprint"
            assert auth_retry.status == "started"
            assert dispatch_retry.status == "started"
        await engine.dispose()

    asyncio.run(scenario())



def test_read_only_external_actions_remain_repeatable_and_lease_fenced():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run(
                "repeatable-read-run",
                token="current-worker",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
            ))
            await session.commit()

        async with sessions() as session:
            for index in range(2):
                action = AgentToolAction(
                    id=f"read-action-{index}",
                    run_id="repeatable-read-run",
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="remote-service",
                    integration_name="Remote service",
                    tool_name="list_records",
                    operation_id="listRecords",
                    http_method="GET",
                    path="/records",
                    arguments={"status": "active"},
                    status="started",
                )
                session.add(action)
                await _persist_external_action_start(
                    session,
                    "repeatable-read-run",
                    "current-worker",
                    action,
                    None,
                )

        async with sessions() as session:
            actions = list((await session.scalars(
                select(AgentToolAction)
                .where(AgentToolAction.run_id == "repeatable-read-run")
                .order_by(AgentToolAction.id)
            )).all())
            assert len(actions) == 2
            assert all(action.status == "started" for action in actions)
            assert all(action.invocation_fingerprint is None for action in actions)
        await engine.dispose()

    asyncio.run(scenario())



def test_external_action_fingerprint_includes_connector_and_operation_identity():
    shared_arguments = {"name": "same payload"}
    service_a = AgentToolAction(
        id="service-a-action",
        run_id="scoped-fingerprint-run",
        agent_id="agent-a",
        agent_name="Research agent",
        integration_id="integration-service-a",
        integration_name="Service A",
        tool_name="create_record",
        operation_id="createRecord",
        http_method="POST",
        path="/records",
        arguments=shared_arguments,
        status="started",
    )
    service_b = AgentToolAction(
        id="service-b-action",
        run_id="scoped-fingerprint-run",
        agent_id="agent-a",
        agent_name="Research agent",
        integration_id="integration-service-b",
        integration_name="Service B",
        tool_name="create_record",
        operation_id="createRecord",
        http_method="POST",
        path="/records",
        arguments=shared_arguments,
        status="started",
    )

    fingerprint_a = _external_action_fingerprint(
        service_a, "create_record", shared_arguments
    )
    fingerprint_b = _external_action_fingerprint(
        service_b, "create_record", shared_arguments
    )
    assert fingerprint_a != fingerprint_b
    assert fingerprint_a == _external_action_fingerprint(
        service_a, "create_record", shared_arguments
    )


def test_startup_awaits_waiting_run_recovery_before_serving(monkeypatch):
    async def scenario():
        order = []

        class SettingsStub:
            app_env = "production"

            @staticmethod
            def validate_production():
                order.append("validated")

        class EngineStub:
            @staticmethod
            async def dispose():
                order.append("disposed")

        async def seed_providers():
            order.append("seeded")

        async def recover_expired_runs():
            order.append("expired-runs-recovered")

        async def recover_waiting_runs():
            await asyncio.sleep(0.01)
            order.append("waiting-runs-recovered")

        async def recover_queued_runs():
            order.append("queued-runs-recovered")

        async def scheduler_loop():
            await asyncio.Event().wait()

        monkeypatch.setattr(main, "settings", SettingsStub())
        monkeypatch.setattr(main, "engine", EngineStub())
        monkeypatch.setattr(main, "seed_providers", seed_providers)
        monkeypatch.setattr(main, "recover_expired_running_runs", recover_expired_runs)
        monkeypatch.setattr(main, "resume_ready_waiting_runs", recover_waiting_runs)
        monkeypatch.setattr(main, "resume_queued_runs", recover_queued_runs)
        monkeypatch.setattr(main, "_autonomy_scheduler_loop", scheduler_loop)
        monkeypatch.setattr(main, "_autonomy_scheduler_task", None)

        async with main.lifespan(None):
            assert order == [
                "validated",
                "seeded",
                "expired-runs-recovered",
                "waiting-runs-recovered",
                "queued-runs-recovered",
            ]

        assert order[-1] == "disposed"

    asyncio.run(scenario())


def test_shutdown_drains_managed_run_tasks_before_disposing_engine(monkeypatch):
    async def scenario():
        order = []

        class SettingsStub:
            app_env = "production"

            @staticmethod
            def validate_production():
                order.append("validated")

        class EngineStub:
            @staticmethod
            async def dispose():
                assert "queued-worker-cancelled" in order
                assert "paused-worker-cancelled" in order
                order.append("engine-disposed")

        async def idle_worker(name):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                order.append(f"{name}-cancelled")
                raise

        async def no_op():
            return None

        async def scheduler_loop():
            await asyncio.Event().wait()

        queued_registry = {}
        paused_registry = {}
        monkeypatch.setattr(main, "settings", SettingsStub())
        monkeypatch.setattr(main, "engine", EngineStub())
        monkeypatch.setattr(main, "seed_providers", no_op)
        monkeypatch.setattr(main, "recover_expired_running_runs", no_op)
        monkeypatch.setattr(main, "resume_ready_waiting_runs", no_op)
        monkeypatch.setattr(main, "resume_queued_runs", no_op)
        monkeypatch.setattr(main, "_autonomy_scheduler_loop", scheduler_loop)
        monkeypatch.setattr(main, "_autonomy_scheduler_task", None)
        monkeypatch.setattr(main, "_queued_run_tasks", queued_registry)
        monkeypatch.setattr(main, "_paused_run_resume_tasks", paused_registry)

        queued = asyncio.create_task(idle_worker("queued-worker"))
        paused = asyncio.create_task(idle_worker("paused-worker"))
        queued_registry["queued-run"] = queued
        paused_registry["paused-run"] = paused

        async with main.lifespan(None):
            await asyncio.sleep(0)
            assert not queued.done()
            assert not paused.done()

        assert queued.cancelled()
        assert paused.cancelled()
        assert order[-1] == "engine-disposed"
        assert queued_registry == {}
        assert paused_registry == {}

    asyncio.run(scenario())



def _resumable_checkpoint():
    checkpoint = _checkpoint()
    checkpoint["completed_agent_ids"] = []
    checkpoint["outputs"] = {}
    checkpoint["handoffs"] = {}
    checkpoint["current_agent_id"] = "agent-a"
    checkpoint["current_agent_state"] = {
        "actual_prompt": "Review the service operating status.",
        "task_plan": "1. Inspect the saved service status. 2. Verify the evidence. 3. Report findings.",
        "tool_history": [
            {"role": "assistant", "content": "Continue from the last confirmed tool result."}
        ],
        "pending_tool_calls": [],
        "pending_tool_calls_counted": 0,
    }
    return checkpoint


def _resume_agent():
    return Agent(
        id="agent-a",
        name="Research agent",
        role="Research",
        query="Review the service operating status.",
        model="stub/test-model",
        system_prompt="Review service status.",
        web_research_enabled=False,
        max_research_searches=1,
        research_instructions="",
    )


def test_explicit_resume_queues_only_a_valid_lease_expired_checkpoint(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        checkpoint = _resumable_checkpoint()
        interrupted = _run(
            "manually-resumed-run",
            status="failed",
            token=None,
            expires_at=None,
        )
        interrupted.execution_state = checkpoint
        interrupted.result = (
            "The workflow worker lease expired. Execution was stopped without "
            "automatic replay; the checkpoint was retained."
        )
        async with sessions() as session:
            session.add_all([_resume_agent(), interrupted])
            await session.commit()

        queued = []
        monkeypatch.setattr(
            main,
            "schedule_queued_run",
            lambda run_id, payload: queued.append((run_id, payload)),
        )
        async with sessions() as session:
            resumed = await main.resume_interrupted_run(
                "manually-resumed-run",
                session,
            )

        assert resumed.status == "queued"
        assert resumed.result is None
        assert resumed.execution_state == checkpoint
        assert resumed.execution_lease_token is None
        assert resumed.execution_lease_expires_at is None
        assert len(queued) == 1
        assert queued[0][0] == "manually-resumed-run"
        assert queued[0][1].agent_ids == ["agent-a"]

        async with sessions() as session:
            persisted = await session.get(RunRecord, "manually-resumed-run")
            assert persisted is not None
            assert persisted.status == "queued"
            assert persisted.execution_state == checkpoint

        await engine.dispose()

    asyncio.run(scenario())


def test_expired_run_resume_refuses_uncertain_actions_and_preserves_failure(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        interrupted = _run(
            "uncertain-resume-run",
            status="failed",
            token=None,
            expires_at=None,
        )
        interrupted.execution_state = _resumable_checkpoint()
        interrupted.result = "The workflow worker lease expired; checkpoint retained."
        async with sessions() as session:
            session.add_all([
                _resume_agent(),
                interrupted,
                AgentToolAction(
                    id="unknown-resume-action",
                    run_id="uncertain-resume-run",
                    agent_id="agent-a",
                    agent_name="Research agent",
                    integration_id="external-service",
                    integration_name="External service",
                    tool_name="create_record",
                    operation_id="createRecord",
                    http_method="POST",
                    path="/records",
                    arguments={"name": "Possibly created"},
                    status="outcome_unknown",
                    error="The external service outcome is unknown.",
                ),
            ])
            await session.commit()

        queued = []
        monkeypatch.setattr(
            main,
            "schedule_queued_run",
            lambda run_id, payload: queued.append(run_id),
        )
        async with sessions() as session:
            with pytest.raises(HTTPException) as error:
                await main.resume_interrupted_run(
                    "uncertain-resume-run",
                    session,
                )
            assert error.value.status_code == 409
            assert "outcome-unknown" in error.value.detail

        async with sessions() as session:
            persisted = await session.get(RunRecord, "uncertain-resume-run")
            action = await session.get(AgentToolAction, "unknown-resume-action")
            assert persisted is not None and persisted.status == "failed"
            assert action is not None and action.status == "outcome_unknown"
        assert queued == []

        await engine.dispose()

    asyncio.run(scenario())


def test_expired_run_resume_rejects_non_recovery_failures(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        failed = _run(
            "ordinary-failed-run",
            status="failed",
            token=None,
            expires_at=None,
        )
        failed.result = "A model provider rejected the request."
        async with sessions() as session:
            session.add_all([_resume_agent(), failed])
            await session.commit()

        queued = []
        monkeypatch.setattr(
            main,
            "schedule_queued_run",
            lambda run_id, payload: queued.append(run_id),
        )
        async with sessions() as session:
            with pytest.raises(HTTPException) as error:
                await main.resume_interrupted_run("ordinary-failed-run", session)
            assert error.value.status_code == 409

        async with sessions() as session:
            persisted = await session.get(RunRecord, "ordinary-failed-run")
            assert persisted is not None and persisted.status == "failed"
        assert queued == []

        await engine.dispose()

    asyncio.run(scenario())



@pytest.mark.parametrize(
    "corrupt",
    [
        "unsupported_checkpoint_version",
        "missing_checkpoint_version",
        "unknown_completed_agent",
        "duplicate_completed_agent",
        "unknown_current_agent",
        "completed_current_agent",
        "foreign_output",
        "malformed_tool_history",
        "invalid_pending_counter",
    ],
)
def test_expired_run_resume_rejects_inconsistent_checkpoint_state(corrupt, monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        checkpoint = _resumable_checkpoint()
        if corrupt == "unsupported_checkpoint_version":
            checkpoint["version"] = 2
        elif corrupt == "missing_checkpoint_version":
            checkpoint.pop("version")
        elif corrupt == "unknown_completed_agent":
            checkpoint["completed_agent_ids"] = ["agent-outside-workflow"]
        elif corrupt == "duplicate_completed_agent":
            checkpoint["completed_agent_ids"] = ["agent-a", "agent-a"]
        elif corrupt == "unknown_current_agent":
            checkpoint["current_agent_id"] = "agent-outside-workflow"
        elif corrupt == "completed_current_agent":
            checkpoint["completed_agent_ids"] = ["agent-a"]
        elif corrupt == "foreign_output":
            checkpoint["outputs"] = {"agent-outside-workflow": "stale output"}
        elif corrupt == "malformed_tool_history":
            checkpoint["current_agent_state"]["tool_history"] = ["not a message object"]
        elif corrupt == "invalid_pending_counter":
            checkpoint["current_agent_state"]["pending_tool_calls_counted"] = 1

        interrupted = _run(
            "inconsistent-resume-run",
            status="failed",
            token=None,
            expires_at=None,
        )
        interrupted.execution_state = checkpoint
        interrupted.result = "The workflow worker lease expired; checkpoint retained."
        async with sessions() as session:
            session.add_all([_resume_agent(), interrupted])
            await session.commit()

        queued = []
        monkeypatch.setattr(
            main,
            "schedule_queued_run",
            lambda run_id, payload: queued.append(run_id),
        )
        async with sessions() as session:
            with pytest.raises(HTTPException) as error:
                await main.resume_interrupted_run("inconsistent-resume-run", session)
            assert error.value.status_code == 409

        async with sessions() as session:
            persisted = await session.get(RunRecord, "inconsistent-resume-run")
            assert persisted is not None and persisted.status == "failed"
        assert queued == []
        await engine.dispose()

    asyncio.run(scenario())
