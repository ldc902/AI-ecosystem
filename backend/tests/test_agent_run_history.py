import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import (
    Agent,
    AgentExecution,
    AgentToolAction,
    Base,
    RunRecord,
    WorkspaceProduct,
)


def _agent(agent_id: str, name: str) -> Agent:
    return Agent(
        id=agent_id,
        name=name,
        role="Specialist",
        description="",
        query="",
        model="openai/gpt-test",
        system_prompt="You are a test agent.",
        max_tokens=512,
        enabled=True,
    )


def _run(run_id: str, *, status: str = "completed", execution_state=None) -> RunRecord:
    return RunRecord(
        id=run_id,
        prompt="Test task",
        strategy="workflow",
        status=status,
        execution_state=execution_state,
        result="Combined result",
    )


def _execution(run_id: str, agent_id: str | None, agent_name: str) -> AgentExecution:
    return AgentExecution(
        run_id=run_id,
        agent_id=agent_id,
        agent_name=agent_name,
        model="openai/gpt-test",
        phase="work",
        status="completed",
        input_summary="Test input",
        output="Test output",
        duration_ms=12,
    )


def _tool_action(action_id: str, run_id: str, agent_id: str, agent_name: str) -> AgentToolAction:
    return AgentToolAction(
        id=action_id,
        run_id=run_id,
        agent_id=agent_id,
        agent_name=agent_name,
        integration_id="test-integration",
        integration_name="Test integration",
        tool_name="test_tool",
        operation_id="test_operation",
        http_method="POST",
        path="/test",
        arguments={},
        status="executed",
        result="ok",
    )


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_invalid_supervisor_revision_targets_recompute_all_workflow_participants(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        scheduled = []
        monkeypatch.setattr(
            main,
            "schedule_queued_run",
            lambda run_id, request: scheduled.append((run_id, request)),
        )
        request = {
            "agent_ids": ["agent-a", "agent-b"],
            "connections": [],
            "operating_mode": "supervised",
            "user_feedback_target_agent_ids": [],
        }
        execution_state = {
            "request": request,
            "completed_agent_ids": ["agent-a", "agent-b"],
            "outputs": {"agent-a": "A output", "agent-b": "B output"},
            "handoffs": {"agent-a": "A handoff", "agent-b": "B handoff"},
            "supervisor_review": {
                "review_decision": "REVISE",
                "review_output": "Review decision: REVISE\nFindings: Please correct the result.",
                "target_agent_ids": [],
                "target_resolution_status": "invalid",
            },
        }

        async with sessions() as session:
            session.add_all([
                _agent("agent-a", "Producer A"),
                _agent("agent-b", "Producer B"),
                _run(
                    "invalid-routing-run",
                    status="awaiting_agent_revision",
                    execution_state=execution_state,
                ),
            ])
            await session.commit()

            run = await main.decide_run(
                "invalid-routing-run",
                main.RunDecision(
                    approved=False,
                    feedback="Please complete the necessary corrections.",
                ),
                session,
            )

            assert run.status == "queued"
            checkpoint = run.execution_state
            assert checkpoint["revision_target_agent_ids"] == ["agent-a", "agent-b"]
            assert checkpoint["revision_scope_agent_ids"] == ["agent-a", "agent-b"]
            assert checkpoint["completed_agent_ids"] == []
            assert checkpoint["outputs"] == {}
            assert checkpoint["handoffs"] == {}
            assert checkpoint["request"]["user_feedback_target_agent_ids"] == [
                "agent-a",
                "agent-b",
            ]
            assert "sent to all workflow participants" in checkpoint["request"]["user_feedback"]
            assert scheduled and scheduled[0][0] == "invalid-routing-run"
        await engine.dispose()

    asyncio.run(scenario())


def test_clear_agent_history_preserves_other_agents_in_shared_runs_and_workspace_products():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([
                _agent("agent-a", "Research agent"),
                _agent("agent-b", "Review agent"),
            ])
            session.add_all([
                _run("shared-run"),
                _run("single-agent-run"),
                _run("legacy-run"),
            ])
            await session.flush()
            session.add_all([
                _execution("shared-run", "agent-a", "Research agent"),
                _execution("shared-run", "agent-b", "Review agent"),
                _execution("single-agent-run", "agent-a", "Research agent"),
                # Older rows did not always persist agent_id; use the stable name fallback.
                _execution("legacy-run", None, "Research agent"),
            ])
            session.add_all([
                _tool_action("action-a", "shared-run", "agent-a", "Research agent"),
                _tool_action("action-b", "shared-run", "agent-b", "Review agent"),
            ])
            session.add(WorkspaceProduct(
                id="product-from-agent-a",
                name="Agent output",
                description="This generated product must survive history cleanup.",
                files={"README.md": "# Preserved output"},
                created_by_agent_id="agent-a",
                created_by_agent_name="Research agent",
                run_id="single-agent-run",
            ))
            await session.commit()

            result = await main.delete_agent_run_history("agent-a", session)

            assert result.deleted_executions == 3
            assert result.deleted_tool_actions == 1
            assert result.deleted_runs == 2
            assert result.preserved_shared_runs == 1

            remaining_runs = set((await session.scalars(select(RunRecord.id))).all())
            assert remaining_runs == {"shared-run"}
            remaining_steps = list((await session.scalars(
                select(AgentExecution).where(AgentExecution.run_id == "shared-run")
            )).all())
            assert [(step.agent_id, step.agent_name) for step in remaining_steps] == [
                ("agent-b", "Review agent")
            ]
            remaining_actions = list((await session.scalars(select(AgentToolAction))).all())
            assert [action.id for action in remaining_actions] == ["action-b"]
            assert await session.get(WorkspaceProduct, "product-from-agent-a") is not None

        await engine.dispose()

    asyncio.run(scenario())


def test_clear_agent_history_clears_old_runs_but_preserves_active_workflow():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("agent-a", "Research agent"))
            session.add_all([
                _run("old-run"),
                _run(
                    "active-run",
                    status="waiting_for_connection",
                    execution_state={
                        "request": {"agent_ids": ["agent-a"]},
                        "current_agent_id": "agent-a",
                    },
                ),
                _run(
                    "owner-approval-run",
                    status="waiting_for_tool_approval",
                    execution_state={
                        "request": {"agent_ids": ["agent-a"]},
                        "current_agent_id": "agent-a",
                        "pending_tool_approval_action_id": "waiting-action",
                    },
                ),
            ])
            await session.flush()
            session.add_all([
                _execution("old-run", "agent-a", "Research agent"),
                _execution("active-run", "agent-a", "Research agent"),
            ])
            await session.commit()

            result = await main.delete_agent_run_history("agent-a", session)

            assert result.deleted_executions == 1
            assert result.deleted_tool_actions == 0
            assert result.deleted_runs == 1
            assert result.preserved_active_runs == 2
            assert await session.get(RunRecord, "old-run") is None
            assert await session.get(RunRecord, "active-run") is not None
            assert await session.get(RunRecord, "owner-approval-run") is not None
            remaining_steps = list((await session.scalars(select(AgentExecution))).all())
            assert len(remaining_steps) == 1
            assert remaining_steps[0].run_id == "active-run"

        await engine.dispose()

    asyncio.run(scenario())


def test_clear_agent_history_preserves_pending_approval_and_its_run_context():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("agent-a", "Research agent"))
            session.add(_run("approval-run"))
            await session.flush()
            session.add(_execution("approval-run", "agent-a", "Research agent"))
            action = _tool_action("pending-action", "approval-run", "agent-a", "Research agent")
            action.status = "pending_approval"
            permission_action = _tool_action(
                "pending-permission-action",
                "approval-run",
                "agent-a",
                "Research agent",
            )
            permission_action.status = "pending_permission"
            session.add_all([action, permission_action])
            await session.commit()

            result = await main.delete_agent_run_history("agent-a", session)

            assert result.deleted_executions == 0
            assert result.deleted_tool_actions == 0
            assert result.deleted_runs == 0
            assert result.preserved_pending_tool_actions == 2
            assert await session.get(AgentToolAction, "pending-action") is not None
            assert await session.get(AgentToolAction, "pending-permission-action") is not None
            assert await session.get(RunRecord, "approval-run") is not None
            assert len(list((await session.scalars(select(AgentExecution))).all())) == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_clear_agent_history_returns_not_found_for_unknown_agents():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            with pytest.raises(HTTPException) as error:
                await main.delete_agent_run_history("missing-agent", session)
            assert error.value.status_code == 404

        await engine.dispose()

    asyncio.run(scenario())


def test_clear_all_agent_run_history_clears_completed_runs_and_preserves_active_approvals_and_outputs():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([
                _agent("agent-a", "Research agent"),
                _agent("agent-b", "Review agent"),
            ])
            session.add_all([
                _run("completed-run"),
                _run("shared-completed-run"),
                _run(
                    "active-run",
                    status="running",
                    execution_state={
                        "request": {"agent_ids": ["agent-a", "agent-b"]},
                        "current_agent_id": "agent-b",
                    },
                ),
                _run("pending-approval-run"),
            ])
            await session.flush()
            session.add_all([
                _execution("completed-run", "agent-a", "Research agent"),
                _execution("shared-completed-run", "agent-a", "Research agent"),
                _execution("shared-completed-run", "agent-b", "Review agent"),
                _execution("active-run", "agent-b", "Review agent"),
                _execution("pending-approval-run", "agent-a", "Research agent"),
            ])
            session.add_all([
                _tool_action("completed-action", "completed-run", "agent-a", "Research agent"),
                _tool_action("active-action", "active-run", "agent-b", "Review agent"),
            ])
            pending_action = _tool_action(
                "pending-all-action",
                "pending-approval-run",
                "agent-a",
                "Research agent",
            )
            pending_action.status = "pending_approval"
            pending_permission_action = _tool_action(
                "pending-all-permission-action",
                "pending-approval-run",
                "agent-a",
                "Research agent",
            )
            pending_permission_action.status = "pending_permission"
            session.add_all([pending_action, pending_permission_action])
            session.add(WorkspaceProduct(
                id="all-history-product",
                name="Persistent agent output",
                description="Bulk history deletion must not delete generated work.",
                files={"README.md": "# Still here"},
                created_by_agent_id="agent-a",
                created_by_agent_name="Research agent",
                run_id="completed-run",
            ))
            await session.commit()

            result = await main.delete_all_agent_run_history(session)

            assert result.agents_included == 2
            assert result.deleted_executions == 3
            assert result.deleted_tool_actions == 1
            assert result.deleted_runs == 2
            assert result.preserved_active_runs == 1
            assert result.preserved_pending_tool_actions == 2
            assert set((await session.scalars(select(RunRecord.id))).all()) == {
                "active-run",
                "pending-approval-run",
            }
            remaining_steps = list((await session.scalars(select(AgentExecution))).all())
            assert {(step.run_id, step.agent_id) for step in remaining_steps} == {
                ("active-run", "agent-b"),
                ("pending-approval-run", "agent-a"),
            }
            remaining_actions = list((await session.scalars(select(AgentToolAction))).all())
            assert {action.id for action in remaining_actions} == {
                "active-action",
                "pending-all-action",
                "pending-all-permission-action",
            }
            assert await session.get(WorkspaceProduct, "all-history-product") is not None

        await engine.dispose()

    asyncio.run(scenario())



def test_clear_agent_history_preserves_queued_run_with_authorized_connector_action():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("agent-a", "Research agent"))
            session.add(_run(
                "authorized-run",
                status="queued",
                execution_state={"request": {"agent_ids": ["agent-a"]}},
            ))
            await session.flush()
            action = _tool_action(
                "authorized-action",
                "authorized-run",
                "agent-a",
                "Research agent",
            )
            action.status = "authorized"
            session.add(action)
            await session.commit()

            result = await main.delete_agent_run_history("agent-a", session)

            assert result.deleted_executions == 0
            assert result.deleted_tool_actions == 0
            assert result.deleted_runs == 0
            assert result.preserved_active_runs == 1
            assert result.preserved_pending_tool_actions == 1
            assert await session.get(RunRecord, "authorized-run") is not None
            assert await session.get(AgentToolAction, "authorized-action") is not None

        await engine.dispose()

    asyncio.run(scenario())



@pytest.mark.parametrize("action_status", ["started", "outcome_unknown"])
def test_clear_agent_history_preserves_uncertain_action_and_failed_run(action_status):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("agent-a", "Research agent"))
            run = _run(
                "uncertain-agent-run",
                status="failed",
                execution_state={"request": {"agent_ids": ["agent-a"]}},
            )
            action = _tool_action(
                "uncertain-agent-action",
                "uncertain-agent-run",
                "agent-a",
                "Research agent",
            )
            action.status = action_status
            action.result = None
            action.error = "The remote side effect may have completed."
            session.add_all([run, action])
            await session.commit()

            result = await main.delete_agent_run_history("agent-a", session)

            assert result.deleted_tool_actions == 0
            assert result.deleted_runs == 0
            assert result.preserved_active_runs == 0
            assert result.preserved_pending_tool_actions == 0
            assert result.preserved_uncertain_tool_actions == 1
            assert await session.get(RunRecord, "uncertain-agent-run") is not None
            persisted = await session.get(AgentToolAction, "uncertain-agent-action")
            assert persisted is not None and persisted.status == action_status

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize("action_status", ["started", "outcome_unknown"])
def test_clear_all_history_preserves_uncertain_action_and_failed_run(action_status):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("agent-a", "Research agent"))
            run = _run(
                "uncertain-workspace-run",
                status="failed",
                execution_state={"request": {"agent_ids": ["agent-a"]}},
            )
            action = _tool_action(
                "uncertain-workspace-action",
                "uncertain-workspace-run",
                "agent-a",
                "Research agent",
            )
            action.status = action_status
            action.result = None
            action.error = "The remote side effect may have completed."
            session.add_all([run, action])
            await session.commit()

            result = await main.delete_all_agent_run_history(session)

            assert result.deleted_tool_actions == 0
            assert result.deleted_runs == 0
            assert result.preserved_active_runs == 0
            assert result.preserved_pending_tool_actions == 0
            assert result.preserved_uncertain_tool_actions == 1
            assert await session.get(RunRecord, "uncertain-workspace-run") is not None
            persisted = await session.get(AgentToolAction, "uncertain-workspace-action")
            assert persisted is not None and persisted.status == action_status

        await engine.dispose()

    asyncio.run(scenario())
