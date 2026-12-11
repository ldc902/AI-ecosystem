import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Base, RunRecord
from app.run_queue import (
    claim_next_run,
    fail_exhausted_runs,
    release_run_lease,
    renew_run_lease,
    retry_or_fail_owned_run,
    run_lease_is_live,
)


def _sessions():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _queued_run(run_id="queued-1", max_attempts=3):
    return RunRecord(
        id=run_id,
        prompt="Run a workflow",
        strategy="workflow",
        status="queued",
        execution_state={
            "version": 1,
            "request": {"agent_ids": ["agent-1"], "connections": []},
            "completed_agent_ids": [],
        },
        execution_max_attempts=max_attempts,
    )


def test_claim_is_exclusive_renewable_and_releasable():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(_queued_run())
            await session.commit()

        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        async with sessions() as session:
            first = await claim_next_run(session, "worker-a", now=now, lease_seconds=60)
            assert first is not None
            assert first.attempt == 1
            assert first.max_attempts == 3

        async with sessions() as session:
            assert await claim_next_run(session, "worker-b", now=now) is None
            assert await run_lease_is_live(session, first.run_id, first.token, now=now)

        async with sessions() as session:
            assert await renew_run_lease(
                session, first.run_id, first.token,
                now=now + timedelta(seconds=10), lease_seconds=60,
            )

        async with sessions() as session:
            assert await release_run_lease(session, first.run_id, first.token, now=now + timedelta(seconds=11))
            assert not await run_lease_is_live(session, first.run_id, first.token, now=now)

        async with sessions() as session:
            run = await session.get(RunRecord, "queued-1")
            assert run.status == "running"
            assert run.execution_lease_token is None
            assert run.execution_attempts == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_expired_lease_is_reclaimed_and_old_token_is_fenced():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(_queued_run())
            await session.commit()

        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        async with sessions() as session:
            first = await claim_next_run(session, "worker-a", now=now, lease_seconds=10)
        async with sessions() as session:
            assert await run_lease_is_live(
                session, first.run_id, first.token, now=now + timedelta(seconds=5)
            ) is True
        async with sessions() as session:
            second = await claim_next_run(
                session, "worker-b", now=now + timedelta(seconds=11), lease_seconds=30
            )
            assert second is not None
            assert second.attempt == 2
            assert second.token != first.token
        async with sessions() as session:
            assert not await run_lease_is_live(
                session, first.run_id, first.token, now=now + timedelta(seconds=12)
            )
            assert await run_lease_is_live(
                session, second.run_id, second.token, now=now + timedelta(seconds=12)
            )
        await engine.dispose()

    asyncio.run(scenario())


def test_retry_preserves_checkpoint_then_exhaustion_fails_closed():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(_queued_run(max_attempts=2))
            await session.commit()

        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        async with sessions() as session:
            first = await claim_next_run(session, "worker-a", now=now)
        async with sessions() as session:
            run = await session.get(RunRecord, first.run_id)
            run.status = "failed"
            await session.commit()
            outcome = await retry_or_fail_owned_run(
                session, first.run_id, first.token, "temporary provider failure", now=now
            )
            assert outcome == "queued"
            run = await session.get(RunRecord, first.run_id)
            assert run.status == "queued"
            assert run.execution_state["request"]["agent_ids"] == ["agent-1"]
            assert run.execution_next_attempt_at == now + timedelta(seconds=1)

        async with sessions() as session:
            second = await claim_next_run(
                session, "worker-b", now=now + timedelta(seconds=2)
            )
            assert second is not None
            assert second.attempt == 2
            run = await session.get(RunRecord, second.run_id)
            run.status = "failed"
            await session.commit()
            outcome = await retry_or_fail_owned_run(
                session, second.run_id, second.token, "attempt budget exhausted",
                now=now + timedelta(seconds=2),
            )
            assert outcome == "failed"

        async with sessions() as session:
            run = await session.get(RunRecord, "queued-1")
            assert run.status == "failed"
            assert run.execution_state is None
            assert run.execution_last_error == "attempt budget exhausted"
            assert run.execution_attempts == 2

        await engine.dispose()

    asyncio.run(scenario())


def test_exhausted_abandoned_runs_are_terminalized():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            run = _queued_run(max_attempts=1)
            run.execution_attempts = 1
            session.add(run)
            await session.commit()
            count = await fail_exhausted_runs(
                session, now=datetime(2026, 12, 11, tzinfo=timezone.utc)
            )
            assert count == 1
            refreshed = await session.get(RunRecord, run.id)
            assert refreshed.status == "failed"
            assert refreshed.execution_state is None

        await engine.dispose()

    asyncio.run(scenario())

def test_running_row_without_a_lease_is_not_stolen_from_inline_or_auth_resume_execution():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(RunRecord(
                id="inline-run",
                prompt="Running outside durable worker queue",
                strategy="workflow",
                status="running",
                execution_state={"request": {"agent_ids": ["agent-1"], "connections": []}},
            ))
            await session.commit()
            lease = await claim_next_run(
                session, "worker-a",
                now=datetime(2026, 12, 11, tzinfo=timezone.utc),
            )
            assert lease is None
        await engine.dispose()

    asyncio.run(scenario())


def test_failed_in_progress_agent_checkpoint_is_not_automatically_retried():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        run = _queued_run(max_attempts=4)
        run.execution_state["current_agent_id"] = "agent-1"
        async with sessions() as session:
            session.add(run)
            await session.commit()
            now = datetime(2026, 12, 11, tzinfo=timezone.utc)
            lease = await claim_next_run(session, "worker-a", now=now)

        async with sessions() as session:
            failed = await session.get(RunRecord, run.id)
            failed.status = "failed"
            await session.commit()
            outcome = await retry_or_fail_owned_run(
                session, run.id, lease.token,
                "worker stopped while agent was executing", now=now,
            )
            assert outcome == "failed"
            failed = await session.get(RunRecord, run.id)
            assert failed.status == "failed"
            assert failed.execution_state is None
            assert "worker stopped while agent" in failed.execution_last_error

        await engine.dispose()

    asyncio.run(scenario())
