import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Agent, Base, RunRecord
from app.orchestrator import AgentOrchestrator
from app.schemas import RunCreate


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
