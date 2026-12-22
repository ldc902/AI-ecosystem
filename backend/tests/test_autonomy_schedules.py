import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import (
    Agent, AgentAutonomySchedule, AgentToolAction, Base, IncomeOpportunityLead,
    RunRecord, WorkflowSession,
)
from app.orchestrator import (
    _explicit_recurring_workflow_requested,
    _requested_recurring_interval_seconds,
)
from app.schemas import (
    AgentAutonomyScheduleCreate,
    AgentAutonomyScheduleUpdate,
    RunCreate,
    ToolActionResolution,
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
            assert run.session_id == f"autonomy-{schedule.id}"
            assert run.execution_state["request"]["session_id"] == run.session_id
            workflow_session = await session.get(WorkflowSession, run.session_id)
            assert workflow_session is not None
            assert workflow_session.name == schedule.name
            assert workflow_session.run_count == 1
            assert workflow_session.last_run_id == run.id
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
            assert created["session_id"] == f"autonomy-{created['id']}"
            workflow_session = await session.get(WorkflowSession, created["session_id"])
            assert workflow_session is not None
            assert workflow_session.name == "Status review"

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
            assert resumed["session_id"] == created["session_id"]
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



def test_recurring_schedule_pauses_when_previous_run_has_uncertain_external_action():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            session.add(_schedule(now=now, max_runs=5, max_failures=3))
            await session.commit()

        first = await main.process_due_autonomy_schedules(
            sessions, now=now, dispatch=False
        )
        assert len(first) == 1
        async with sessions() as session:
            run = await session.get(RunRecord, first[0])
            run.status = "failed"
            run.result = "The workflow worker lease expired."
            session.add(AgentToolAction(
                id="uncertain-side-effect",
                run_id=run.id,
                agent_id="agent-a",
                agent_name="Autonomy specialist",
                integration_id="calendar-integration",
                integration_name="Calendar",
                tool_name="calendar_create_event",
                operation_id="create_event",
                http_method="POST",
                path="/events",
                arguments={"summary": "Operating review"},
                invocation_fingerprint="f" * 64,
                status="outcome_unknown",
            ))
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            schedule.next_run_at = now + timedelta(seconds=900)
            await session.commit()

        result = await main.process_due_autonomy_schedules(
            sessions, now=now + timedelta(seconds=30), dispatch=False
        )
        assert result == []
        async with sessions() as session:
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            actions = list((await session.scalars(select(AgentToolAction))).all())
            assert schedule.enabled is False
            assert schedule.runs_started == 1
            assert schedule.last_evaluated_run_id == first[0]
            assert "unconfirmed outcomes" in schedule.last_error
            assert "uncertain-side-effect" in schedule.last_error
            assert len(actions) == 1

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("resolution", "expected_status", "fingerprint_retained"),
    [
        ("executed", "executed", True),
        ("not_dispatched", "not_dispatched", False),
    ],
)
def test_owner_can_resolve_uncertain_action_without_dispatching_it(
    resolution, expected_status, fingerprint_retained
):
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        async with sessions() as session:
            session.add(_agent())
            run = RunRecord(
                id="uncertain-run",
                prompt="Complete the recurring operating review.",
                strategy="workflow",
                status="failed",
                result="Worker lease expired.",
                execution_state={"request": _request().model_dump(mode="json")},
            )
            action = AgentToolAction(
                id="uncertain-action",
                run_id=run.id,
                agent_id="agent-a",
                agent_name="Autonomy specialist",
                integration_id="calendar-integration",
                integration_name="Calendar",
                tool_name="calendar_create_event",
                operation_id="create_event",
                http_method="POST",
                path="/events",
                arguments={"summary": "Operating review"},
                invocation_fingerprint="e" * 64,
                status="outcome_unknown",
            )
            session.add_all([run, action])
            await session.commit()

            resolved = await main.resolve_uncertain_tool_action(
                action.id,
                ToolActionResolution(
                    resolution=resolution,
                    note="I inspected the calendar event list and confirmed the action outcome.",
                ),
                session,
            )
            assert resolved.status == expected_status
            assert (resolved.invocation_fingerprint is not None) is fingerprint_retained
            assert resolved.completed_at is not None
            assert "inspected the calendar" in resolved.approval_note

            persisted = await session.get(AgentToolAction, action.id)
            assert persisted.status == expected_status

        await engine.dispose()

    asyncio.run(scenario())


def test_uncertain_action_resolution_rejects_a_live_run_and_already_resolved_actions():
    async def scenario():
        from fastapi import HTTPException

        engine, sessions = _database()
        await _create_database(sessions)
        async with sessions() as session:
            session.add(_agent())
            run = RunRecord(
                id="live-run",
                prompt="Complete the operating review.",
                strategy="workflow",
                status="running",
                execution_state={"request": _request().model_dump(mode="json")},
            )
            action = AgentToolAction(
                id="live-action",
                run_id=run.id,
                agent_id="agent-a",
                agent_name="Autonomy specialist",
                integration_id="calendar-integration",
                integration_name="Calendar",
                tool_name="calendar_create_event",
                operation_id="create_event",
                http_method="POST",
                path="/events",
                arguments={},
                status="outcome_unknown",
            )
            session.add_all([run, action])
            await session.commit()

            with pytest.raises(HTTPException) as live_error:
                await main.resolve_uncertain_tool_action(
                    action.id,
                    ToolActionResolution(
                        resolution="executed",
                        note="The remote service was checked and the effect is present.",
                    ),
                    session,
                )
            assert live_error.value.status_code == 409

            run.status = "failed"
            action.status = "executed"
            await session.commit()
            with pytest.raises(HTTPException) as resolved_error:
                await main.resolve_uncertain_tool_action(
                    action.id,
                    ToolActionResolution(
                        resolution="not_dispatched",
                        note="The remote service was checked and the effect is absent.",
                    ),
                    session,
                )
            assert resolved_error.value.status_code == 409

        await engine.dispose()

    asyncio.run(scenario())


def test_recurring_objective_reuses_its_private_session_across_occurrences():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add(_agent())
            session.add(_schedule(now=now, max_runs=3))
            await session.commit()

        first_ids = await main.process_due_autonomy_schedules(
            sessions, now=now, dispatch=False
        )
        assert len(first_ids) == 1
        async with sessions() as session:
            first_run = await session.get(RunRecord, first_ids[0])
            first_run.status = "completed"
            first_run.result = "First operating review completed."
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            stable_session_id = schedule.session_id
            schedule.next_run_at = now + timedelta(seconds=900)
            await session.commit()

        second_ids = await main.process_due_autonomy_schedules(
            sessions, now=now + timedelta(seconds=901), dispatch=False
        )
        assert len(second_ids) == 1
        async with sessions() as session:
            second_run = await session.get(RunRecord, second_ids[0])
            schedule = await session.get(AgentAutonomySchedule, "schedule-a")
            workflow_session = await session.get(WorkflowSession, stable_session_id)
            assert second_run.session_id == stable_session_id
            assert second_run.execution_state["request"]["session_id"] == stable_session_id
            assert schedule.session_id == stable_session_id
            assert workflow_session.run_count == 2
            assert workflow_session.last_run_id == second_run.id

        await engine.dispose()

    asyncio.run(scenario())



def test_durable_scheduler_sweeps_due_income_leads_even_without_due_workflows():
    async def scenario():
        engine, sessions = _database()
        await _create_database(sessions)
        now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        async with sessions() as session:
            session.add_all([
                IncomeOpportunityLead(
                    id="scheduler-due", name="Expired lead", category="general",
                    source_name="board", source_url="https://jobs.example.org/scheduler-due",
                    expires_at="2026-12-22",
                    expires_at_utc=datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc),
                    required_capabilities=[], status="assessed",
                    discovered_at=now, last_seen_at=now,
                ),
                IncomeOpportunityLead(
                    id="scheduler-accepted", name="Accepted work", category="general",
                    source_name="board", source_url="https://jobs.example.org/scheduler-accepted",
                    expires_at="2026-12-20",
                    expires_at_utc=datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc),
                    required_capabilities=[], status="accepted",
                    discovered_at=now, last_seen_at=now,
                ),
            ])
            await session.commit()

        created = await main.process_due_autonomy_schedules(
            sessions, now=now, dispatch=False
        )
        assert created == []
        async with sessions() as session:
            expired = await session.get(IncomeOpportunityLead, "scheduler-due")
            accepted = await session.get(IncomeOpportunityLead, "scheduler-accepted")
            assert expired is not None and expired.status == "expired"
            assert accepted is not None and accepted.status == "accepted"

        await engine.dispose()

    asyncio.run(scenario())
