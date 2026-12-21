import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Agent, Base, RunRecord
from app.orchestrator import AgentOrchestrator
from app.schemas import RunCreate, RunDecision, WorkflowConnection


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


class FailOnceReviewerLLM:
    def __init__(self):
        self.fail_review = True
        self.work_calls = 0
        self.review_calls = 0

    async def complete(
        self,
        agent,
        provider,
        prompt,
        context=None,
        max_tokens=1200,
        system_prompt_override=None,
        web_evidence=None,
        web_search_status=None,
        usage_callback=None,
    ):
        if (agent.config or {}).get("ecosystem_system_agent") == "workflow_reviewer":
            self.review_calls += 1
            if self.fail_review:
                raise RuntimeError("Temporary reviewer provider outage.")
            return (
                "Review decision: APPROVE\n"
                "Strengths: Completed work was independently reviewed and found consistent.\n"
                "Acceptance criteria assessment: All explicit requirements are satisfied by the returned result.\n"
                "Evidence reviewed: The work output and recorded workflow verification checks.\n"
                "Findings and evidence gaps: None material.\n"
                "Required changes: None required; all criteria are satisfied.\n"
                "User-facing caveats: The owner retains final approval."
            )
        self.work_calls += 1
        return "Verified agent deliverable."


def test_failed_supervised_review_can_retry_without_reexecuting_completed_agents(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="review-retry-agent",
            name="Research specialist",
            query="Prepare a verified research deliverable.",
            model="stub/review-retry",
            system_prompt="Complete the assigned research task carefully.",
            web_research_enabled=False,
        )
        llm = FailOnceReviewerLLM()
        scheduled = []

        from app import main as main_module

        monkeypatch.setattr(
            main_module,
            "schedule_queued_run",
            lambda run_id, request: scheduled.append((run_id, request)),
        )

        async with sessions() as session:
            session.add(agent)
            await session.commit()

            request = RunCreate(
                agent_ids=[agent.id],
                connections=[],
                operating_mode="supervised",
            )
            failed = await AgentOrchestrator(llm).execute(session, request)

            assert failed.status == "review_failed"
            assert llm.work_calls == 1
            assert llm.review_calls == 1
            assert failed.execution_state["completed_agent_ids"] == [agent.id]
            assert agent.id in failed.execution_state["outputs"]
            assert agent.id in failed.execution_state["handoffs"]

            queued = await main_module.retry_workflow_review(failed.id, session)
            assert queued.status == "queued"
            assert queued.result is None
            assert queued.completed_at is None
            assert len(scheduled) == 1
            assert scheduled[0][0] == failed.id
            retry_request = scheduled[0][1]
            assert retry_request.operating_mode == "supervised"
            assert retry_request.agent_ids == [agent.id]

            # A second request cannot enqueue the same failed review twice.
            with pytest.raises(HTTPException) as duplicate:
                await main_module.retry_workflow_review(failed.id, session)
            assert duplicate.value.status_code == 409
            assert len(scheduled) == 1

            llm.fail_review = False
            completed = await AgentOrchestrator(llm).execute(
                session,
                retry_request,
                queued_run_id=failed.id,
            )
            assert completed.status == "awaiting_user_approval"
            assert llm.work_calls == 1
            assert llm.review_calls == 2
            assert [step.phase for step in completed.steps] == ["work", "review", "review"]
            assert [step.status for step in completed.steps] == [
                "completed", "failed", "completed"
            ]
            assert completed.execution_state["supervisor_review"]["review_decision"] == "APPROVE"

        await engine.dispose()

    asyncio.run(scenario())


def test_failed_review_retry_rejects_incomplete_workflow_checkpoints(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        from app import main as main_module

        scheduled = []
        monkeypatch.setattr(
            main_module,
            "schedule_queued_run",
            lambda run_id, request: scheduled.append((run_id, request)),
        )

        async with sessions() as session:
            session.add(Agent(
                id="review-retry-incomplete-agent",
                name="Incomplete specialist",
                query="Prepare the deliverable.",
                model="stub/review-retry",
                system_prompt="Complete the assigned task carefully.",
            ))
            run = RunRecord(
                id="review-retry-incomplete-run",
                prompt="Prepare the deliverable.",
                strategy="workflow",
                status="review_failed",
                execution_state={
                    "version": 1,
                    "request": RunCreate(
                        agent_ids=["review-retry-incomplete-agent"],
                        connections=[],
                        operating_mode="supervised",
                    ).model_dump(mode="json"),
                    "completed_agent_ids": [],
                    "outputs": {},
                    "handoffs": {},
                    "current_agent_id": None,
                    "current_agent_state": None,
                },
                result="Original deliverable with a reviewer error.",
            )
            session.add(run)
            await session.commit()

            with pytest.raises(HTTPException) as incomplete:
                await main_module.retry_workflow_review(run.id, session)
            assert incomplete.value.status_code == 409
            assert "complete saved agent outputs" in incomplete.value.detail
            assert scheduled == []
            await session.refresh(run)
            assert run.status == "review_failed"

        await engine.dispose()

    asyncio.run(scenario())



def test_user_disagreement_routes_feedback_to_responsible_agent_and_recomputes_downstream(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        from app import main as main_module

        agents = [
            Agent(
                id=agent_id,
                name=name,
                query=f"Work assigned to {name}.",
                model="stub/revision-routing",
                system_prompt="Complete the assigned workflow task.",
            )
            for agent_id, name in [
                ("revision-a", "Research producer"),
                ("revision-b", "Engineering producer"),
                ("revision-c", "Integration producer"),
            ]
        ]
        connections = [
            WorkflowConnection(source_id="revision-a", target_id="revision-b"),
            WorkflowConnection(source_id="revision-b", target_id="revision-c"),
        ]
        request = RunCreate(
            agent_ids=["revision-a", "revision-b", "revision-c"],
            connections=connections,
            operating_mode="supervised",
        )
        checkpoint = {
            "version": 1,
            "request": request.model_dump(mode="json"),
            "completed_agent_ids": ["revision-a", "revision-b", "revision-c"],
            "outputs": {
                "revision-a": "Verified research result.",
                "revision-b": "Previous engineering result.",
                "revision-c": "Previous integration result.",
            },
            "handoffs": {
                "revision-a": "Research handoff.",
                "revision-b": "Engineering handoff.",
                "revision-c": "Integration handoff.",
            },
            "handoff_envelopes": {
                "revision-a": {"handoff_id": "preserve-upstream"},
                "revision-b": {"handoff_id": "invalidate-responsible-agent"},
                "revision-c": {"handoff_id": "invalidate-downstream-agent"},
            },
            "current_agent_id": None,
            "current_agent_state": None,
            "supervisor_review": {
                "reviewer_agent_id": "workflow-reviewer",
                "review_decision": "REVISE",
                "target_agent_ids": ["revision-b"],
                "target_resolution_status": "resolved",
                "review_output": (
                    "Review decision: REVISE\\n"
                    "Required changes: Correct the integration contract and rerun validation.\\n"
                    "Responsible agent IDs: revision-b"
                ),
            },
        }
        run = RunRecord(
            id="review-routing-run",
            prompt="Build and verify the connected deliverable.",
            strategy="workflow",
            status="awaiting_agent_revision",
            execution_state=checkpoint,
            result="Reviewed draft requiring changes.",
        )
        scheduled = []
        monkeypatch.setattr(
            main_module,
            "schedule_queued_run",
            lambda run_id, revised_request: scheduled.append((run_id, revised_request)),
        )

        async with sessions() as session:
            session.add_all([*agents, run])
            await session.commit()

            queued = await main_module.decide_run(
                run.id,
                RunDecision(
                    approved=False,
                    feedback="Use the documented API contract and include a regression test.",
                ),
                session,
            )

            assert queued.status == "queued"
            assert queued.result is None
            assert queued.completed_at is None
            assert len(scheduled) == 1
            assert scheduled[0][0] == run.id

            revised_request = scheduled[0][1]
            assert revised_request.operating_mode == "supervised"
            assert revised_request.user_feedback_target_agent_ids == ["revision-b"]
            assert "Use the documented API contract" in revised_request.user_feedback
            assert "Correct the integration contract" in revised_request.user_feedback
            assert "Responsible agent IDs: revision-b" in revised_request.user_feedback

            revised_checkpoint = queued.execution_state
            assert revised_checkpoint["revision_target_agent_ids"] == ["revision-b"]
            assert revised_checkpoint["revision_scope_agent_ids"] == ["revision-b", "revision-c"]
            assert revised_checkpoint["completed_agent_ids"] == ["revision-a"]
            assert revised_checkpoint["outputs"] == {
                "revision-a": "Verified research result."
            }
            assert revised_checkpoint["handoffs"] == {
                "revision-a": "Research handoff."
            }
            assert revised_checkpoint["handoff_envelopes"] == {
                "revision-a": {"handoff_id": "preserve-upstream"}
            }
            assert "supervisor_review" not in revised_checkpoint

        await engine.dispose()

    asyncio.run(scenario())


def test_invalid_reviewer_routing_never_guesses_and_revises_entire_workflow(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        from app import main as main_module

        agent_ids = ["fallback-a", "fallback-b", "fallback-c"]
        agents = [
            Agent(
                id=agent_id,
                name=f"Fallback agent {index}",
                query="Complete the assigned step.",
                model="stub/revision-routing",
                system_prompt="Complete the assigned workflow task.",
            )
            for index, agent_id in enumerate(agent_ids)
        ]
        request = RunCreate(
            agent_ids=agent_ids,
            connections=[
                WorkflowConnection(source_id="fallback-a", target_id="fallback-b"),
                WorkflowConnection(source_id="fallback-b", target_id="fallback-c"),
            ],
            operating_mode="supervised",
        )
        run = RunRecord(
            id="review-routing-invalid-run",
            prompt="Build and verify the connected deliverable.",
            strategy="workflow",
            status="awaiting_agent_revision",
            execution_state={
                "version": 1,
                "request": request.model_dump(mode="json"),
                "completed_agent_ids": list(agent_ids),
                "outputs": {agent_id: f"Output {agent_id}" for agent_id in agent_ids},
                "handoffs": {agent_id: f"Handoff {agent_id}" for agent_id in agent_ids},
                "handoff_envelopes": {},
                "current_agent_id": None,
                "current_agent_state": None,
                "supervisor_review": {
                    "review_decision": "REVISE",
                    "target_agent_ids": ["not-in-this-workflow"],
                    "target_resolution_status": "invalid",
                    "review_output": "Review decision: REVISE\\nResponsible agent IDs: unknown-role",
                },
            },
            result="Draft requiring changes.",
        )
        scheduled = []
        monkeypatch.setattr(
            main_module,
            "schedule_queued_run",
            lambda run_id, revised_request: scheduled.append((run_id, revised_request)),
        )

        async with sessions() as session:
            session.add_all([*agents, run])
            await session.commit()

            queued = await main_module.decide_run(
                run.id,
                RunDecision(approved=False, feedback="Please correct the unresolved issue."),
                session,
            )
            assert queued.status == "queued"
            revised_request = scheduled[0][1]
            assert revised_request.user_feedback_target_agent_ids == agent_ids
            assert "Routing safety" in revised_request.user_feedback
            assert queued.execution_state["revision_target_agent_ids"] == agent_ids
            assert queued.execution_state["revision_scope_agent_ids"] == agent_ids
            assert queued.execution_state["completed_agent_ids"] == []
            assert queued.execution_state["outputs"] == {}
            assert queued.execution_state["handoffs"] == {}
            assert queued.execution_state["handoff_envelopes"] == {}

        await engine.dispose()

    asyncio.run(scenario())



class MalformedOnceReviewerLLM:
    def __init__(self):
        self.work_calls = 0
        self.review_calls = 0

    async def complete(
        self,
        agent,
        provider,
        prompt,
        context=None,
        max_tokens=1200,
        system_prompt_override=None,
        web_evidence=None,
        web_search_status=None,
        usage_callback=None,
    ):
        if (agent.config or {}).get("ecosystem_system_agent") == "workflow_reviewer":
            self.review_calls += 1
            if self.review_calls == 1:
                return "Review decision: APPROVE\nStrengths: Work completed."
            return (
                "Review decision: APPROVE\n"
                "Strengths: The delivered result is clear and internally consistent.\n"
                "Acceptance criteria assessment: The candidate satisfies each explicit requirement in the original task.\n"
                "Evidence reviewed: The original user task, candidate output, and recorded work-step trace.\n"
                "Findings and evidence gaps: No material gaps were found in the supplied execution evidence.\n"
                "Required changes: None required; all material acceptance checks are satisfied.\n"
                "User-facing caveats: The workspace owner retains final approval."
            )
        self.work_calls += 1
        return "Verified agent deliverable."


def test_supervised_review_repairs_incomplete_format_once_without_rerunning_work():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="review-format-repair-agent",
            name="General-purpose specialist",
            query="Prepare a clear and verifiable deliverable.",
            model="stub/review-format-repair",
            system_prompt="Complete the assigned task carefully.",
            web_research_enabled=False,
        )
        llm = MalformedOnceReviewerLLM()
        async with sessions() as session:
            session.add(agent)
            await session.commit()

            completed = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=[agent.id],
                    connections=[],
                    operating_mode="supervised",
                ),
            )

            assert completed.status == "awaiting_user_approval"
            assert llm.work_calls == 1
            assert llm.review_calls == 2
            assert "Review format gate" not in completed.result
            assert completed.execution_state["supervisor_review"]["review_decision"] == "APPROVE"

        await engine.dispose()

    asyncio.run(scenario())
