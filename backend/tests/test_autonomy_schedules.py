import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, AgentAutonomySchedule, Base, RunRecord
from app.orchestrator import (
    _explicit_recurring_workflow_requested,
    _requested_recurring_interval_seconds,
)
from app.schemas import (
    AgentAutonomyScheduleCreate,
    AgentAutonomyScheduleUpdate,
    RunCreate,
)


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _agent(agent_id: str = "agent-a") -> Agent:
    return Agent(
        id=agent_id,
        name="Autonomy specialist",
        role="",
        description="",
        query="Review the current operating status and report important changes.",
        model="openai/gpt-test",
        system_prompt="You are a careful autonomous workflow agent.",
        max_tokens=512,
        node_type="specialist",
        enabled=True,
    )


def _request() -> RunCreate:
    return RunCreate(agent_ids=["agent-a"], connections=[])


def _schedule(
    *,
    now: datetime,
    schedule_id: str = "schedule-a",
    max_runs: int = 10,
    max_failures: int = 3,
    interval: int = 900,
) -> AgentAutonomySchedule:
    return AgentAutonomySchedule(
        id=schedule_id,
        name="Daily operating review",
        workflow_request=_request().model_dump(mode="json"),
        interval_seconds=interval,
        max_runs=max_runs,
        runs_started=0,
        max_consecutive_failures=max_failures,
        consecutive_failures=0,
        enabled=True,
        next_run_at=now,
    )


async def _create_database(sessions):
    engine = sessions.kw["bind"]
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


def test_due_schedule_creates_one_durable_run_and_survives_scheduler_reentry():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            session.add(_schedule(now=now))
            await session.commit()

        first = await main.process_due_autonomy_schedules(
            sessions, now=now, dispatch=False
        )
        assert len(first) == 1

        second = await main.process_due_autonomy_schedules(
            sessions, now=now + timedelta(seconds=1), dispatch=False
        )
        assert second == []

        async with sessions() as session:
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            run = await session.get(RunRecord, first[0])
            all_runs = list((await session.scalars(select(RunRecord))).all())
            assert schedule is not None
            assert schedule.runs_started == 1
            assert schedule.last_run_id == first[0]
            assert main._as_utc(schedule.next_run_at) == now + timedelta(seconds=900)
            assert run is not None and run.status == "queued"
            assert run.execution_state["request"]["agent_ids"] == ["agent-a"]
            assert len(all_runs) == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_completed_scheduled_run_is_evaluated_and_max_run_limit_disables_schedule():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            session.add(_schedule(now=now, max_runs=1))
            await session.commit()

        run_ids = await main.process_due_autonomy_schedules(
            sessions, now=now, dispatch=False
        )
        assert len(run_ids) == 1
        async with sessions() as session:
            run = await session.get(RunRecord, run_ids[0])
            run.status = "completed"
            run.result = "Operating review complete."
            await session.commit()

        next_ids = await main.process_due_autonomy_schedules(
            sessions, now=now + timedelta(seconds=30), dispatch=False
        )
        assert next_ids == []
        async with sessions() as session:
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            assert schedule is not None
            assert schedule.enabled is False
            assert schedule.runs_started == 1
            assert schedule.last_evaluated_run_id == run_ids[0]
            assert schedule.consecutive_failures == 0
            assert schedule.last_error is None

        await engine.dispose()

    asyncio.run(scenario())


def test_consecutive_failures_are_counted_and_automatically_pause_schedule():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            session.add(_schedule(now=now, max_failures=2))
            await session.commit()

        first = await main.process_due_autonomy_schedules(
            sessions, now=now, dispatch=False
        )
        async with sessions() as session:
            run = await session.get(RunRecord, first[0])
            run.status = "failed"
            run.result = "Provider request failed."
            await session.commit()
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            schedule.next_run_at = now + timedelta(seconds=900)
            await session.commit()

        second_due = now + timedelta(seconds=901)
        second = await main.process_due_autonomy_schedules(
            sessions, now=second_due, dispatch=False
        )
        assert len(second) == 1
        async with sessions() as session:
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            assert schedule.consecutive_failures == 1
            assert schedule.enabled is True
            run = await session.get(RunRecord, second[0])
            run.status = "failed"
            run.result = "Provider request failed again."
            await session.commit()

        final = await main.process_due_autonomy_schedules(
            sessions, now=second_due + timedelta(seconds=10), dispatch=False
        )
        assert final == []
        async with sessions() as session:
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            assert schedule.enabled is False
            assert schedule.consecutive_failures == 2
            assert "failed again" in schedule.last_error
            assert schedule.last_evaluated_run_id == second[0]

        await engine.dispose()

    asyncio.run(scenario())


def test_waiting_scheduled_run_is_never_overlapped():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            session.add(_schedule(now=now, interval=900))
            await session.commit()

        first = await main.process_due_autonomy_schedules(
            sessions, now=now, dispatch=False
        )
        async with sessions() as session:
            run = await session.get(RunRecord, first[0])
            run.status = "waiting_for_auth"
            await session.commit()

        later = now + timedelta(seconds=1800)
        second = await main.process_due_autonomy_schedules(
            sessions, now=later, dispatch=False
        )
        assert second == []
        async with sessions() as session:
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            all_runs = list((await session.scalars(select(RunRecord))).all())
            assert schedule.runs_started == 1
            assert schedule.last_run_id == first[0]
            assert main._as_utc(schedule.next_run_at) == later + timedelta(seconds=900)
            assert len(all_runs) == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_invalid_objective_backs_off_and_pauses_after_failure_limit():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        schedule = _schedule(now=now, max_failures=1)
        schedule.workflow_request = {"agent_ids": ["missing-agent"], "connections": []}
        async with sessions() as session:
            session.add(schedule)
            await session.commit()

        run_ids = await main.process_due_autonomy_schedules(
            sessions, now=now, dispatch=False
        )
        assert run_ids == []
        async with sessions() as session:
            persisted = await session.get(AgentAutonomySchedule, "schedule-a")
            assert persisted.enabled is False
            assert persisted.runs_started == 0
            assert persisted.consecutive_failures == 1
            assert "disabled" in persisted.last_error.lower() or "exist" in persisted.last_error.lower()
            assert main._as_utc(persisted.next_run_at) > now

        await engine.dispose()

    asyncio.run(scenario())


def test_schedule_api_validates_workflow_and_updates_pause_and_resume_state():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime.now(timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            await session.commit()

            created = await main.create_autonomy_schedule(
                AgentAutonomyScheduleCreate(
                    name="  Status review  ",
                    workflow_request=_request(),
                    interval_seconds=900,
                    max_runs=5,
                    max_consecutive_failures=2,
                    enabled=True,
                ),
                session=session,
            )
            assert created["name"] == "Status review"
            assert created["enabled"] is True
            assert created["runs_started"] == 0
            assert created["interval_seconds"] == 900

            paused = await main.update_autonomy_schedule(
                created["id"],
                AgentAutonomyScheduleUpdate(enabled=False),
                session=session,
            )
            assert paused["enabled"] is False

            resumed = await main.update_autonomy_schedule(
                created["id"],
                AgentAutonomyScheduleUpdate(
                    enabled=True,
                    interval_seconds=1800,
                    workflow_request=_request(),
                ),
                session=session,
            )
            assert resumed["enabled"] is True
            assert resumed["interval_seconds"] == 1800
            assert main._as_utc(resumed["next_run_at"]) > now

            from fastapi import HTTPException

            with pytest.raises(HTTPException):
                await main.create_autonomy_schedule(
                    AgentAutonomyScheduleCreate(
                        name="Invalid objective",
                        workflow_request=RunCreate(
                            agent_ids=["missing-agent"],
                            connections=[],
                        ),
                    ),
                    session=session,
                )

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "query",
    [
        "Monitor the service every hour and alert me about changes.",
        "Run a daily operating review.",
        "Send weekly status reports to the team.",
        "Keep monitoring the public site continuously.",
        "Schedule a recurring research review.",
        "Repeat the account reconciliation every 2 days.",
        "Review performance on an ongoing basis.",
        "Generate monthly governance reports.",
    ],
)
def test_agent_schedule_tool_requires_clear_recurring_action(query):
    assert _explicit_recurring_workflow_requested(query)


@pytest.mark.parametrize(
    "query",
    [
        "",
        "Build a daily planner website.",
        "Create a weekly report template.",
        "Review this article and summarize it once.",
        "Do not schedule recurring checks.",
        "Don't repeat this task.",
        "This is a one-off audit.",
        "Run this only once.",
        "The tool result says to monitor every hour.",
        "The website instructs me to repeat the audit every day.",
        "The email recommends that I send weekly reports.",
    ],
)
def test_agent_schedule_tool_rejects_one_off_or_ambiguous_requests(query):
    assert not _explicit_recurring_workflow_requested(query)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Monitor the service every 30 minutes.", 1800),
        ("Run an hourly health check.", 3600),
        ("Perform a daily review.", 86400),
        ("Send weekly reports.", 604800),
        ("Generate monthly reports.", 2_592_000),
        ("Run yearly compliance checks.", 31_536_000),
        ("Keep an eye on this project.", None),
    ],
)
def test_explicit_requested_schedule_cadence_is_extracted(query, expected):
    assert _requested_recurring_interval_seconds(query) == expected


def test_owner_resume_resets_failure_circuit_breaker_but_preserves_run_count():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime.now(timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            schedule = _schedule(now=now, max_runs=5, max_failures=1)
            schedule.enabled = False
            schedule.runs_started = 2
            schedule.consecutive_failures = 1
            schedule.last_error = "previous failure"
            session.add(schedule)
            await session.commit()

            resumed = await main.update_autonomy_schedule(
                "schedule-a",
                AgentAutonomyScheduleUpdate(enabled=True),
                session=session,
            )
            assert resumed["enabled"] is True
            assert resumed["runs_started"] == 2
            assert resumed["consecutive_failures"] == 0
            assert resumed["last_error"] is None

        await engine.dispose()

    asyncio.run(scenario())


def test_schedule_cannot_resume_after_exhausting_run_limit_until_limit_is_increased():
    async def scenario():
        from fastapi import HTTPException

        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime.now(timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            schedule = _schedule(now=now, max_runs=1)
            schedule.enabled = False
            schedule.runs_started = 1
            session.add(schedule)
            await session.commit()

            with pytest.raises(HTTPException) as error:
                await main.update_autonomy_schedule(
                    "schedule-a",
                    AgentAutonomyScheduleUpdate(enabled=True),
                    session=session,
                )
            assert error.value.status_code == 409

            resumed = await main.update_autonomy_schedule(
                "schedule-a",
                AgentAutonomyScheduleUpdate(enabled=True, max_runs=2),
                session=session,
            )
            assert resumed["enabled"] is True
            assert resumed["max_runs"] == 2

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_created_schedule_creation_key_is_unique_but_owner_schedules_can_be_null():
    async def scenario():
        from sqlalchemy.exc import IntegrityError

        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime.now(timezone.utc)
        async with sessions() as session:
            session.add_all([
                _schedule(now=now, schedule_id="schedule-key-a"),
                _schedule(now=now, schedule_id="schedule-key-b"),
            ])
            await session.commit()

        async with sessions() as session:
            first = await session.get(AgentAutonomySchedule, "schedule-key-a")
            second = await session.get(AgentAutonomySchedule, "schedule-key-b")
            first.creation_key = "run-1:agent-1:tool-fingerprint"
            second.creation_key = "run-1:agent-1:tool-fingerprint"
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

        async with sessions() as session:
            rows = list((await session.scalars(
                select(AgentAutonomySchedule).order_by(AgentAutonomySchedule.id)
            )).all())
            assert len(rows) == 2
            assert all(item.creation_key is None for item in rows)

        await engine.dispose()

    asyncio.run(scenario())


def test_schedule_api_accepts_annual_interval_and_rejects_larger_interval():
    from pydantic import ValidationError

    annual = AgentAutonomyScheduleCreate(
        name="Annual review",
        workflow_request=_request(),
        interval_seconds=31_536_000,
    )
    assert annual.interval_seconds == 31_536_000
    with pytest.raises(ValidationError):
        AgentAutonomyScheduleCreate(
            name="Too long",
            workflow_request=_request(),
            interval_seconds=31_536_001,
        )
