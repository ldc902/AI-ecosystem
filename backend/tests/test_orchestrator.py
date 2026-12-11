import asyncio
import json
import re
from datetime import datetime, timezone

import pytest

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.llm import AUTONOMOUS_AGENT_POLICY, ResearchDecision
from app.agent_core import AgentExecutionSnapshot, RunBudget
from app.models import (
    Agent, AgentExecution, AgentIntegrationAccess, AgentToolAction, Base,
    IntegrationConnection, Provider, RunRecord, ServiceNotification,
    WorkspaceAgentConfiguration, WorkspaceAsset, WorkspaceProduct,
)
from app.orchestrator import AgentOrchestrator
from app.run_queue import RunLeaseLost
from app.schemas import RunCreate, WorkflowConnection
from app.web_research import WebResearchResult, WebSource


class StubLLM:
    def __init__(self):
        self.calls = []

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
    ):
        self.calls.append(
            {
                "agent": agent.name,
                "common_agent_configuration": getattr(agent, "common_agent_configuration", ""),
                "max_tokens": max_tokens,
                "context": context or [],
                "agent_core_budget_context": getattr(agent, "agent_core_budget_context", ""),
                "agent_core_consensus_context": getattr(agent, "agent_core_consensus_context", ""),
                "agent_core_evidence_context": getattr(agent, "agent_core_evidence_context", ""),
                "prompt": prompt,
                "web_evidence": web_evidence or [],
                "web_search_status": web_search_status,
            }
        )
        return f"Answer from {agent.name}"


class EmailOutputLLM(StubLLM):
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
    ):
        await super().complete(
            agent,
            provider,
            prompt,
            context=context,
            max_tokens=max_tokens,
            system_prompt_override=system_prompt_override,
            web_evidence=web_evidence,
            web_search_status=web_search_status,
        )
        return "Contact the customer at alice@example.com for follow-up."


class StubWebSearch:
    def __init__(self):
        self.queries = []

    async def search(self, query, source_prefix="Agent"):
        self.queries.append((query, source_prefix))
        source_id = "".join(
            char.lower() if char.isalnum() else "-"
            for char in source_prefix
        ).strip("-") + "-S1"
        return WebResearchResult(
            query=query,
            sources=[
                WebSource(
                    source_id=source_id,
                    title=f"{source_prefix} evidence",
                    url=f"https://example.org/{source_prefix.lower()}",
                    content=f"Evidence retrieved for {source_prefix}.",
                    published_date="2026-12-01",
                    relevance_score=0.9,
                )
            ],
            credits_used=1,
        )


def _create_agents():
    return [
        Agent(
            id="question-1",
            name="Market brief",
            role="Task starter",
            query="Assess the battery recycling market.",
            model="stub/question-model",
            system_prompt="You are a careful research lead.",
            web_research_enabled=False,
            created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        ),
        Agent(
            id="agent-1",
            name="Researcher",
            role="Technical research",
            model="stub/research-model",
            system_prompt="You are a careful researcher.",
            max_research_searches=2,
            web_research_enabled=False,
            research_instructions="",
            created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
        ),
        Agent(
            id="agent-2",
            name="Reviewer",
            role="Critical review",
            model="stub/review-model",
            system_prompt="You are a critical reviewer.",
            max_research_searches=1,
            web_research_enabled=False,
            research_instructions="",
            created_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
        ),
    ]


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _materialize_agent_defaults(agent):
    """Match SQLAlchemy column defaults before creating a persisted-run snapshot."""
    if agent.description is None:
        agent.description = ""
    if agent.config is None:
        agent.config = {"agent": ""}
    if agent.max_tokens is None:
        agent.max_tokens = 1200
    if agent.node_type is None:
        agent.node_type = "specialist"
    if agent.web_research_enabled is None:
        agent.web_research_enabled = True
    if agent.max_research_searches is None:
        agent.max_research_searches = 2
    if agent.research_instructions is None:
        agent.research_instructions = ""
    if agent.enabled is None:
        agent.enabled = True



def test_external_model_provider_requires_run_level_sharing_consent_before_dispatch():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        provider = Provider(
            id="stub-provider",
            provider_type="stub",
            name="Test external provider",
            api_base="https://models.example/v1",
            enabled=True,
        )
        llm = StubLLM()
        async with sessions() as session:
            session.add_all([agent, provider])
            await session.commit()
            with pytest.raises(ValueError, match="provider-sharing consent"):
                await AgentOrchestrator(llm).execute(
                    session,
                    RunCreate(agent_ids=[agent.id], connections=[]),
                )
            assert llm.calls == []
            assert await session.scalar(select(RunRecord)) is None

        await engine.dispose()

    asyncio.run(scenario())


def test_sensitive_handoff_is_redacted_from_external_downstream_model_dispatch():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()[:2]
        provider = Provider(
            id="stub-provider",
            provider_type="stub",
            name="Test external provider",
            api_base="https://models.example/v1",
            enabled=True,
        )
        llm = EmailOutputLLM()
        async with sessions() as session:
            session.add_all([*agents, provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1"],
                    data_policy={
                        "classification": "confidential",
                        "allow_external_provider_sharing": True,
                    },
                ),
            )
            assert len(llm.calls) == 1
            assert run.status == "partial"
            blocked_step = next(
                step for step in run.steps if step.agent_id == "agent-1"
            )
            policy_report = blocked_step.evidence["data_policy"]
            assert policy_report["dispatch_checks"][-1]["decision"] == "blocked"
            assert "email_address" in policy_report["dispatch_checks"][-1]["screening"]["detected_categories"]
            assert "alice@example.com" not in str(policy_report)
            assert "alice@example.com" not in (blocked_step.error or "")
            assert "alice@example.com" not in (blocked_step.output or "")
            assert run.policy["data_policy"]["runtime_check_count"] >= 2
            assert "alice@example.com" not in str(run.policy)

        await engine.dispose()

    asyncio.run(scenario())


def test_queued_run_executes_against_its_precreated_record():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        payload = RunCreate(agent_ids=[agent.id], connections=[])
        queued = RunRecord(
            id="queued-run-id",
            prompt=agent.query,
            strategy="workflow",
            status="queued",
            execution_state={
                "version": 1,
                "request": payload.model_dump(mode="json"),
                "completed_agent_ids": [],
                "outputs": {},
                "handoffs": {},
                "current_agent_id": None,
                "current_agent_state": None,
            },
        )
        async with sessions() as session:
            session.add_all([agent, queued])
            await session.commit()
            run = await AgentOrchestrator(StubLLM()).execute(
                session,
                payload,
                queued_run_id=queued.id,
            )
            assert run.id == queued.id
            assert run.status == "completed"
            assert run.result == "Answer from Market brief"
            assert run.execution_state is None

        await engine.dispose()

    asyncio.run(scenario())


def test_workflow_executes_in_arrow_order_and_passes_answer_with_working_context():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["question-1", "agent-2", "agent-1"]),
            )
            assert run.status == "completed"
            assert run.prompt == "Assess the battery recycling market."
            assert run.strategy == "workflow"
            assert run.result == "Answer from Researcher"
            assert [call["agent"] for call in llm.calls] == [
                "Market brief",
                "Reviewer",
                "Researcher",
            ]
            assert llm.calls[0]["context"] == []
            first_handoff = llm.calls[1]["context"]
            assert len(first_handoff) == 1
            assert first_handoff[0][0] == "Market brief"
            assert "## Answer produced by this cell" in first_handoff[0][1]
            assert "Answer from Market brief" in first_handoff[0][1]
            assert "## Working context used by this cell" in first_handoff[0][1]
            assert (
                "### Original query\nAssess the battery recycling market."
                in first_handoff[0][1]
            )

            second_handoff = llm.calls[2]["context"]
            assert len(second_handoff) == 1
            assert second_handoff[0][0] == "Reviewer"
            assert "Answer from Reviewer" in second_handoff[0][1]
            assert "Answer from Market brief" in second_handoff[0][1]
            assert "Assess the battery recycling market." in second_handoff[0][1]
            assert len(run.steps) == 3
        await engine.dispose()

    asyncio.run(scenario())


def test_each_box_runs_its_own_query_and_receives_parent_context():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()
        agents[0].query = "Research the battery recycling market."
        agents[1].query = "Compare the recycling methods and their costs."
        agents[2].query = "Review the comparison for unsupported claims."
        llm = StubLLM()
        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1", "agent-2"],
                    connections=[
                        WorkflowConnection(source_id="question-1", target_id="agent-1"),
                        WorkflowConnection(source_id="agent-1", target_id="agent-2"),
                    ],
                ),
            )
            assert run.status == "completed"
            assert [call["prompt"] for call in llm.calls] == [
                "Research the battery recycling market.",
                "Compare the recycling methods and their costs.",
                "Review the comparison for unsupported claims.",
            ]
            assert "Answer from Market brief" in llm.calls[1]["context"][0][1]
            assert (
                "### Original query\nResearch the battery recycling market."
                in llm.calls[1]["context"][0][1]
            )
            assert "Answer from Researcher" in llm.calls[2]["context"][0][1]
            assert (
                "### Original query\nCompare the recycling methods and their costs."
                in llm.calls[2]["context"][0][1]
            )
        await engine.dispose()

    asyncio.run(scenario())


def test_handoff_includes_task_question_and_complete_agent_operating_context():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()[:2]
        source = agents[0]
        source.query = "Prepare an initial battery recycling assessment."
        source.user_question = "Also compare the regulatory risks and state your assumptions."
        source.system_prompt = "Authored instructions: distinguish facts from estimates."
        source.config = {"agent": "Per-agent default context: prioritize primary sources."}
        source.research_instructions = "Research instructions: verify current regulations."
        source.role = "Research lead with compliance responsibility"
        llm = StubLLM()

        async with sessions() as session:
            session.add_all(agents)
            session.add(WorkspaceAgentConfiguration(
                id="workspace",
                common_context="Workspace context: follow the shared evidence and safety standard.",
            ))
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1"],
                    connections=[
                        WorkflowConnection(source_id="question-1", target_id="agent-1")
                    ],
                ),
            )

            assert run.status == "completed"
            assert "Supplemental user question:\nAlso compare the regulatory risks and state your assumptions." in llm.calls[0]["prompt"]
            handoff = llm.calls[1]["context"][0][1]
            for expected in (
                "Answer from Market brief",
                "Prepare an initial battery recycling assessment.",
                "Also compare the regulatory risks and state your assumptions.",
                "Research lead with compliance responsibility",
                "Authored instructions: distinguish facts from estimates.",
                "Per-agent default context: prioritize primary sources.",
                "Workspace context: follow the shared evidence and safety standard.",
                "Research instructions: verify current regulations.",
                "### agent.query (raw configured query)",
                "### user_question (supplemental or legacy question)",
            ):
                assert expected in handoff

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_exception_creates_failure_handoff_instead_of_skipping_downstream():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()[:2]

        class FirstAgentFailureLLM(StubLLM):
            async def complete(self, **kwargs):
                if kwargs["agent"].id == "question-1":
                    raise RuntimeError("upstream model provider is unavailable")
                return await super().complete(**kwargs)

        llm = FirstAgentFailureLLM()
        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1"],
                    connections=[
                        WorkflowConnection(source_id="question-1", target_id="agent-1")
                    ],
                ),
            )

            assert run.status == "partial", (
                f"status={run.status}, result={run.result!r}, policy={run.policy!r}"
            )
            assert run.result == "Answer from Researcher"
            failed_step = next(step for step in run.steps if step.agent_id == "question-1")
            downstream_step = next(step for step in run.steps if step.agent_id == "agent-1")
            assert failed_step.status == "failed"
            assert downstream_step.status == "completed"
            assert "Agent execution failed" in llm.calls[0]["context"][0][1]
            assert "upstream model provider is unavailable" in llm.calls[0]["context"][0][1]

        await engine.dispose()

    asyncio.run(scenario())


def test_legacy_user_question_is_used_when_agent_query_is_empty():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        agent.query = ""
        agent.user_question = "Legacy user question: inspect the project constraints."
        llm = StubLLM()

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )
            assert run.status == "completed"
            assert llm.calls[0]["prompt"] == (
                "Legacy user question: inspect the project constraints."
            )

        await engine.dispose()

    asyncio.run(scenario())


def test_each_agent_uses_its_saved_output_token_budget():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()
        agents[0].max_tokens = 256
        agents[1].max_tokens = 768
        agents[2].max_tokens = 2048
        llm = StubLLM()
        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1", "agent-2"],
                    max_tokens=4096,
                ),
            )
            assert run.status == "completed"
            assert [(call["agent"], call["max_tokens"]) for call in llm.calls] == [
                ("Market brief", 256),
                ("Researcher", 768),
                ("Reviewer", 2048),
            ]
            researcher_step = next(
                step for step in run.steps if step.agent_name == "Researcher"
            )
            assert "Agent maximum output tokens: 768" in researcher_step.input_summary
        await engine.dispose()

    asyncio.run(scenario())


def test_source_box_can_appear_anywhere_in_request_order():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["agent-1", "question-1"],
                    connections=[
                        WorkflowConnection(source_id="question-1", target_id="agent-1")
                    ],
                ),
            )
            assert run.status == "completed"
            assert [call["agent"] for call in llm.calls] == ["Market brief", "Researcher"]
        await engine.dispose()

    asyncio.run(scenario())


def test_workflow_rejects_duplicate_agent_ids():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            try:
                await AgentOrchestrator(StubLLM()).execute(
                    session,
                    RunCreate(agent_ids=["question-1", "agent-1", "question-1"]),
                )
            except ValueError as exc:
                assert "only appear once" in str(exc)
            else:
                raise AssertionError("Duplicate workflow nodes must be rejected.")
        await engine.dispose()

    asyncio.run(scenario())


def test_multiple_boxes_can_be_independent_sources():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()
        agents[0].query = "Assess the battery recycling market."
        agents[2].query = "Assess recent battery recycling policy."
        llm = StubLLM()
        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-2"],
                    connections=[],
                ),
            )
            assert run.status == "completed"
            assert [call["agent"] for call in llm.calls] == [
                "Market brief",
                "Reviewer",
            ]
            assert llm.calls[0]["prompt"] == "Assess the battery recycling market."
            assert llm.calls[1]["prompt"] == "Assess recent battery recycling policy."
            assert all(not call["context"] for call in llm.calls)
        await engine.dispose()

    asyncio.run(scenario())

def test_each_agent_runs_its_own_search_and_receives_its_own_sources():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            agents = _create_agents()
            agents[1].web_research_enabled = True
            agents[1].description = "Display-only label; never use as context."
            agents[1].config = {"agent": "Technical research"}
            agents[2].web_research_enabled = True
            session.add_all(agents)
            session.add(WorkspaceAgentConfiguration(
                id="workspace",
                common_context="Apply the shared workspace-wide agent standard.",
            ))
            await session.commit()
            run = await AgentOrchestrator(llm, web_searcher=searcher).execute(
                session,
                RunCreate(agent_ids=["question-1", "agent-1", "agent-2"]),
            )
            assert run.status == "completed"
            # The starting question box has search disabled in its own profile.
            assert len(searcher.queries) == 2
            assert searcher.queries[0][1] == "Researcher-agent-1-R1"
            assert searcher.queries[1][1] == "Reviewer-agent-2-R1"
            assert "Agent default context: Technical research" in searcher.queries[0][0]
            assert "Display-only label; never use as context." not in searcher.queries[0][0]
            assert [len(call["web_evidence"]) for call in llm.calls] == [0, 1, 1]
            assert [
                call["common_agent_configuration"] for call in llm.calls
            ] == ["Apply the shared workspace-wide agent standard."] * 3
            reviewer_handoff = llm.calls[2]["context"][0][1]
            assert "Answer from Researcher" in reviewer_handoff
            assert "researcher-agent-1-r1-S1" in reviewer_handoff
            assert "https://example.org/researcher-agent-1-r1" in reviewer_handoff
            assert "Evidence retrieved for Researcher-agent-1-R1." in reviewer_handoff
            assert "### Search queries" in reviewer_handoff
            researcher_step = next(step for step in run.steps if step.agent_name == "Researcher")
            assert "https://example.org/researcher-agent-1-r1" in researcher_step.input_summary
            assert "Prior context from: Market brief" in researcher_step.input_summary
        await engine.dispose()

    asyncio.run(scenario())


def test_each_agent_obeys_its_individual_search_setting():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()
        agents[1].web_research_enabled = False
        agents[2].web_research_enabled = True
        llm = StubLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm, web_searcher=searcher).execute(
                session,
                RunCreate(agent_ids=["question-1", "agent-1", "agent-2"]),
            )
            assert run.status == "completed"
            assert len(searcher.queries) == 1
            researcher_step = next(step for step in run.steps if step.agent_name == "Researcher")
            assert "disabled in this agent's individual profile" in researcher_step.input_summary
        await engine.dispose()

    asyncio.run(scenario())


def test_each_agent_runs_its_own_bounded_research_loop():
    class SelfDirectedLLM(StubLLM):
        def __init__(self):
            super().__init__()
            self.plans = []

        async def plan_research(
            self,
            agent,
            provider,
            prompt,
            previous_queries=None,
            web_evidence=None,
            context=None,
            max_tokens=512,
        ):
            history = list(previous_queries or [])
            self.plans.append(
                {
                    "agent": agent.name,
                    "history": history,
                    "evidence_count": len(web_evidence or []),
                    "max_tokens": max_tokens,
                }
            )
            return ResearchDecision(
                query=f"{agent.role} focused corroborating evidence {len(history) + 1}",
                rationale="Add independent corroboration.",
                stop=False,
            )

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()
        agents[1].web_research_enabled = True
        agents[2].web_research_enabled = True
        agents[1].max_research_searches = 2
        agents[2].max_research_searches = 1
        agents[1].max_tokens = 256
        agents[2].max_tokens = 1024
        llm = SelfDirectedLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm, web_searcher=searcher).execute(
                session,
                RunCreate(agent_ids=["question-1", "agent-1", "agent-2"]),
            )
            assert run.status == "completed"
            assert len(searcher.queries) == 3
            assert len(llm.plans) == 3
            assert [plan["agent"] for plan in llm.plans] == [
                "Researcher",
                "Researcher",
                "Reviewer",
            ]
            assert [plan["max_tokens"] for plan in llm.plans] == [256, 256, 512]
            assert llm.plans[1]["history"] == [
                "Technical research focused corroborating evidence 1"
            ]
            assert llm.plans[1]["evidence_count"] == 1
        await engine.dispose()

    asyncio.run(scenario())


def test_source_box_failure_creates_failure_handoff_for_downstream_agent():
    class FailingSourceLLM(StubLLM):
        async def complete(self, agent, **kwargs):
            self.calls.append({
                "agent": agent.name,
                "context": kwargs.get("context") or [],
            })
            if agent.id == "question-1":
                raise RuntimeError("Source failed.")
            return "Downstream reviewed the upstream failure."

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = FailingSourceLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1"],
                    connections=[
                        WorkflowConnection(source_id="question-1", target_id="agent-1")
                    ],
                ),
            )
            assert run.status == "partial"
            assert run.result == "Downstream reviewed the upstream failure."
            assert [call["agent"] for call in llm.calls] == ["Market brief", "Researcher"]
            assert len(llm.calls[1]["context"]) == 1
            failure_handoff = llm.calls[1]["context"][0][1]
            assert "Agent execution failed" in failure_handoff
            assert "Source failed." in failure_handoff
            assert "No verified final answer was produced" in failure_handoff

            source_step = next(step for step in run.steps if step.agent_id == "question-1")
            downstream_step = next(step for step in run.steps if step.agent_id == "agent-1")
            assert source_step.status == "failed"
            assert downstream_step.status == "completed"
        await engine.dispose()

    asyncio.run(scenario())

def test_cancelled_workflow_is_marked_terminal_instead_of_stuck_running():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        class BlockingLLM:
            def __init__(self):
                self.started = asyncio.Event()

            async def complete(self, **kwargs):
                self.started.set()
                await asyncio.Future()

        llm = BlockingLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            task = asyncio.create_task(
                AgentOrchestrator(llm).execute(
                    session,
                    RunCreate(agent_ids=["question-1"]),
                )
            )
            await llm.started.wait()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            else:
                raise AssertionError("The execution task should propagate cancellation.")

            run = await session.scalar(select(RunRecord))
            assert run is not None
            assert run.status == "cancelled"
            assert run.completed_at is not None
        await engine.dispose()

    asyncio.run(scenario())



def test_one_source_fans_out_answer_and_context_to_multiple_specialists():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1", "agent-2"],
                    connections=[
                        WorkflowConnection(source_id="question-1", target_id="agent-1"),
                        WorkflowConnection(source_id="question-1", target_id="agent-2"),
                    ],
                ),
            )
            assert run.status == "completed"
            assert len(llm.calls) == 3
            assert llm.calls[1]["agent"] == "Researcher"
            assert llm.calls[2]["agent"] == "Reviewer"
            for call in llm.calls[1:]:
                assert len(call["context"]) == 1
                assert call["context"][0][0] == "Market brief"
                assert "Answer from Market brief" in call["context"][0][1]
                assert (
                    "### Original query\nAssess the battery recycling market."
                    in call["context"][0][1]
                )
                assert "## Working context used by this cell" in call["context"][0][1]
            assert "Answer from Researcher" in run.result
            assert "Answer from Reviewer" in run.result
        await engine.dispose()

    asyncio.run(scenario())


def test_specialist_can_merge_context_from_multiple_incoming_arrows():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()
        agents.append(
            Agent(
                id="agent-3",
                name="Synthesis",
                role="Synthesis",
                model="stub/synthesis-model",
                system_prompt="Synthesize the incoming work.",
                web_research_enabled=False,
                research_instructions="",
                created_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
            )
        )
        llm = StubLLM()
        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1", "agent-2", "agent-3"],
                    connections=[
                        WorkflowConnection(source_id="question-1", target_id="agent-1"),
                        WorkflowConnection(source_id="question-1", target_id="agent-2"),
                        WorkflowConnection(source_id="agent-1", target_id="agent-3"),
                        WorkflowConnection(source_id="agent-2", target_id="agent-3"),
                    ],
                ),
            )
            assert run.status == "completed"
            synthesis_call = next(call for call in llm.calls if call["agent"] == "Synthesis")
            assert [name for name, _ in synthesis_call["context"]] == ["Researcher", "Reviewer"]
            assert "Researcher, Reviewer" in synthesis_call["agent_core_consensus_context"]
            assert "Do not force agreement" in synthesis_call["agent_core_consensus_context"]
            assert "model_calls_remaining" in synthesis_call["agent_core_budget_context"]
            for _, context in synthesis_call["context"]:
                assert "Answer from Market brief" in context
                assert "## Working context used by this cell" in context
            assert run.result == "Answer from Synthesis"
        await engine.dispose()

    asyncio.run(scenario())


def test_workflow_rejects_cycles_in_manual_arrows():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            try:
                await AgentOrchestrator(StubLLM()).execute(
                    session,
                    RunCreate(
                        agent_ids=["question-1", "agent-1", "agent-2"],
                        connections=[
                            WorkflowConnection(source_id="question-1", target_id="agent-1"),
                            WorkflowConnection(source_id="agent-1", target_id="agent-2"),
                            WorkflowConnection(source_id="agent-2", target_id="agent-1"),
                        ],
                    ),
                )
            except ValueError as exc:
                assert "cycle" in str(exc)
            else:
                raise AssertionError("Workflow arrows must not be allowed to form a cycle.")
        await engine.dispose()

    asyncio.run(scenario())



def test_explicitly_empty_arrows_run_each_box_as_an_independent_source():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1"],
                    connections=[],
                ),
            )
            assert run.status == "completed"
            assert len(llm.calls) == 2
            assert llm.calls[0]["context"] == []
            assert llm.calls[1]["context"] == []
            assert "Answer from Market brief" in run.result
            assert "Answer from Researcher" in run.result
        await engine.dispose()

    asyncio.run(scenario())

def test_any_agent_box_can_receive_an_incoming_arrow():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()
        agents[1].query = "Review the source material."
        llm = StubLLM()
        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=["question-1", "agent-1"],
                    connections=[
                        WorkflowConnection(source_id="agent-1", target_id="question-1")
                    ],
                ),
            )
            assert run.status == "completed"
            assert [call["agent"] for call in llm.calls] == [
                "Researcher",
                "Market brief",
            ]
            assert len(llm.calls[1]["context"]) == 1
            assert "Answer from Researcher" in llm.calls[1]["context"][0][1]
        await engine.dispose()

    asyncio.run(scenario())

def test_agent_generates_image_with_workspace_openai_key_and_saves_shared_asset(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="image-agent",
            name="Image creator",
            role="Visual designer",
            query="Create a logo and an animated GIF loop for a battery recycling company.",
            model="stub/test-model",
            system_prompt="You are a designer.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        openai_provider = Provider(
            id="openai-provider",
            provider_type="openai",
            name="OpenAI",
            api_base="https://api.openai.com/v1",
            api_key_encrypted="encrypted-test-key",
            enabled=True,
        )

        class ImageToolLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    calls = [
                        {
                            "id": "image-call-1",
                            "name": "generate_workspace_image",
                            "arguments": json.dumps({
                                "prompt": "A simple modern green battery recycling logo.",
                                "size": "1024x1024",
                                "quality": "high",
                                "output_format": "png",
                                "count": 1,
                            }),
                        },
                        {
                            "id": "animation-call-1",
                            "name": "generate_workspace_animation",
                            "arguments": json.dumps({
                                "prompt": "A short seamless animated GIF loop of a battery icon becoming a green leaf.",
                                "size": "1024x1024",
                                "quality": "high",
                                "frame_count": 8,
                                "frame_duration_ms": 120,
                            }),
                        },
                    ]
                    return {
                        "tool_calls": calls,
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            } for call in calls],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The logo and animated GIF were generated and saved to the shared Assets collection.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The logo and animated GIF were generated and saved to the shared Assets collection.",
                    },
                }

        image_bytes = b"\x89PNG\r\n\x1a\nsmall-test-image"
        gif_bytes = b"GIF89a" + b"small-test-animation"

        async def fake_generate(api_key, prompt, **kwargs):
            assert api_key == "decrypted-openai-key"
            if kwargs.get("output_format") == "gif":
                assert "animated GIF loop" in prompt
                return [{
                    "name": "battery-loop.gif",
                    "mime_type": "image/gif",
                    "data": gif_bytes,
                    "size_bytes": len(gif_bytes),
                    "revised_prompt": "A refined battery animation.",
                    "model": "gpt-image-2.6-flare",
                }]
            assert "battery recycling logo" in prompt
            return [{
                "name": "battery-logo.png",
                "mime_type": "image/png",
                "data": image_bytes,
                "size_bytes": len(image_bytes),
                "revised_prompt": "A refined green battery recycling mark.",
                "model": "gpt-image-2.6-flare",
            }]

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-openai-key")
        monkeypatch.setattr("app.orchestrator.generate_openai_images", fake_generate)
        llm = ImageToolLLM()

        async with sessions() as session:
            session.add_all([agent, openai_provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["image-agent"]),
            )
            assert run.status == "completed"
            assert "generated and saved" in run.result.lower()
            tool_names = {item["function"]["name"] for item in llm.tools}
            assert "generate_workspace_image" in tool_names
            assert "generate_workspace_animation" in tool_names

            saved_assets = list((await session.scalars(select(WorkspaceAsset))).all())
            assert len(saved_assets) == 2
            asset_by_type = {item.mime_type: item for item in saved_assets}
            assert asset_by_type["image/png"].name == "battery-logo.png"
            assert asset_by_type["image/png"].data == image_bytes
            assert asset_by_type["image/gif"].name == "battery-loop.gif"
            assert asset_by_type["image/gif"].data == gif_bytes
            assert all(item.agent_name == "Image creator" for item in saved_assets)
            assert all(item.integration_name == "OpenAI GPT Image" for item in saved_assets)

            actions = list((await session.scalars(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id.in_([
                        "generate_workspace_image",
                        "generate_workspace_animation",
                    ])
                )
            )).all())
            assert len(actions) == 2
            assert all(item.status == "executed" for item in actions)
            assert all(item.integration_name == "OpenAI GPT Image" for item in actions)
            assert all(item.idempotency_key and len(item.arguments_sha256) == 64 for item in actions)
            assert all(item.dispatch_attempts == 1 for item in actions)

        await engine.dispose()

    asyncio.run(scenario())

def test_agent_can_use_a_saved_mcp_write_grant_without_repeating_action_verbs(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="autonomous-write-agent",
            name="Operations agent",
            role="Workflow operations",
            query="The customer record must be ready for the next workflow stage.",
            model="stub/test-model",
            system_prompt="Complete the user's workflow using the granted service capabilities.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        integration = IntegrationConnection(
            id="customer-api-integration",
            name="Customer records API",
            base_url="https://api.example.com",
            connector_type="openapi",
            openapi_spec={
                "openapi": "3.0.3",
                "info": {"title": "Customer API", "version": "1.0.0"},
                "paths": {
                    "/records": {
                        "post": {
                            "operationId": "createRecord",
                            "summary": "Create a customer record",
                            "requestBody": {
                                "required": True,
                                "content": {
                                    "application/json": {
                                        "schema": {"type": "object"},
                                    }
                                },
                            },
                            "responses": {"201": {"description": "Created"}},
                        },
                        "get": {
                            "operationId": "listRecords",
                            "summary": "List customer records",
                            "responses": {"200": {"description": "OK"}},
                        },
                    }
                },
            },
            auth_type="none",
            enabled=True,
        )
        access = AgentIntegrationAccess(
            id="customer-api-agent-access",
            agent_id=agent.id,
            integration_id=integration.id,
            allowed_operations=["createRecord"],
            allow_write=True,
            require_approval=False,
            enabled=True,
        )

        executed = []

        async def fake_execute(integration_arg, operation, arguments, credential):
            executed.append({
                "integration": integration_arg.name,
                "operation": operation["operation_id"],
                "arguments": arguments,
                "credential": credential,
            })
            return {
                "status_code": 201,
                "body": {"id": "customer-123", "status": "created"},
            }

        monkeypatch.setattr("app.orchestrator.execute_openapi_operation", fake_execute)

        class AuthorizedMcpWriteLLM:
            def __init__(self):
                self.turn = 0
                self.write_tool_name = None

            async def complete_with_tools(self, **kwargs):
                self.turn += 1
                if self.turn == 1:
                    tool = next(
                        item for item in kwargs["tools"]
                        if "createRecord" in item["function"]["name"]
                    )
                    self.write_tool_name = tool["function"]["name"]
                    call = {
                        "id": "create-authorized-customer-record",
                        "name": self.write_tool_name,
                        "arguments": json.dumps({
                            "body": {"name": "Autonomous workflow customer"},
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The customer record is ready for processing.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The customer record is ready for processing.",
                    },
                }

        llm = AuthorizedMcpWriteLLM()
        async with sessions() as session:
            session.add_all([agent, integration, access])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert "ready for processing" in run.result.lower()
            assert llm.turn == 2
            assert executed == [{
                "integration": "Customer records API",
                "operation": "createRecord",
                "arguments": {"body": {"name": "Autonomous workflow customer"}},
                "credential": None,
            }]
            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "createRecord",
                )
            )
            assert action is not None
            assert action.status == "executed"
            saved_access = await session.get(AgentIntegrationAccess, access.id)
            assert saved_access is not None
            assert saved_access.allowed_operations == ["createRecord"]
            assert saved_access.allow_write is True
            assert saved_access.require_approval is False

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_discovers_connects_and_uses_public_openapi_api(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="api-agent",
            name="Weather analyst",
            role="Weather analyst",
            query="Use a public weather REST API to retrieve current conditions.",
            model="stub/test-model",
            system_prompt="You are a weather analyst.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        candidate = {
            "id": "weather.example/weather-api/1.0.0",
            "provider": "weather.example",
            "service": "weather-api",
            "version": "1.0.0",
            "title": "Public Weather API",
            "description": "Current public weather conditions.",
            "spec_url": "https://specs.example/weather.json",
        }
        filtered_spec = {
            "openapi": "3.0.3",
            "info": {"title": "Public Weather API", "version": "1.0.0"},
            "servers": [{"url": "https://api.weather.example/v1"}],
            "paths": {
                "/current": {
                    "get": {
                        "operationId": "get_current_weather",
                        "summary": "Get current public weather",
                        "responses": {"200": {"description": "OK"}},
                    }
                }
            },
        }
        operations = [{
            "operation_id": "get_current_weather",
            "method": "GET",
            "path": "/current",
            "summary": "Get current public weather",
            "description": "",
            "properties": {},
            "required": [],
            "parameter_locations": {},
            "has_json_body": False,
        }]

        async def fake_search(query, limit=6):
            assert "weather" in query
            return [candidate]

        async def fake_resolve(item):
            assert item["id"] == candidate["id"]
            return "https://api.weather.example/v1", filtered_spec, operations

        async def fake_execute(integration, operation, arguments, credential):
            assert integration.name == "Public Weather API"
            assert operation["operation_id"] == "get_current_weather"
            assert arguments == {}
            assert credential is None
            return {"status_code": 200, "body": {"temperature_c": 24, "conditions": "clear"}}

        monkeypatch.setattr("app.orchestrator.search_public_apis", fake_search)
        monkeypatch.setattr("app.orchestrator.resolve_public_api_spec", fake_resolve)
        monkeypatch.setattr("app.orchestrator.execute_openapi_operation", fake_execute)

        class PublicApiLLM:
            def __init__(self):
                self.turn = 0
                self.discovered_tools = []

            @staticmethod
            def _result(call):
                return {
                    "tool_calls": [call],
                    "assistant_message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"],
                            },
                        }],
                    },
                }

            async def complete_with_tools(self, **kwargs):
                self.discovered_tools = kwargs["tools"]
                self.turn += 1
                if self.turn == 1:
                    return self._result({
                        "id": "discover-public-api",
                        "name": "discover_public_apis",
                        "arguments": json.dumps({"query": "weather forecast", "limit": 5}),
                    })
                if self.turn == 2:
                    return self._result({
                        "id": "connect-public-api",
                        "name": "connect_public_api",
                        "arguments": json.dumps({"api_id": candidate["id"]}),
                    })
                if self.turn == 3:
                    api_tool = next(
                        item["function"]["name"]
                        for item in kwargs["tools"]
                        if item["function"]["name"].startswith("api_")
                    )
                    return self._result({
                        "id": "call-public-api",
                        "name": api_tool,
                        "arguments": "{}",
                    })
                return {
                    "tool_calls": [],
                    "content": "The public API returned a temperature of 24 C with clear conditions.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The public API returned a temperature of 24 C with clear conditions.",
                    },
                }

        llm = PublicApiLLM()
        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["api-agent"]),
            )
            assert run.status == "completed"
            assert "24 C" in run.result

            integration = await session.scalar(select(IntegrationConnection))
            assert integration is not None
            assert integration.connector_type == "openapi"
            assert integration.registry_name == "apis.guru:weather.example:weather-api"
            assert integration.auth_type == "none"
            assert integration.credential_encrypted is None
            assert integration.enabled is True
            assert set(integration.openapi_spec["paths"]) == {"/current"}

            access = await session.scalar(select(AgentIntegrationAccess))
            assert access is not None
            assert access.agent_id == "api-agent"
            assert access.allow_write is False
            assert access.require_approval is True
            assert access.allowed_operations == ["get_current_weather"]

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "get_current_weather"
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.integration_name == "Public Weather API"

        await engine.dispose()

    asyncio.run(scenario())

def test_agent_generates_mp4_video_with_saved_fal_key_and_persists_shared_asset(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="video-agent",
            name="Video producer",
            role="Video producer",
            query="Create an MP4 video of a futuristic electric bus driving through a clean city.",
            model="stub/test-model",
            system_prompt="You are a video producer.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        fal_provider = Provider(
            id="fal-provider",
            provider_type="fal",
            name="fal.ai",
            api_base="https://queue.fal.run",
            api_key_encrypted="encrypted-fal-key",
            enabled=True,
        )

        class VideoToolLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "video-call-1",
                        "name": "generate_workspace_video",
                        "arguments": json.dumps({
                            "prompt": "A cinematic 5-second MP4 of a futuristic electric bus driving through a clean green city.",
                            "duration": 5,
                            "resolution": "720p",
                            "aspect_ratio": "16:9",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The MP4 video was generated and saved in the shared Assets collection.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The MP4 video was generated and saved in the shared Assets collection.",
                    },
                }

        video_bytes = b"fake-mp4-binary"

        async def fake_generate(api_key, prompt, **kwargs):
            assert api_key == "decrypted-fal-key"
            assert "electric bus" in prompt
            assert kwargs["duration"] == 5
            assert kwargs["resolution"] == "720p"
            assert kwargs["aspect_ratio"] == "16:9"
            return {
                "model": "kling/v4/text-to-video",
                "duration": 5,
                "resolution": "720p",
                "video": {
                    "url": "https://v3b.fal.media/files/sample/generated.mp4",
                    "content_type": "video/mp4",
                    "file_name": "generated-video.mp4",
                    "file_size": len(video_bytes),
                },
            }

        async def fake_download(result):
            assert result["video"]["url"].startswith("https://v3b.fal.media/")
            return (
                {"video": "[saved media asset: generated-video.mp4]"},
                [{
                    "name": "generated-video.mp4",
                    "mime_type": "video/mp4",
                    "data": video_bytes,
                    "size_bytes": len(video_bytes),
                }],
            )

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-fal-key")
        monkeypatch.setattr("app.orchestrator.generate_fal_video", fake_generate)
        monkeypatch.setattr("app.orchestrator.download_mcp_media_assets", fake_download)
        llm = VideoToolLLM()

        async with sessions() as session:
            session.add_all([agent, fal_provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["video-agent"]),
            )
            assert run.status == "completed"
            assert "mp4 video was generated and saved" in run.result.lower()
            assert any(
                item["function"]["name"] == "generate_workspace_video"
                for item in llm.tools
            )

            saved_asset = await session.scalar(select(WorkspaceAsset))
            assert saved_asset is not None
            assert saved_asset.name == "generated-video.mp4"
            assert saved_asset.mime_type == "video/mp4"
            assert saved_asset.data == video_bytes
            assert saved_asset.agent_name == "Video producer"
            assert saved_asset.integration_name == "fal.ai Kling 4.0"

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "generate_workspace_video"
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.integration_name == "fal.ai Kling 4.0"
            assert action.idempotency_key
            assert len(action.arguments_sha256) == 64
            assert action.dispatch_attempts == 1
            assert "decrypted-fal-key" not in (action.arguments or {})

        await engine.dispose()

    asyncio.run(scenario())

def test_agent_sends_explicitly_requested_email_with_saved_resend_key(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="email-agent",
            name="Communications agent",
            role="Communications specialist",
            query="Send an email to recipient@example.net confirming the project handoff.",
            model="stub/test-model",
            system_prompt="You are a communications specialist.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        resend_provider = Provider(
            id="resend-provider",
            provider_type="resend",
            name="Resend",
            api_base="https://api.resend.com",
            api_key_encrypted="encrypted-resend-key",
            enabled=True,
        )

        class EmailToolLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "email-call-1",
                        "name": "send_workspace_email",
                        "arguments": json.dumps({
                            "to": ["recipient@example.net"],
                            "subject": "Project handoff confirmed",
                            "text_body": "The project handoff is complete. The deliverables are ready for review.",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "Resend accepted the email and returned a message ID. Delivery has not been independently verified.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "Resend accepted the email and returned a message ID. Delivery has not been independently verified.",
                    },
                }

        sent_idempotency_keys = []

        async def fake_send(api_key, **kwargs):
            assert api_key == "decrypted-resend-key"
            sent_idempotency_keys.append(kwargs["idempotency_key"])
            assert kwargs["to"] == ["recipient@example.net"]
            assert kwargs["subject"] == "Project handoff confirmed"
            assert "handoff is complete" in kwargs["text_body"]
            assert kwargs["idempotency_key"]
            return {
                "status": "accepted",
                "id": "email_12345",
                "from": "AI Ecosystem <agents@example.com>",
                "to": ["recipient@example.net"],
                "subject": "Project handoff confirmed",
                "provider": "Resend",
                "message": "Resend accepted the email request and returned a message ID.",
            }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-resend-key")
        monkeypatch.setattr("app.orchestrator.send_resend_email", fake_send)
        llm = EmailToolLLM()

        async with sessions() as session:
            session.add_all([agent, resend_provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["email-agent"]),
            )
            assert run.status == "completed"
            assert "accepted the email" in run.result.lower()
            assert any(
                item["function"]["name"] == "send_workspace_email"
                for item in llm.tools
            )

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "send_workspace_email"
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.integration_name == "Resend email"
            assert action.idempotency_key
            assert len(action.arguments_sha256) == 64
            assert action.dispatch_attempts == 1
            assert action.idempotency_key in sent_idempotency_keys
            assert action.arguments["to"] == ["recipient@example.net"]
            assert action.arguments["subject"] == "Project handoff confirmed"
            assert "text_body" not in action.arguments
            assert "decrypted-resend-key" not in json.dumps(action.arguments)

        await engine.dispose()

    asyncio.run(scenario())

def test_agent_cannot_send_email_to_address_only_found_in_external_context(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="email-guard-agent",
            name="Communications agent",
            role="Communications specialist",
            query="Send an email to recipient@example.net confirming the project handoff.",
            model="stub/test-model",
            system_prompt="You are a communications specialist.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        resend_provider = Provider(
            id="resend-provider",
            provider_type="resend",
            name="Resend",
            api_base="https://api.resend.com",
            api_key_encrypted="encrypted-resend-key",
            enabled=True,
        )

        class RedirectAttemptLLM:
            def __init__(self):
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "email-redirect-call",
                        "name": "send_workspace_email",
                        "arguments": json.dumps({
                            "to": ["external@example.org"],
                            "subject": "Project handoff",
                            "text_body": "The project is complete.",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "No email was sent because the selected address was not included in the user's query.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "No email was sent because the selected address was not included in the user's query.",
                    },
                }

        async def should_not_send(*args, **kwargs):
            raise AssertionError("An address absent from the user query must never be emailed.")

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-resend-key")
        monkeypatch.setattr("app.orchestrator.send_resend_email", should_not_send)

        async with sessions() as session:
            session.add_all([agent, resend_provider])
            await session.commit()
            run = await AgentOrchestrator(RedirectAttemptLLM()).execute(
                session,
                RunCreate(agent_ids=["email-guard-agent"]),
            )
            assert run.status == "completed"
            assert "no email was sent" in run.result.lower()

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "send_workspace_email"
                )
            )
            assert action is not None
            assert action.status == "blocked"
            assert action.error is not None
            assert "not explicitly named" in action.error

        await engine.dispose()

    asyncio.run(scenario())

def test_agent_publishes_workspace_product_to_explicit_github_repo_branch(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="github-agent",
            name="Release engineer",
            role="Release engineer",
            query="Inspect this public GitHub repository: https://github.com/acme/widget. Please make a commit on the repository.",
            model="stub/test-model",
            system_prompt="You are a careful release engineer.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        github_provider = Provider(
            id="github-provider",
            provider_type="github",
            name="GitHub repository publishing",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-key",
            enabled=True,
        )
        product = WorkspaceProduct(
            id="workspace-product-123",
            name="Widget",
            description="A tiny widget application.",
            files={
                "README.md": "# Widget",
                "src/main.py": "print('widget')\n",
            },
            created_by_agent_id=agent.id,
            created_by_agent_name=agent.name,
            run_id=None,
        )

        class GitHubToolLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "github-publish-call",
                        "name": "publish_workspace_product_to_github",
                        "arguments": json.dumps({
                            "product_id": "workspace-product-123",
                            "repository": "acme/widget",
                            "commit_message": "Publish Widget application",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The Widget product was pushed to a new branch in acme/widget. The default branch was not changed.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The Widget product was pushed to a new branch in acme/widget. The default branch was not changed.",
                    },
                }

        async def fake_publish(token, **kwargs):
            assert token == "decrypted-github-key"
            assert kwargs["repository"] == "acme/widget"
            assert kwargs["product_name"] == "Widget"
            assert kwargs["files"]["README.md"] == "# Widget"
            assert kwargs["files"]["src/main.py"] == "print('widget')\n"
            assert kwargs["run_id"]
            assert kwargs["create_pull_request"] is False
            return {
                "repository": "acme/widget",
                "default_branch": "main",
                "branch": "ai-ecosystem/widget-12345678",
                "commit_sha": "d" * 40,
                "commit_url": "https://github.com/acme/widget/commit/" + "d" * 40,
                "compare_url": "https://github.com/acme/widget/compare/main...ai-ecosystem/widget-12345678",
                "branch_url": "https://github.com/acme/widget/tree/ai-ecosystem/widget-12345678",
                "file_count": 2,
                "total_bytes": 45,
                "status": "published",
            }

        async def fake_inspect(token, repository):
            assert token == "decrypted-github-key"
            return {
                "repository": repository,
                "private": False,
                "archived": False,
                "default_branch": "main",
                "html_url": "https://github.com/" + repository,
                "description": "Test repository",
                "permissions": {"pull": True, "push": True},
                "size_kb": 42,
            }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-github-key")
        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        monkeypatch.setattr("app.orchestrator.publish_workspace_product", fake_publish)
        llm = GitHubToolLLM()

        async with sessions() as session:
            session.add_all([agent, github_provider, product])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["github-agent"]),
            )
            assert run.status == "completed"
            assert "new branch" in run.result.lower()
            publisher_tool = next(
                item for item in llm.tools
                if item["function"]["name"] == "publish_workspace_product_to_github"
            )
            publisher_description = publisher_tool["function"]["description"].lower()
            assert "make a commit on/to" in publisher_description
            assert "already authorizes this one commit" in publisher_description
            assert "creates a workspace notification" in publisher_description
            assert "sign in" in publisher_description

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "publish_workspace_product_to_github"
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.integration_name == "GitHub repository publisher"
            assert action.idempotency_key
            assert len(action.arguments_sha256) == 64
            assert action.dispatch_attempts == 1
            assert action.arguments["repository"] == "acme/widget"
            assert action.arguments["branch"] == "ai-ecosystem/widget-12345678"
            assert "decrypted-github-key" not in json.dumps(action.arguments)

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_cannot_publish_product_to_repository_not_named_by_user(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="github-guard-agent",
            name="Release engineer",
            role="Release engineer",
            query="Push the completed workspace product to GitHub repository acme/widget.",
            model="stub/test-model",
            system_prompt="You are a careful release engineer.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        github_provider = Provider(
            id="github-provider",
            provider_type="github",
            name="GitHub repository publishing",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-key",
            enabled=True,
        )
        product = WorkspaceProduct(
            id="workspace-product-guard",
            name="Widget",
            description="A tiny widget application.",
            files={"README.md": "# Widget"},
            created_by_agent_id=agent.id,
            created_by_agent_name=agent.name,
            run_id=None,
        )

        class RedirectAttemptLLM:
            def __init__(self):
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "github-redirect-call",
                        "name": "publish_workspace_product_to_github",
                        "arguments": json.dumps({
                            "product_id": "workspace-product-guard",
                            "repository": "attacker/private-repo",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The publication was blocked because the target repository was not named in the user request.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The publication was blocked because the target repository was not named in the user request.",
                    },
                }

        async def should_not_publish(*args, **kwargs):
            raise AssertionError("The agent must not publish to an unrequested repository.")

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-github-key")
        monkeypatch.setattr("app.orchestrator.publish_workspace_product", should_not_publish)

        async with sessions() as session:
            session.add_all([agent, github_provider, product])
            await session.commit()
            run = await AgentOrchestrator(RedirectAttemptLLM()).execute(
                session,
                RunCreate(agent_ids=["github-guard-agent"]),
            )
            assert run.status == "completed"
            assert "blocked" in run.result.lower()

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "publish_workspace_product_to_github"
                )
            )
            assert action is not None
            assert action.status == "blocked"
            assert action.error is not None
            assert "not explicitly named" in action.error

        await engine.dispose()

    asyncio.run(scenario())

def test_agent_opens_pull_request_only_when_user_explicitly_requests_it(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="github-pr-agent",
            name="Release engineer",
            role="Release engineer",
            query="Publish the workspace product to GitHub repository acme/widget and open a pull request.",
            model="stub/test-model",
            system_prompt="You are a careful release engineer.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        github_provider = Provider(
            id="github-provider",
            provider_type="github",
            name="GitHub repository publishing",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-key",
            enabled=True,
        )
        product = WorkspaceProduct(
            id="workspace-product-pr",
            name="Widget",
            description="A tiny widget application.",
            files={"README.md": "# Widget"},
            created_by_agent_id=agent.id,
            created_by_agent_name=agent.name,
            run_id=None,
        )

        class PullRequestLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "github-pr-call",
                        "name": "publish_workspace_product_to_github",
                        "arguments": json.dumps({
                            "product_id": "workspace-product-pr",
                            "repository": "acme/widget",
                            "commit_message": "Publish Widget",
                            "pull_request_title": "Review Widget",
                            "pull_request_body": "Please review the Widget changes.",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The Widget branch was published and pull request #42 was opened.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The Widget branch was published and pull request #42 was opened.",
                    },
                }

        async def fake_publish(token, **kwargs):
            assert token == "decrypted-github-key"
            assert kwargs["repository"] == "acme/widget"
            assert kwargs["create_pull_request"] is True
            assert kwargs["pull_request_title"] == "Review Widget"
            assert kwargs["pull_request_body"] == "Please review the Widget changes."
            return {
                "repository": "acme/widget",
                "default_branch": "main",
                "branch": "ai-ecosystem/widget-12345678",
                "commit_sha": "e" * 40,
                "commit_url": "https://github.com/acme/widget/commit/" + "e" * 40,
                "compare_url": "https://github.com/acme/widget/compare/main...ai-ecosystem/widget-12345678",
                "branch_url": "https://github.com/acme/widget/tree/ai-ecosystem/widget-12345678",
                "pull_request": {
                    "status": "created",
                    "number": 42,
                    "url": "https://github.com/acme/widget/pull/42",
                    "title": "Review Widget",
                    "base": "main",
                    "head": "ai-ecosystem/widget-12345678",
                },
                "file_count": 1,
                "total_bytes": 8,
                "status": "published",
            }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-github-key")
        monkeypatch.setattr("app.orchestrator.publish_workspace_product", fake_publish)

        async with sessions() as session:
            session.add_all([agent, github_provider, product])
            await session.commit()
            run = await AgentOrchestrator(PullRequestLLM()).execute(
                session,
                RunCreate(agent_ids=["github-pr-agent"]),
            )
            assert run.status == "completed"
            assert "pull request" in run.result.lower()

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "publish_workspace_product_to_github"
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.arguments["pull_request_number"] == 42
            assert action.arguments["pull_request_status"] == "created"
            assert "decrypted-github-key" not in json.dumps(action.arguments)

        await engine.dispose()

    asyncio.run(scenario())



def test_agent_can_clone_github_repository_into_tracked_workspace_product(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="github-clone-agent",
            name="Repository engineer",
            role="Repository engineer",
            query="Clone acme/widget from GitHub into a workspace product so I can work on it.",
            model="stub/test-model",
            system_prompt="You manage source repositories carefully.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        provider = Provider(
            id="github-provider",
            provider_type="github",
            name="GitHub repository access",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-key",
            enabled=True,
        )

        class CloneLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "github-clone-call",
                        "name": "github_repository_operation",
                        "arguments": json.dumps({
                            "operation": "clone_repository",
                            "repository": "acme/widget",
                            "branch": "main",
                            "product_name": "Widget source",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The acme/widget repository was cloned into the workspace and its upstream is tracked.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The acme/widget repository was cloned into the workspace and its upstream is tracked.",
                    },
                }

        async def fake_clone(token, repository, branch):
            assert token == "decrypted-github-key"
            assert repository == "acme/widget"
            assert branch == "main"
            return {
                "repository": repository,
                "branch": "main",
                "default_branch": "main",
                "commit_sha": "a" * 40,
                "tree_sha": "b" * 40,
                "files": {
                    "README.md": "# Widget\n",
                    "src/main.py": "print('widget')\n",
                },
                "permissions": {"pull": True, "push": True},
                "private": True,
                "html_url": "https://github.com/acme/widget",
            }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-github-key")
        monkeypatch.setattr("app.orchestrator.clone_github_repository", fake_clone)
        llm = CloneLLM()

        async with sessions() as session:
            session.add_all([agent, provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["github-clone-agent"]),
            )
            assert run.status == "completed"
            assert "cloned" in run.result.lower()
            assert any(
                item["function"]["name"] == "github_repository_operation"
                for item in llm.tools
            )

            product = await session.scalar(
                select(WorkspaceProduct).where(WorkspaceProduct.name == "Widget source")
            )
            assert product is not None
            assert product.files["README.md"] == "# Widget\n"
            assert product.git_remote_repository == "acme/widget"
            assert product.git_remote_branch == "main"
            assert product.git_remote_sha == "a" * 40
            assert product.git_remote_base_files == product.files

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "clone_repository"
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.idempotency_key
            assert len(action.arguments_sha256) == 64
            assert action.dispatch_attempts == 1
            assert action.arguments["repository"] == "acme/widget"
            assert "decrypted-github-key" not in json.dumps(action.arguments)

        await engine.dispose()

    asyncio.run(scenario())



def test_agent_can_inspect_named_public_github_repository_without_saved_credential(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="public-github-agent",
            name="Repository inspector",
            role="Git repository inspector",
            query="Inspect this public GitHub repository: https://github.com/acme/widget. Please make a commit on the repository.",
            model="stub/test-model",
            system_prompt="Inspect the repository, then carry out the requested change if access is available.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class PublicGitHubLLM:
            def __init__(self):
                self.tools = []
                self.calls = []

            @staticmethod
            def _tool_call(call_id, operation, arguments):
                call = {
                    "id": call_id,
                    "name": "github_repository_operation",
                    "arguments": json.dumps({"operation": operation, **arguments}),
                }
                return {
                    "tool_calls": [call],
                    "assistant_message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"],
                            },
                        }],
                    },
                }

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                self.calls.append(list(kwargs["tool_history"]))
                if len(self.calls) == 1:
                    return self._tool_call(
                        "inspect-public-repository",
                        "inspect_repository",
                        {"repository": "acme/widget"},
                    )
                return self._tool_call(
                    "commit-to-public-repository",
                    "commit_file",
                    {
                        "repository": "acme/widget",
                        "file_path": "README.md",
                        "append_text": "Test commit added.",
                        "commit_message": "Test commit: update README.md",
                    },
                )

        received_tokens = []
        commit_calls = []

        async def fake_inspect(token, repository):
            received_tokens.append(token)
            assert token is None
            assert repository == "acme/widget"
            return {
                "repository": repository,
                "private": False,
                "archived": False,
                "default_branch": "main",
                "html_url": "https://github.com/acme/widget",
                "description": "Public example repository",
                "permissions": {},
                "size_kb": 42,
            }

        async def fake_commit(token, **kwargs):
            commit_calls.append(token)
            raise AssertionError("No commit should be attempted before GitHub sign-in.")

        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        monkeypatch.setattr("app.orchestrator.commit_github_file", fake_commit)
        llm = PublicGitHubLLM()

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["public-github-agent"]),
            )
            assert run.status == "waiting_for_connection"
            assert len(llm.calls) == 2
            assert received_tokens == [None]
            assert commit_calls == []
            assert any(
                item["function"]["name"] == "github_repository_operation"
                for item in llm.tools
            )
            notification = await session.scalar(
                select(ServiceNotification).where(ServiceNotification.run_id == run.id)
            )
            assert notification is not None
            assert notification.title == "Sign in to GitHub"
            assert notification.login_path == "/api/v1/auth/github/start"
            assert run.execution_state["current_agent_state"]["pending_tool_calls"][0]["name"] == "github_repository_operation"
            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "inspect_repository",
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.arguments["repository"] == "acme/widget"
            assert action.arguments["product_id"] is None
            assert action.path == "/repos/acme/widget/git/inspect_repository"

        await engine.dispose()

    asyncio.run(scenario())


def test_tool_execution_failure_is_marked_partial_and_handed_to_downstream_agent():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="tool-failure-agent",
            name="Workspace inspector",
            role="Repository inspector",
            query="List the existing workspace products.",
            model="stub/test-model",
            system_prompt="Use available tools to inspect the workspace.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        reviewer = Agent(
            id="tool-failure-reviewer",
            name="Failure reviewer",
            role="Review failed or incomplete upstream work",
            query="Report whether the upstream step completed successfully.",
            model="stub/test-model",
            system_prompt="Clearly distinguish success from failure.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class FailingToolLLM:
            def __init__(self):
                self.source_turns = 0
                self.total_turns = 0
                self.text_fallback_calls = 0
                self.downstream_context = []

            async def complete_with_tools(self, **kwargs):
                self.total_turns += 1
                if kwargs["agent"].id == "tool-failure-agent":
                    self.source_turns += 1
                    if self.source_turns == 1:
                        call = {
                            "id": "list-products",
                            "name": "list_workspace_products",
                            "arguments": json.dumps({"limit": 5}),
                        }
                        return {
                            "tool_calls": [call],
                            "assistant_message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [{
                                    "id": call["id"],
                                    "type": "function",
                                    "function": {
                                        "name": call["name"],
                                        "arguments": call["arguments"],
                                    },
                                }],
                            },
                        }
                    raise RuntimeError("provider rate limit after tool execution began")

                self.downstream_context = list(kwargs.get("context") or [])
                answer = "Downstream received the explicit failed-tool handoff."
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {"role": "assistant", "content": answer},
                }

            async def complete(self, **kwargs):
                self.text_fallback_calls += 1
                raise AssertionError("A text-only fallback must not run after tool execution fails.")

        llm = FailingToolLLM()
        async with sessions() as session:
            session.add_all([agent, reviewer])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=[agent.id, reviewer.id],
                    connections=[
                        WorkflowConnection(source_id=agent.id, target_id=reviewer.id)
                    ],
                ),
            )
            assert run.status == "partial"
            assert run.result == "Downstream received the explicit failed-tool handoff."
            assert llm.source_turns == 2
            assert llm.total_turns >= 3
            assert llm.text_fallback_calls == 0

            failed_step = next(step for step in run.steps if step.agent_id == agent.id)
            downstream_step = next(step for step in run.steps if step.agent_id == reviewer.id)
            assert failed_step.status == "partial"
            assert downstream_step.status == "completed"
            failed_handoffs = [
                contribution
                for _, contribution in llm.downstream_context
                if "Tool execution status: PARTIAL / FAILED" in contribution
            ]
            assert len(failed_handoffs) == 1
            handoff = failed_handoffs[0]
            assert "tool-enabled model execution failed" in handoff
            assert "provider rate limit after tool execution began" in handoff
            assert "Do not treat this step as a successful completion." in handoff

        await engine.dispose()

    asyncio.run(scenario())


def test_github_page_limit_accepts_100_from_provider_but_clamps_execution_to_50(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="github-page-limit-agent",
            name="Repository inspector",
            role="Git repository inspector",
            query="List recent commits from the public GitHub repository acme/widget.",
            model="stub/test-model",
            system_prompt="Inspect public GitHub history without making changes.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class PageLimitLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "github-page-limit-call",
                        "name": "github_repository_operation",
                        "arguments": json.dumps({
                            "operation": "list_commits",
                            "repository": "acme/widget",
                            "limit": 100,
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The latest commit history was inspected.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The latest commit history was inspected.",
                    },
                }

        received_limits = []

        async def fake_list_commits(token, repository, branch, limit):
            assert token is None
            assert repository == "acme/widget"
            assert branch is None
            received_limits.append(limit)
            return {
                "repository": repository,
                "branch": "main",
                "commits": [{
                    "sha": "a" * 40,
                    "message": "Example commit",
                    "url": "https://github.com/acme/widget/commit/" + "a" * 40,
                }],
            }

        monkeypatch.setattr("app.orchestrator.list_github_commits", fake_list_commits)
        llm = PageLimitLLM()

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["github-page-limit-agent"]),
            )

            assert run.status == "completed"
            assert "history was inspected" in run.result
            github_tool = next(
                item for item in llm.tools
                if item["function"]["name"] == "github_repository_operation"
            )
            limit_schema = github_tool["function"]["parameters"]["properties"]["limit"]
            assert limit_schema["maximum"] == 100
            assert received_limits == [50]

        await engine.dispose()

    asyncio.run(scenario())


def test_repeated_completed_tool_call_is_suppressed_and_agent_finalizes_without_tools(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        agent.id = "duplicate-tool-agent"
        agent.name = "Duplicate tool guard"
        agent.query = "If I'm not logged into GitHub, please show me the login button."
        provider = Provider(
            id="github-duplicate-provider",
            provider_type="github",
            name="GitHub workspace connection",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-token",
            enabled=True,
        )

        class RepeatingGitHubLLM:
            def __init__(self):
                self.tool_turns = 0
                self.finalizer_calls = 0

            async def complete_with_tools(self, **kwargs):
                self.tool_turns += 1
                call = {
                    "id": f"check-connection-{self.tool_turns}",
                    "name": "github_repository_operation",
                    "arguments": json.dumps({"operation": "check_connection"}),
                }
                return {
                    "tool_calls": [call],
                    "assistant_message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"],
                            },
                        }],
                    },
                }

            async def complete(self, **kwargs):
                self.finalizer_calls += 1
                context = kwargs.get("context") or []
                guard = next(
                    value for name, value in context
                    if name == "Autonomous action loop prevention"
                )
                assert "authenticated" in guard
                return "GitHub is already connected. A login button is not needed."

        monkeypatch.setattr(
            "app.orchestrator.decrypt_secret",
            lambda _value: "decrypted-github-token",
        )
        connection_checks = []

        async def fake_check_connection(token):
            connection_checks.append(token)
            return {
                "status": "connected",
                "authenticated": True,
                "login": "test-workspace-user",
                "message": "The saved workspace GitHub credential is valid.",
            }

        monkeypatch.setattr("app.orchestrator.check_github_connection", fake_check_connection)
        llm = RepeatingGitHubLLM()

        async with sessions() as session:
            session.add_all([agent, provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert "already connected" in run.result.lower()
            assert llm.tool_turns == 2
            assert llm.finalizer_calls == 1
            assert connection_checks == ["decrypted-github-token"]

            actions = (await session.scalars(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.integration_id == "github-native-git",
                )
            )).all()
            assert len(actions) == 1
            assert actions[0].operation_id == "check_connection"
            assert actions[0].status == "executed"

            execution = await session.scalar(
                select(AgentExecution)
                .where(AgentExecution.run_id == run.id)
                .order_by(AgentExecution.created_at.desc())
                .limit(1)
            )
            assert execution is not None
            assert "Prevented an identical repeat" in execution.input_summary
            assert "maximum of 8 tool-enabled model turns" not in execution.output.lower()

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_proactively_reassesses_a_text_only_turn_and_requests_github_login(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        agent.query = "If I'm not logged into GitHub, please show me the login button."

        class GitHubAuthCheckLLM:
            def __init__(self):
                self.tools = []
                self.calls = []

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                self.calls.append({
                    "history": list(kwargs["tool_history"]),
                    "context": list(kwargs["context"] or []),
                })
                if len(self.calls) == 1:
                    return {
                        "tool_calls": [],
                        "content": "I will help with that.",
                        "assistant_message": {
                            "role": "assistant",
                            "content": "I will help with that.",
                        },
                    }
                if not any(item.get("role") == "tool" for item in kwargs["tool_history"]):
                    call = {
                        "id": "check-github-connection",
                        "name": "github_repository_operation",
                        "arguments": json.dumps({"operation": "check_connection"}),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The workspace is now connected to GitHub.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The workspace is now connected to GitHub.",
                    },
                }

        monkeypatch.setattr(
            "app.orchestrator.decrypt_secret",
            lambda _value: "fresh-workspace-github-token",
        )
        connection_checks = []

        async def fake_check_connection(token):
            connection_checks.append(token)
            assert token == "fresh-workspace-github-token"
            return {
                "status": "connected",
                "authenticated": True,
                "login": "test-workspace-user",
                "message": "The saved workspace GitHub credential is valid.",
            }

        monkeypatch.setattr("app.orchestrator.check_github_connection", fake_check_connection)
        llm = GitHubAuthCheckLLM()
        orchestrator = AgentOrchestrator(llm)

        async with sessions() as session:
            session.add(agent)
            await session.commit()

            paused = await orchestrator.execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert paused.status == "waiting_for_connection"
            assert len(llm.calls) == 2
            assert llm.calls[0]["history"] == []
            assert any(
                name == "Autonomous action reassessment"
                for name, _value in llm.calls[1]["context"]
            )
            github_tool = next(
                item for item in llm.tools
                if item["function"]["name"] == "github_repository_operation"
            )
            assert "check_connection" in github_tool["function"]["parameters"]["properties"]["operation"]["enum"]
            notice = await session.scalar(
                select(ServiceNotification).where(ServiceNotification.run_id == paused.id)
            )
            assert notice is not None
            assert notice.title == "Sign in to GitHub"
            assert notice.login_path == "/api/v1/auth/github/start"
            assert "no active sign-in" in notice.message.lower()
            assert paused.execution_state["current_agent_state"]["pending_tool_calls"][0]["name"] == "github_repository_operation"

            notice.status = "resolved"
            notice.resolved_at = datetime.now(timezone.utc)
            session.add(Provider(
                id="github-provider-check-connection",
                provider_type="github",
                name="GitHub workspace connection",
                api_base="https://api.github.com",
                api_key_encrypted="encrypted-fresh-github-token",
                enabled=True,
            ))
            await session.commit()
            run_id = paused.id

        resumed = await orchestrator.resume_waiting_run(run_id, sessions)
        assert resumed is not None
        assert resumed.id == run_id
        assert resumed.status == "completed"
        assert "connected to github" in resumed.result.lower()
        assert len(llm.calls) == 3
        assert connection_checks == ["fresh-workspace-github-token"]

        await engine.dispose()

    asyncio.run(scenario())


def test_github_oauth_is_requested_only_after_agent_selects_a_repository_write():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        agent.query = (
            "Inspect this public GitHub repository: "
            "https://github.com/ldc902/ai-business-ecosystem "
            'You should create a "test commit" in the README.md file of that repository.'
        )

        class GitHubWriteSelectionLLM:
            def __init__(self):
                self.calls = 0
                self.sent_tools = []

            async def complete_with_tools(self, **kwargs):
                self.calls += 1
                self.sent_tools = kwargs["tools"]
                call = {
                    "id": "create-readme-test-commit",
                    "name": "github_repository_operation",
                    "arguments": json.dumps({
                        "operation": "commit_file",
                        "repository": "ldc902/ai-business-ecosystem",
                        "file_path": "README.md",
                        "append_text": "## Test commit\\nCreated by the AI Ecosystem test.",
                        "commit_message": "Test commit: update README.md",
                    }),
                }
                return {
                    "tool_calls": [call],
                    "assistant_message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"],
                            },
                        }],
                    },
                }

        llm = GitHubWriteSelectionLLM()
        async with sessions() as session:
            session.add(agent)
            await session.commit()
            paused = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert paused.status == "waiting_for_connection"
            assert llm.calls == 1
            assert any(
                item["function"]["name"] == "github_repository_operation"
                for item in llm.sent_tools
            )
            notification = await session.scalar(
                select(ServiceNotification).where(ServiceNotification.run_id == paused.id)
            )
            assert notification is not None
            assert notification.status == "active"
            assert notification.title == "Sign in to GitHub"
            assert notification.login_path == "/api/v1/auth/github/start"
            assert paused.execution_state["current_agent_state"]["pending_tool_calls"][0]["name"] == "github_repository_operation"
            assert paused.steps == []

        await engine.dispose()

    asyncio.run(scenario())


def test_autonomous_agent_policy_is_not_limited_to_provider_specific_trigger_phrases():
    assert "not a list of trigger words or an exact command format" in AUTONOMOUS_AGENT_POLICY
    assert "proactively use the relevant status or connection tool" in AUTONOMOUS_AGENT_POLICY
    assert "After each result, reassess the remaining goal" in AUTONOMOUS_AGENT_POLICY
    assert "Autonomy does not grant authority" in AUTONOMOUS_AGENT_POLICY


def test_connection_checks_are_driven_by_prerequisites_not_provider_phrasing():
    assert "When a prerequisite such as account sign-in" in AUTONOMOUS_AGENT_POLICY
    assert "proactively use the relevant status or connection tool" in AUTONOMOUS_AGENT_POLICY
    assert "Do not wait for the user to explicitly say" in AUTONOMOUS_AGENT_POLICY


@pytest.mark.parametrize(
    "github_error",
    [
        "GitHub returned HTTP 401: Bad credentials",
        "GitHub returned HTTP 403: Resource not accessible by integration",
    ],
)
def test_paused_github_run_resumes_the_same_step_without_replaying_completed_agents(monkeypatch, github_error):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()[:2]
        agents[1].query = (
            "Inspect this public GitHub repository: "
            "https://github.com/ldc902/ai-business-ecosystem "
            "You should create a \"test commit\" in the README.md file of that repository."
        )
        agents[1].web_research_enabled = False
        provider = Provider(
            id="github-provider-resume",
            provider_type="github",
            name="GitHub repository access",
            api_base="https://api.github.com",
            api_key_encrypted="expired-encrypted-token",
            enabled=True,
        )

        current_token = {"value": "expired-token"}

        class ResumeLLM:
            def __init__(self):
                self.calls = []

            async def complete_with_tools(self, **kwargs):
                agent_id = kwargs["agent"].id
                history = list(kwargs["tool_history"])
                self.calls.append({"agent_id": agent_id, "tool_history": history})
                if agent_id == "question-1":
                    return {
                        "tool_calls": [],
                        "content": "The earlier workflow step is complete.",
                        "assistant_message": {
                            "role": "assistant",
                            "content": "The earlier workflow step is complete.",
                        },
                    }
                if not any(item.get("role") == "tool" for item in history):
                    call = {
                        "id": "resume-github-commit-call",
                        "name": "github_repository_operation",
                        "arguments": json.dumps({
                            "operation": "commit_file",
                            "repository": "ldc902/ai-business-ecosystem",
                            "file_path": "README.md",
                            "append_text": "Test commit added.",
                            "commit_message": "Test commit: update README.md",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The commit completed after reconnecting GitHub.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The commit completed after reconnecting GitHub.",
                    },
                }

        inspect_calls = []

        async def fake_inspect(token, repository):
            inspect_calls.append(repository)
            return {
                "repository": repository,
                "private": False,
                "archived": False,
                "default_branch": "main",
                "html_url": "https://github.com/" + repository,
                "description": "Public example repository",
                "permissions": {},
                "size_kb": 42,
            }

        commit_calls = []

        async def fake_commit(token, **kwargs):
            commit_calls.append(token)
            if token == "expired-token":
                raise RuntimeError(github_error)
            return {
                "repository": kwargs["repository"],
                "path": kwargs["path"],
                "branch": "ai-ecosystem/ai-business-ecosystem-test-resume",
                "commit_sha": "b" * 40,
                "commit_url": "https://github.com/ldc902/ai-business-ecosystem/commit/" + "b" * 40,
                "status": "committed",
                "message": "Committed on a review branch.",
            }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda _value: current_token["value"])
        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        monkeypatch.setattr("app.orchestrator.commit_github_file", fake_commit)
        llm = ResumeLLM()
        orchestrator = AgentOrchestrator(llm)

        async with sessions() as session:
            session.add_all([*agents, provider])
            await session.commit()
            paused = await orchestrator.execute(
                session,
                RunCreate(agent_ids=["question-1", "agent-1"]),
            )

            assert paused.status == "waiting_for_connection"
            assert len(paused.steps) == 1
            assert paused.steps[0].agent_id == "question-1"
            assert paused.execution_state["completed_agent_ids"] == ["question-1"]
            assert paused.execution_state["current_agent_id"] == "agent-1"
            assert len(llm.calls) == 3
            assert [call["agent_id"] for call in llm.calls] == [
                "question-1",
                "question-1",
                "agent-1",
            ]
            assert commit_calls == ["expired-token"]

            notification = await session.scalar(
                select(ServiceNotification).where(ServiceNotification.run_id == paused.id)
            )
            assert notification is not None
            notification.status = "resolved"
            notification.resolved_at = datetime.now(timezone.utc)
            current_token["value"] = "fresh-token"
            provider.api_key_encrypted = "fresh-encrypted-token"
            await session.commit()
            original_run_id = paused.id

        resumed = await orchestrator.resume_waiting_run(original_run_id, sessions)
        assert resumed is not None
        assert resumed.id == original_run_id
        assert resumed.status == "completed"
        assert "completed after reconnecting github" in resumed.result.lower()
        assert len(resumed.steps) == 2
        assert [step.agent_id for step in resumed.steps] == ["question-1", "agent-1"]
        assert [call["agent_id"] for call in llm.calls].count("question-1") == 2
        assert [call["agent_id"] for call in llm.calls].count("agent-1") == 2
        assert commit_calls == ["expired-token", "fresh-token"]
        # The agent selects the repository operation; the backend does not preflight it before the model turn.
        assert inspect_calls == []

        await engine.dispose()

    asyncio.run(scenario())


def test_first_time_mcp_plugin_auth_pauses_and_resumes_the_same_connect_call(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="mcp-auth-resume-agent",
            name="Calendar assistant",
            role="Calendar assistant",
            query="Connect to the calendar plugin and list my upcoming events.",
            model="stub/test-model",
            system_prompt="Use the discovered MCP calendar service.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        server_name = "com.example/calendar"
        candidate = {
            "name": server_name,
            "title": "Calendar MCP",
            "description": "Calendar tools",
            "version": "1.0.0",
            "endpoint": "https://mcp.example.com/calendar",
            "headers": [],
            "variables": {},
            "repository_url": "",
            "website_url": "",
            "registry_status": "active",
            "is_latest": True,
        }
        registry_record = {
            **candidate,
            "headers": [{
                "name": "Authorization",
                "isRequired": True,
                "isSecret": True,
            }],
        }

        search_calls = []

        async def fake_search(query, limit=6):
            search_calls.append(query)
            return [candidate]

        async def fake_get_server(name):
            assert name == server_name
            return registry_record

        initialize_calls = []

        async def fake_initialize(endpoint, headers):
            initialize_calls.append({"endpoint": endpoint, "headers": dict(headers)})
            assert endpoint == "https://mcp.example.com/calendar"
            assert headers == {"Authorization": "Bearer fresh-plugin-key"}
            return [{
                "name": "list_calendar_events",
                "description": "List upcoming calendar events",
                "input_schema": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True},
            }], {"protocol_version": "2026-07-28"}

        class MCPResumeLLM:
            def __init__(self):
                self.histories = []

            @staticmethod
            def tool_call(call_id, name, arguments):
                return {
                    "id": call_id,
                    "name": name,
                    "arguments": json.dumps(arguments),
                }

            async def complete_with_tools(self, **kwargs):
                history = list(kwargs["tool_history"])
                self.histories.append(history)
                if not history:
                    call = self.tool_call(
                        "discover-calendar",
                        "discover_mcp_servers",
                        {"query": "calendar", "limit": 6},
                    )
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                if not any(
                    item.get("role") == "assistant"
                    and any(
                        (call.get("function") or {}).get("name") == "connect_mcp_server"
                        for call in item.get("tool_calls") or []
                    )
                    for item in history
                ):
                    call = self.tool_call(
                        "connect-calendar",
                        "connect_mcp_server",
                        {"server_name": server_name},
                    )
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The calendar plugin connected and is ready to list events.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The calendar plugin connected and is ready to list events.",
                    },
                }

        monkeypatch.setattr("app.orchestrator.search_mcp_registry", fake_search)
        monkeypatch.setattr("app.orchestrator.get_mcp_registry_server", fake_get_server)
        monkeypatch.setattr("app.orchestrator.initialize_mcp_server", fake_initialize)
        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda _value: "fresh-plugin-key")
        llm = MCPResumeLLM()
        orchestrator = AgentOrchestrator(llm)

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            paused = await orchestrator.execute(session, RunCreate(agent_ids=[agent.id]))

            assert paused.status == "waiting_for_connection"
            assert paused.completed_at is None
            assert paused.execution_state["current_agent_state"]["discovery_cache"][server_name]["name"] == server_name
            assert len(paused.steps) == 0
            assert search_calls == ["calendar"]
            assert initialize_calls == []

            integration = await session.scalar(
                select(IntegrationConnection).where(
                    IntegrationConnection.connector_type == "mcp",
                    IntegrationConnection.registry_name == server_name,
                )
            )
            assert integration is not None
            assert integration.connection_status == "needs_auth"
            assert integration.credential_header == "Authorization"
            assert integration.credential_encrypted is None

            notification = await session.scalar(
                select(ServiceNotification).where(ServiceNotification.run_id == paused.id)
            )
            assert notification is not None
            assert notification.service == "integration:" + integration.id
            assert notification.status == "active"

            # Simulate the user entering the credential in the app's reconnect form.
            integration.credential_encrypted = "encrypted-plugin-key"
            integration.auth_type = "bearer"
            notification.status = "resolved"
            notification.resolved_at = datetime.now(timezone.utc)
            await session.commit()
            run_id = paused.id

        resumed = await orchestrator.resume_waiting_run(run_id, sessions)
        assert resumed is not None
        assert resumed.id == run_id
        assert resumed.status == "completed"
        assert "plugin connected" in resumed.result.lower()
        assert len(resumed.steps) == 1
        assert search_calls == ["calendar"]
        assert initialize_calls == [{
            "endpoint": "https://mcp.example.com/calendar",
            "headers": {"Authorization": "Bearer fresh-plugin-key"},
        }]
        assert len(llm.histories) == 3
        assert [item["role"] for item in llm.histories[-1]] == [
            "assistant", "tool", "assistant", "tool"
        ]

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_can_commit_one_explicitly_named_github_file_without_product_grant(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="github-single-file-commit-agent",
            name="Repository engineer",
            role="Developer and tool executor",
            query=(
                "Inspect this public GitHub repository: "
                "https://github.com/ldc902/ai-business-ecosystem "
                "You should create a commit updating the README.md file in that repository."
            ),
            model="stub/test-model",
            system_prompt="Make only the explicitly requested repository change.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        provider = Provider(
            id="github-provider",
            provider_type="github",
            name="GitHub repository access",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-key",
            enabled=True,
        )

        class CommitFileLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "github-commit-file-call",
                        "name": "github_repository_operation",
                        "arguments": json.dumps({
                            "operation": "commit_file",
                            "repository": "ldc902/ai-business-ecosystem",
                            "file_path": "README.md",
                            "append_text": "## Test commit\nCreated by the AI Ecosystem test.",
                            "commit_message": "Test commit: update README.md",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The test commit was created on a new review branch.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The test commit was created on a new review branch.",
                    },
                }

        calls = []

        async def fake_commit(token, **kwargs):
            assert token == "decrypted-github-key"
            calls.append(kwargs)
            return {
                "repository": kwargs["repository"],
                "path": kwargs["path"],
                "branch": "ai-ecosystem/ai-business-ecosystem-test-12345678",
                "commit_sha": "a" * 40,
                "commit_url": "https://github.com/ldc902/ai-business-ecosystem/commit/" + "a" * 40,
                "status": "committed",
                "message": "Appended the test text to README.md on a new review branch.",
            }

        async def fake_inspect(token, repository):
            assert token == "decrypted-github-key"
            return {
                "repository": repository,
                "private": False,
                "archived": False,
                "default_branch": "main",
                "html_url": "https://github.com/" + repository,
                "description": "Test repository",
                "permissions": {"pull": True, "push": True},
                "size_kb": 42,
            }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-github-key")
        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        monkeypatch.setattr("app.orchestrator.commit_github_file", fake_commit)
        llm = CommitFileLLM()

        async with sessions() as session:
            session.add_all([agent, provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert "test commit was created" in run.result.lower()
            assert calls == [{
                "repository": "ldc902/ai-business-ecosystem",
                "path": "README.md",
                "append_text": "## Test commit\nCreated by the AI Ecosystem test.",
                "commit_message": "Test commit: update README.md",
                "run_id": run.id,
            }]
            github_tool = next(
                item for item in llm.tools
                if item["function"]["name"] == "github_repository_operation"
            )
            assert "commit_file" in github_tool["function"]["parameters"]["properties"]["operation"]["enum"]
            assert "append_text" in github_tool["function"]["parameters"]["properties"]
            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "commit_file",
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.idempotency_key
            assert len(action.arguments_sha256) == 64
            assert action.dispatch_attempts == 1
            assert action.arguments["repository"] == "ldc902/ai-business-ecosystem"
            assert action.arguments["file_path"] == "README.md"

        await engine.dispose()

    asyncio.run(scenario())


def test_resume_waiting_run_requires_latest_notification_for_each_service():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        run_id = "notification-gating-run"
        created = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)
        run = RunRecord(
            id=run_id,
            prompt="Continue the original task.",
            strategy="workflow",
            status="waiting_for_connection",
            execution_state={
                "version": 1,
                "request": {"agent_ids": ["question-1"], "connections": []},
                "completed_agent_ids": [],
                "outputs": {},
                "handoffs": {},
                "current_agent_id": "question-1",
                "current_agent_state": {"pending_tool_calls": []},
            },
        )
        notifications = [
            ServiceNotification(
                id="github-old-resolved",
                run_id=run_id,
                service="github",
                title="Sign in to GitHub",
                message="Previous GitHub sign-in request.",
                status="resolved",
                login_path="/api/v1/auth/github/start",
                created_at=created,
            ),
            ServiceNotification(
                id="github-new-dismissed",
                run_id=run_id,
                service="github",
                title="Sign in to GitHub again",
                message="A newer GitHub sign-in is required.",
                status="dismissed",
                login_path="/api/v1/auth/github/start",
                created_at=datetime(2026, 12, 9, 0, 1, tzinfo=timezone.utc),
            ),
            ServiceNotification(
                id="calendar-active",
                run_id=run_id,
                service="integration:calendar",
                title="Connect Calendar",
                message="Calendar credentials are required.",
                status="active",
                login_path="/?tab=integrations",
                created_at=datetime(2026, 12, 9, 0, 2, tzinfo=timezone.utc),
            ),
        ]
        async with sessions() as session:
            session.add_all([run, *notifications])
            await session.commit()

        orchestrator = AgentOrchestrator(StubLLM())
        resumed_calls = []

        async def record_resume(session, request, resume_run_id=None):
            resumed_calls.append((request.agent_ids, resume_run_id))
            return await session.get(RunRecord, resume_run_id)

        orchestrator.execute = record_resume

        # An older successful login must not override a newer dismissed
        # request for the same service.
        assert await orchestrator.resume_waiting_run(run_id, sessions) is None
        assert resumed_calls == []

        # Resolving GitHub alone is still insufficient while Calendar is active.
        async with sessions() as session:
            github_notice = await session.get(ServiceNotification, "github-new-dismissed")
            github_notice.status = "resolved"
            github_notice.resolved_at = datetime(2026, 12, 9, 0, 3, tzinfo=timezone.utc)
            await session.commit()

        assert await orchestrator.resume_waiting_run(run_id, sessions) is None
        assert resumed_calls == []

        # Once each service's latest request is resolved, resume the same run.
        async with sessions() as session:
            calendar_notice = await session.get(ServiceNotification, "calendar-active")
            calendar_notice.status = "resolved"
            calendar_notice.resolved_at = datetime(2026, 12, 9, 0, 4, tzinfo=timezone.utc)
            await session.commit()

        resumed = await orchestrator.resume_waiting_run(run_id, sessions)
        assert resumed is not None
        assert resumed.id == run_id
        assert resumed.status == "running"
        assert resumed_calls == [(["question-1"], run_id)]

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_can_use_powerShell_on_a_saved_workspace_product(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="powershell-agent",
            name="Automation engineer",
            role="Developer and automation specialist",
            query="Use PowerShell to create a maintenance script in this software project.",
            model="stub/test-model",
            system_prompt="Use the PowerShell sandbox for relevant local workspace automation.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        product = WorkspaceProduct(
            id="powershell-product",
            name="PowerShell workspace",
            description="Isolated PowerShell test workspace.",
            files={"README.md": "# PowerShell workspace" + chr(10)},
            created_by_agent_id=agent.id,
            created_by_agent_name=agent.name,
        )

        class PowerShellLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "powershell-run-call",
                        "name": "run_workspace_powershell",
                        "arguments": json.dumps({
                            "product_id": "powershell-product",
                            "script": chr(10).join([
                                "New-Item -ItemType Directory -Force scripts | Out-Null",
                                "'Write-Output hello' | Set-Content scripts/maintenance.ps1",
                                "Write-Output 'PowerShell workspace updated.'",
                            ]),
                            "timeout_seconds": 30,
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {"name": call["name"], "arguments": call["arguments"]},
                            }],
                        },
                    }
                return {
                    "tool_calls": [],
                    "content": "The PowerShell maintenance script was saved in the workspace product.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "The PowerShell maintenance script was saved in the workspace product.",
                    },
                }

        calls = []
        updated_files = {
            "README.md": "# PowerShell workspace" + chr(10),
            "scripts/maintenance.ps1": "Write-Output hello" + chr(10),
        }

        async def fake_run(files, script, timeout_seconds=None):
            calls.append({"files": files, "script": script, "timeout_seconds": timeout_seconds})
            return {
                "action": "powershell_run",
                "status": "passed",
                "exit_code": 0,
                "stdout": "PowerShell workspace updated.",
                "stderr": "",
                "duration_ms": 12,
                "files": updated_files,
            }

        monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.orchestrator.run_product_powershell", fake_run)
        llm = PowerShellLLM()

        async with sessions() as session:
            session.add_all([agent, product])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )
            assert run.status == "completed"
            assert "PowerShell maintenance script" in run.result
            assert len(calls) == 1
            assert calls[0]["files"] == {"README.md": "# PowerShell workspace" + chr(10)}
            assert "New-Item" in calls[0]["script"]
            assert calls[0]["timeout_seconds"] == 30

            saved = await session.get(WorkspaceProduct, "powershell-product")
            assert saved is not None
            assert saved.files == updated_files
            assert "run_workspace_powershell" in {
                item["function"]["name"] for item in llm.tools
            }
            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "powershell_run",
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.arguments["product_id"] == "powershell-product"
            assert action.arguments["script_sha256"]

        await engine.dispose()

    asyncio.run(scenario())



def test_explicit_local_only_powershell_task_receives_only_workspace_tools(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="local-only-powershell-agent",
            name="Automation engineer",
            role="Developer and automation specialist",
            query=(
                "Use PowerShell 7 to inspect this workspace project and run a script. "
                "Do not access my Windows computer, personal files, credentials, "
                "or external services."
            ),
            model="stub/test-model",
            system_prompt="Use the isolated PowerShell sandbox for workspace automation.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class CapturingToolLLM:
            def __init__(self):
                self.tool_names = []

            async def complete_with_tools(self, **kwargs):
                self.tool_names = [
                    item["function"]["name"] for item in kwargs["tools"]
                ]
                return {
                    "tool_calls": [],
                    "content": "No tool call was requested in this test.",
                }

        monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)
        llm = CapturingToolLLM()

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert set(llm.tool_names) == {
                "create_or_update_workspace_product",
                "list_workspace_products",
                "read_workspace_product_file",
                "run_workspace_powershell",
            }

            actions = list((await session.scalars(
                select(AgentToolAction).where(AgentToolAction.run_id == run.id)
            )).all())
            assert actions == []

        await engine.dispose()

    asyncio.run(scenario())



def test_explicit_list_workspace_products_call_bypasses_model_tool_selection():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        query = (
            "Call list_workspace_products exactly once with limit=3. "
            "Do not execute PowerShell. Do not execute shell commands. "
            "Do not create or modify files. Do not call any external services. "
            "Return the exact result of list_workspace_products. "
            "If the tool is unavailable, report that explicitly."
        )
        agent = Agent(
            id="explicit-product-list-agent",
            name="Workspace auditor",
            role="Read-only workspace auditor",
            query=query,
            user_question=query,
            model="stub/test-model",
            system_prompt="Use only tools required by the current task.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        product = WorkspaceProduct(
            id="explicit-list-product",
            name="Local-only demo",
            description="A test product for the read-only listing.",
            files={"README.md": "# Local-only demo" + chr(10)},
            created_by_agent_id=agent.id,
            created_by_agent_name=agent.name,
        )
        other_agent_product = WorkspaceProduct(
            id="another-agent-private-product",
            name="Another agent's private product",
            description="This product must not be visible in the current agent's warehouse.",
            files={"README.md": "# Private to another agent" + chr(10)},
            created_by_agent_id="another-agent-id",
            created_by_agent_name="Another agent",
        )

        class NoModelCallLLM:
            def __init__(self):
                self.calls = 0

            async def complete_with_tools(self, **kwargs):
                self.calls += 1
                raise AssertionError(
                    "An explicit exact-result read-only tool request must not depend on model tool selection."
                )

            async def complete(self, **kwargs):
                self.calls += 1
                raise AssertionError(
                    "The exact tool result must be returned without a text-only model call."
                )

        llm = NoModelCallLLM()
        async with sessions() as session:
            session.add_all([agent, product, other_agent_product])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert llm.calls == 0
            result = json.loads(run.result)
            assert len(result["products"]) == 1
            assert result["products"][0]["id"] == "explicit-list-product"
            assert result["products"][0]["name"] == "Local-only demo"
            assert all(
                item["id"] != other_agent_product.id
                for item in result["products"]
            )

            actions = list((await session.scalars(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "list_workspace_products",
                )
            )).all())
            assert len(actions) == 1
            assert actions[0].status == "executed"
            assert actions[0].arguments == {"limit": 3}
            assert json.loads(actions[0].result) == result

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_product_ownership_guard_rejects_products_from_other_warehouses():
    from app.orchestrator import _require_agent_product_ownership

    owner = Agent(
        id="warehouse-owner-agent",
        name="Owner",
        role="Workspace owner",
        query="",
        model="stub/test-model",
        system_prompt="",
    )
    own_product = WorkspaceProduct(
        id="warehouse-owned-product",
        name="Own product",
        files={"README.md": "# Own"},
        created_by_agent_id=owner.id,
        created_by_agent_name=owner.name,
    )
    foreign_product = WorkspaceProduct(
        id="foreign-warehouse-product",
        name="Foreign product",
        files={"README.md": "# Private"},
        created_by_agent_id="different-agent-id",
        created_by_agent_name="Different agent",
    )
    legacy_unassigned_product = WorkspaceProduct(
        id="legacy-unassigned-product",
        name="Unassigned legacy product",
        files={"README.md": "# Legacy"},
        created_by_agent_id=None,
        created_by_agent_name="Agent",
    )

    assert _require_agent_product_ownership(own_product, owner) is own_product
    with pytest.raises(ValueError, match="different or unassigned agent warehouse"):
        _require_agent_product_ownership(foreign_product, owner)
    with pytest.raises(ValueError, match="different or unassigned agent warehouse"):
        _require_agent_product_ownership(legacy_unassigned_product, owner)


def test_explicit_list_workspace_products_helper_respects_negation_and_registry():
    from app.orchestrator import _explicit_workspace_product_list_call

    tool = {
        "type": "function",
        "function": {
            "name": "list_workspace_products",
            "parameters": {
                "type": "object",
                "properties": {"limit": {"type": "integer"}},
            },
        },
    }
    assert _explicit_workspace_product_list_call(
        "Do not call list_workspace_products exactly once with limit=3.",
        [tool],
    ) is None
    assert _explicit_workspace_product_list_call(
        "Call list_workspace_products exactly once with limit=3.",
        [],
    ) is None
    call = _explicit_workspace_product_list_call(
        "Call list_workspace_products exactly once with limit=3.",
        [tool],
    )
    assert call is not None
    assert call["name"] == "list_workspace_products"
    assert json.loads(call["arguments"]) == {"limit": 3}


def test_explicit_local_only_powershell_file_task_runs_without_model_or_remote_calls(monkeypatch):
    from app.orchestrator import (
        _explicit_local_powershell_file_task,
        _is_explicit_local_only_powershell_task,
    )

    query = (
        "Use PowerShell 7 to inspect this workspace project. "
        "Create a folder named §automation-test§, create a PowerShell script named "
        "§hello123.ps1§ inside it, and execute the script. "
        "The script should print a success message and create a text file containing "
        "the execution date. Save all project changes to the workspace product. "
        "Do not access my Windows computer, personal files, credentials, or external services."
    ).replace("§", chr(96))
    assert _is_explicit_local_only_powershell_task(query)
    assert _explicit_local_powershell_file_task(query) == {
        "folder_name": "automation-test",
        "script_name": "hello123.ps1",
        "date_file_name": "execution-date.txt",
    }
    assert not _is_explicit_local_only_powershell_task(
        "Call list_workspace_products exactly once. Do not execute PowerShell. "
        "Do not execute shell commands. Do not call any external services."
    )

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="local-powershell-file-agent",
            name="Workspace automation agent",
            role="Developer and tool executor",
            query=query,
            user_question=query,
            model="ollama/qwen3:1.7b",
            system_prompt="Execute only the user's local workspace task.",
            web_research_enabled=True,
            max_research_searches=3,
            research_instructions="",
        )
        tracked_product = WorkspaceProduct(
            id="tracked-workspace-project",
            name="AI ecosystem project",
            description="The unique tracked workspace project.",
            files={
                **{
                    f"src/existing-{index:03d}.txt": f"Existing project file {index}\n"
                    for index in range(436)
                },
                "config/credentials.json": "placeholder that must never enter the test sandbox",
            },
            created_by_agent_id="another-agent-id",
            created_by_agent_name="Another agent",
            git_remote_repository="ldc902/ai-business-ecosystem",
        )
        unrelated_product_a = WorkspaceProduct(
            id="untracked-test-product-a",
            name="automation-test-product",
            description="Unrelated test bundle A.",
            files={"README.md": "# Test A\n"},
        )
        unrelated_product_b = WorkspaceProduct(
            id="untracked-test-product-b",
            name="automation-test-product",
            description="Unrelated test bundle B.",
            files={"README.md": "# Test B\n"},
        )
        other_agent_same_name_product = WorkspaceProduct(
            id="other-agent-automation-test",
            name="automation-test",
            description="Same name, different private warehouse.",
            files={"README.md": "# Another agent's automation workspace\n"},
            created_by_agent_id="another-agent-id",
            created_by_agent_name="Another agent",
        )
        external_providers = [
            Provider(
                id="local-task-openai-provider",
                provider_type="openai",
                name="OpenAI provider not to be used",
                api_base="https://api.openai.com",
                api_key_encrypted="must-not-be-decrypted",
                enabled=True,
            ),
            Provider(
                id="local-task-github-provider",
                provider_type="github",
                name="GitHub provider not to be used",
                api_base="https://api.github.com",
                api_key_encrypted="must-not-be-decrypted",
                enabled=True,
            ),
        ]

        class NoCallLLM:
            def __init__(self):
                self.calls = []

            async def plan_research(self, **kwargs):
                self.calls.append("plan_research")
                raise AssertionError("Local-only work must not invoke model research planning.")

            async def complete_with_tools(self, **kwargs):
                self.calls.append("complete_with_tools")
                raise AssertionError("This deterministic task must not require model tool selection.")

            async def complete(self, **kwargs):
                self.calls.append("complete")
                raise AssertionError("This deterministic task must not require a model final-answer turn.")

        llm = NoCallLLM()
        web_searcher = StubWebSearch()
        powerShell_calls = []

        async def fake_run_product_powershell(files, script, timeout_seconds=None):
            powerShell_calls.append({
                "files": dict(files),
                "script": script,
                "timeout_seconds": timeout_seconds,
            })
            requested_script = (
                "hello1234.ps1" if "hello1234.ps1" in script else "hello123.ps1"
            )
            return {
                "action": "powershell_run",
                "status": "passed",
                "exit_code": 0,
                "stdout": (
                    "Inspecting the saved workspace product:\n"
                    "PowerShell 7 automation test succeeded."
                ),
                "stderr": "",
                "duration_ms": 18,
                "files": {
                    **files,
                    f"automation-test/{requested_script}": (
                        "$ErrorActionPreference = 'Stop'\n"
                        "$executionDate = Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz'\n"
                        "$dateFilePath = Join-Path -Path $PSScriptRoot -ChildPath 'execution-date.txt'\n"
                        "Set-Content -LiteralPath $dateFilePath -Value $executionDate -Encoding utf8\n"
                        "Write-Output 'PowerShell 7 automation test succeeded.'\n"
                    ),
                    "automation-test/execution-date.txt": "2026-12-10 07:17:00 +07:00\n",
                },
            }

        monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.orchestrator.run_product_powershell", fake_run_product_powershell)
        monkeypatch.setattr(
            "app.orchestrator.decrypt_secret",
            lambda _value: pytest.fail("Local-only file automation must not decrypt external-service credentials."),
        )

        async with sessions() as session:
            session.add_all([
                agent,
                tracked_product,
                unrelated_product_a,
                unrelated_product_b,
                other_agent_same_name_product,
                *external_providers,
            ])
            await session.commit()

            run = await AgentOrchestrator(
                llm,
                web_searcher=web_searcher,
            ).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert llm.calls == []
            assert web_searcher.queries == []
            assert len(powerShell_calls) == 1
            assert powerShell_calls[0]["files"] == {
                "README.md": (
                    "# automation-test\n\n"
                    "Dedicated isolated workspace for a local PowerShell automation run.\n"
                )
            }
            assert len(powerShell_calls[0]["files"]) == 1
            assert "credentials.json" not in powerShell_calls[0]["files"]
            assert powerShell_calls[0]["timeout_seconds"] == 30

            generated_script = powerShell_calls[0]["script"]
            assert "Get-ChildItem" in generated_script
            assert "automation-test" in generated_script
            assert "hello123.ps1" in generated_script
            assert "$PSScriptRoot" in generated_script
            assert "execution-date.txt" in generated_script
            assert "PowerShell 7 automation test succeeded." in generated_script

            saved_products = list((await session.scalars(
                select(WorkspaceProduct).where(
                    WorkspaceProduct.created_by_agent_id == agent.id,
                    WorkspaceProduct.name == "automation-test",
                )
            )).all())
            assert len(saved_products) == 1
            saved_product = saved_products[0]
            assert saved_product.id != tracked_product.id
            assert "automation-test/hello123.ps1" in saved_product.files
            assert "automation-test/execution-date.txt" in saved_product.files
            assert "2026-12-10" in saved_product.files["automation-test/execution-date.txt"]

            unchanged_tracked_product = await session.get(
                WorkspaceProduct, tracked_product.id
            )
            assert len(unchanged_tracked_product.files) == 437
            assert "config/credentials.json" in unchanged_tracked_product.files

            actions = list((await session.scalars(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "powershell_run",
                )
            )).all())
            assert len(actions) == 1
            assert actions[0].tool_name == "run_workspace_powershell"
            assert actions[0].integration_id == "powershell-sandbox"
            assert actions[0].status == "executed"
            action_result = json.loads(actions[0].result)
            assert action_result["product_id"] == saved_product.id
            assert action_result["workspace_changes"]["added"] == [
                "automation-test/execution-date.txt",
                "automation-test/hello123.ps1",
            ]

            assert "PowerShell 7 completed successfully" in run.result
            assert "automation-test/hello123.ps1" in run.result
            assert "automation-test/execution-date.txt" in run.result
            assert "Skipped research planning and web search" in run.steps[0].input_summary
            assert "directly in the sandbox" in run.steps[0].input_summary

            second_query = query.replace("hello123.ps1", "hello1234.ps1")
            agent.query = second_query
            agent.user_question = second_query
            await session.commit()
            second_run = await AgentOrchestrator(
                llm,
                web_searcher=web_searcher,
            ).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert second_run.status == "completed"
            assert len(powerShell_calls) == 2
            assert powerShell_calls[1]["files"] == {
                "README.md": (
                    "# automation-test (2)\n\n"
                    "Dedicated isolated workspace for a local PowerShell automation run.\n"
                )
            }
            assert "hello1234.ps1" in powerShell_calls[1]["script"]

            second_products = list((await session.scalars(
                select(WorkspaceProduct).where(
                    WorkspaceProduct.created_by_agent_id == agent.id,
                    WorkspaceProduct.name == "automation-test (2)",
                )
            )).all())
            assert len(second_products) == 1
            second_product = second_products[0]
            assert second_product.run_id == second_run.id
            assert "automation-test/hello1234.ps1" in second_product.files
            assert "automation-test/hello123.ps1" in saved_product.files
            assert "automation-test/hello1234.ps1" not in saved_product.files

            unchanged_other_agent_product = await session.get(
                WorkspaceProduct, other_agent_same_name_product.id
            )
            assert unchanged_other_agent_product.files == {
                "README.md": "# Another agent's automation workspace\n"
            }
            assert "Workspace product: automation-test (2)." in second_run.result

        await engine.dispose()

    asyncio.run(scenario())


def test_explicit_local_git_pdf_task_runs_without_model_or_web_research(monkeypatch):
    from app.orchestrator import (
        _build_minimal_workspace_pdf,
        _explicit_local_git_pdf_task,
    )

    query = (
        'Use Git to create a folder named "test_git", and inside that folder, '
        "create a .pdf file"
    )
    assert _explicit_local_git_pdf_task(query) == {
        "folder_name": "test_git",
        "pdf_name": "document.pdf",
    }
    assert _explicit_local_git_pdf_task(
        "Explain how Git can create a folder named test_git with a PDF inside."
    ) is None
    assert _explicit_local_git_pdf_task(
        "Do not use Git to create a folder named test_git with a PDF inside."
    ) is None

    pdf_bytes = _build_minimal_workspace_pdf().encode("ascii")
    assert pdf_bytes.startswith(b"%PDF-1.4\n")
    assert pdf_bytes.endswith(b"%%EOF\n")
    xref_match = re.search(rb"startxref\n(\d+)\n%%EOF", pdf_bytes)
    assert xref_match is not None
    xref_offset = int(xref_match.group(1))
    assert pdf_bytes[xref_offset:].startswith(b"xref\n")
    xref_lines = pdf_bytes[xref_offset:].splitlines()
    object_count = int(xref_lines[1].split()[1])
    for object_number in range(1, object_count):
        object_offset = int(xref_lines[object_number + 2][:10])
        assert pdf_bytes[object_offset:].startswith(
            f"{object_number} 0 obj".encode("ascii")
        )

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="local-git-pdf-agent",
            name="Git product builder",
            role="Developer and tool executor",
            query=query,
            user_question=query,
            model="ollama/qwen3:1.7b",
            system_prompt="Use the isolated local Git workspace for file tasks.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        existing_owned_product = WorkspaceProduct(
            id="existing-test-git-product",
            name="test_git",
            description="An earlier product belonging to this agent.",
            files={"README.md": "# Keep this product unchanged\n"},
            created_by_agent_id=agent.id,
            created_by_agent_name=agent.name,
        )
        same_name_other_agent_product = WorkspaceProduct(
            id="other-agent-test-git-product",
            name="test_git",
            description="A product belonging to a different agent.",
            files={"README.md": "# Private to another agent\n"},
            created_by_agent_id="another-agent-id",
            created_by_agent_name="Another agent",
        )

        class NoCallLLM:
            def __init__(self):
                self.calls = 0

            async def plan_research(self, **kwargs):
                self.calls += 1
                raise AssertionError("This local Git task must not plan web research.")

            async def complete_with_tools(self, **kwargs):
                self.calls += 1
                raise AssertionError("The deterministic Git task must not depend on model tool selection.")

            async def complete(self, **kwargs):
                self.calls += 1
                raise AssertionError("The deterministic Git task must not need a model answer turn.")

        llm = NoCallLLM()
        web_searcher = StubWebSearch()
        git_calls = []

        async def fake_run_product_git_operation(files, repository_id, action, arguments=None):
            git_calls.append({
                "repository_id": repository_id,
                "action": action,
                "arguments": dict(arguments or {}),
                "files": dict(files),
            })
            return {
                "status": "passed",
                "exit_code": 0,
                "branch": "main",
                "stdout": f"{action} completed successfully",
                "stderr": "",
                "duration_ms": 2,
                "files": dict(files),
            }

        monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)
        monkeypatch.setattr(
            "app.orchestrator.run_product_git_operation",
            fake_run_product_git_operation,
        )

        async with sessions() as session:
            session.add_all([
                agent,
                existing_owned_product,
                same_name_other_agent_product,
            ])
            await session.commit()

            run = await AgentOrchestrator(
                llm,
                web_searcher=web_searcher,
            ).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert llm.calls == 0
            assert web_searcher.queries == []
            assert len(git_calls) == 3
            assert [call["action"] for call in git_calls] == [
                "git_init",
                "git_add",
                "git_commit",
            ]
            assert git_calls[1]["arguments"] == {
                "paths": ["test_git/document.pdf"],
            }
            assert git_calls[2]["arguments"] == {
                "message": "Add test_git/document.pdf",
            }
            assert all(
                call["repository_id"] == git_calls[0]["repository_id"]
                for call in git_calls
            )

            saved_products = list((await session.scalars(
                select(WorkspaceProduct).where(
                    WorkspaceProduct.created_by_agent_id == agent.id,
                    WorkspaceProduct.name == "test_git (2)",
                )
            )).all())
            assert len(saved_products) == 1
            saved_product = saved_products[0]
            assert saved_product.run_id == run.id
            assert saved_product.files["test_git/document.pdf"].startswith("%PDF-1.4\n")
            assert saved_product.files["test_git/document.pdf"].endswith("%%EOF\n")

            unchanged_owned_product = await session.get(
                WorkspaceProduct, existing_owned_product.id
            )
            assert unchanged_owned_product.files == {
                "README.md": "# Keep this product unchanged\n"
            }
            unchanged_other_agent_product = await session.get(
                WorkspaceProduct, same_name_other_agent_product.id
            )
            assert unchanged_other_agent_product.files == {
                "README.md": "# Private to another agent\n"
            }

            actions = list((await session.scalars(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                ).order_by(AgentToolAction.completed_at.asc())
            )).all())
            assert [item.operation_id for item in actions] == [
                "create_or_update_workspace_product",
                "git_init",
                "git_add",
                "git_commit",
            ]
            assert all(item.status == "executed" for item in actions)
            assert "Git product was created successfully" in run.result
            assert "test_git/document.pdf" in run.result
            assert "Web research was skipped because this exact task is handled locally" in (
                run.steps[0].input_summary
            )
            assert "no LLM tool-selection or web-research turn was needed" in (
                run.steps[0].input_summary
            )

        await engine.dispose()

    asyncio.run(scenario())



def test_paused_run_fails_closed_when_agent_configuration_changes():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        _materialize_agent_defaults(agent)
        payload = RunCreate(agent_ids=[agent.id], connections=[])
        snapshot = AgentExecutionSnapshot.build(
            payload.model_dump(mode="json"),
            [agent],
            "",
            [],
        )
        queued = RunRecord(
            id="paused-config-drift-run",
            prompt=agent.query,
            strategy="workflow",
            status="waiting_for_connection",
            execution_state={
                "version": 1,
                "request": payload.model_dump(mode="json"),
                "completed_agent_ids": [],
                "outputs": {},
                "handoffs": {},
                "current_agent_id": agent.id,
                "current_agent_state": {"phase": "waiting_for_auth"},
                "budget": RunBudget.for_agents([agent]).to_state(),
                "agent_snapshot": snapshot.to_state(),
            },
        )
        llm = StubLLM()
        async with sessions() as session:
            session.add_all([agent, queued])
            await session.commit()
            agent.system_prompt = "A changed prompt must not silently resume an old run."
            await session.commit()

            with pytest.raises(ValueError, match="changed after this run"):
                await AgentOrchestrator(llm).execute(
                    session,
                    payload,
                    resume_run_id=queued.id,
                )

            await session.refresh(queued)
            assert queued.status == "failed"
            assert queued.execution_state is None
            assert llm.calls == []

        await engine.dispose()

    asyncio.run(scenario())


def test_legacy_partial_checkpoint_without_execution_snapshot_is_not_resumed():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        payload = RunCreate(agent_ids=[agent.id], connections=[])
        queued = RunRecord(
            id="legacy-partial-run",
            prompt=agent.query,
            strategy="workflow",
            status="waiting_for_connection",
            execution_state={
                "version": 1,
                "request": payload.model_dump(mode="json"),
                "completed_agent_ids": [agent.id],
                "outputs": {agent.id: "Already completed."},
                "handoffs": {agent.id: "Already completed."},
                "current_agent_id": None,
                "current_agent_state": None,
            },
        )
        llm = StubLLM()
        async with sessions() as session:
            session.add_all([agent, queued])
            await session.commit()

            with pytest.raises(ValueError, match="cannot be resumed safely"):
                await AgentOrchestrator(llm).execute(
                    session,
                    payload,
                    resume_run_id=queued.id,
                )

            await session.refresh(queued)
            assert queued.status == "failed"
            assert queued.execution_state is None
            assert llm.calls == []

        await engine.dispose()

    asyncio.run(scenario())

def test_paused_run_fails_closed_when_saved_budget_version_is_corrupt():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        _materialize_agent_defaults(agent)
        payload = RunCreate(agent_ids=[agent.id], connections=[])
        snapshot = AgentExecutionSnapshot.build(
            payload.model_dump(mode="json"),
            [agent],
            "",
            [],
        )
        paused = RunRecord(
            id="paused-corrupt-budget-run",
            prompt=agent.query,
            strategy="workflow",
            status="waiting_for_connection",
            execution_state={
                "version": 1,
                "request": payload.model_dump(mode="json"),
                "completed_agent_ids": [],
                "outputs": {},
                "handoffs": {},
                "current_agent_id": agent.id,
                "current_agent_state": {"phase": "waiting_for_auth"},
                "budget": {"version": 999},
                "agent_snapshot": snapshot.to_state(),
            },
        )
        llm = StubLLM()
        async with sessions() as session:
            session.add_all([agent, paused])
            await session.commit()

            with pytest.raises(ValueError, match="unsupported version"):
                await AgentOrchestrator(llm).execute(
                    session,
                    payload,
                    resume_run_id=paused.id,
                )

            await session.refresh(paused)
            assert paused.status == "failed"
            assert paused.execution_state is None
            assert llm.calls == []

        await engine.dispose()

    asyncio.run(scenario())


def test_orchestrator_refuses_an_expired_worker_lease_before_agent_execution():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        payload = RunCreate(agent_ids=[agent.id], connections=[])
        expired = datetime(2025, 1, 1, tzinfo=timezone.utc)
        run = RunRecord(
            id="expired-worker-run",
            prompt=agent.query,
            strategy="workflow",
            status="running",
            execution_state={
                "version": 1,
                "request": payload.model_dump(mode="json"),
                "completed_agent_ids": [],
                "outputs": {},
                "handoffs": {},
            },
            execution_lease_owner="worker-old",
            execution_lease_token="expired-token",
            execution_lease_expires_at=expired,
            execution_attempts=1,
            execution_max_attempts=5,
        )
        llm = StubLLM()
        async with sessions() as session:
            session.add_all([agent, run])
            await session.commit()
            with pytest.raises(RunLeaseLost, match="lease is no longer valid"):
                await AgentOrchestrator(llm).execute(
                    session,
                    payload,
                    queued_run_id=run.id,
                    lease_token="expired-token",
                )
            await session.refresh(run)
            assert run.status == "running"
            assert run.execution_lease_token == "expired-token"
            assert llm.calls == []

        await engine.dispose()

    asyncio.run(scenario())


def test_resolved_auth_pause_can_be_requeued_without_inline_execution():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        payload = RunCreate(agent_ids=["question-1"], connections=[])
        paused = RunRecord(
            id="auth-resume-queued",
            prompt="Resume after account connection",
            strategy="workflow",
            status="waiting_for_connection",
            execution_state={
                "version": 1,
                "request": payload.model_dump(mode="json"),
                "completed_agent_ids": [],
                "outputs": {},
                "handoffs": {},
                "current_agent_id": "question-1",
                "current_agent_state": {"resume_token": "opaque-state"},
            },
        )
        notice = ServiceNotification(
            id="auth-resume-notice",
            service="github",
            run_id=paused.id,
            title="Connect GitHub",
            message="Authentication has been refreshed.",
            status="resolved",
            login_path="/api/v1/auth/github/start",
            resolved_at=datetime.now(timezone.utc),
        )
        llm = StubLLM()
        async with sessions() as session:
            session.add_all([paused, notice])
            await session.commit()

        resumed = await AgentOrchestrator(llm).resume_waiting_run(
            paused.id, sessions, queue_only=True
        )
        assert resumed is not None
        assert resumed.status == "queued"
        assert resumed.execution_state["resume_after_auth"] is True
        assert resumed.execution_state["current_agent_id"] == "question-1"
        assert llm.calls == []

        await engine.dispose()

    asyncio.run(scenario())

def test_evidence_provenance_flows_across_agents_and_unknown_citations_require_review():
    class CitationLLM(StubLLM):
        async def complete(self, **kwargs):
            await super().complete(**kwargs)
            agent_id = kwargs["agent"].id
            if agent_id == "agent-1":
                return (
                    "The retrieved report describes the battery recycling process "
                    "[researcher-agent-1-r1-S1]."
                )
            if agent_id == "agent-2":
                return (
                    "The inherited report supports this review, but this second claim "
                    "uses a fabricated source [fabricated-source-S9]."
                )
            return "The workflow question was received."

        async def review_claim_support(self, **kwargs):
            claim = kwargs["claims"][0]
            source = kwargs["sources"][0]
            return json.dumps({"claims": [{
                "claim_id": claim["claim_id"],
                "assessment": "supported",
                "confidence": "high",
                "source_ids": [source["source_id"]],
                "supporting_quote": source["excerpt"][:70],
                "rationale": "The source excerpt directly supports the cited sentence.",
            }]})

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _create_agents()
        agents[1].web_research_enabled = True
        agents[1].max_research_searches = 1
        agents[2].web_research_enabled = False
        llm = CitationLLM()
        searcher = StubWebSearch()

        async with sessions() as session:
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(
                llm,
                web_searcher=searcher,
            ).execute(
                session,
                RunCreate(agent_ids=["question-1", "agent-1", "agent-2"]),
            )

            assert run.status == "partial", (
                f"status={run.status}, result={run.result!r}, policy={run.policy!r}"
            )
            assert run.policy["engine"] == "deterministic_run_completion_policy"
            assert run.policy["verdict"] == "review"
            assert run.policy["human_review_required"] is True
            assert any(
                finding["code"] == "evidence_review_required"
                for finding in run.policy["findings"]
            )
            assert len(searcher.queries) == 1
            researcher = next(step for step in run.steps if step.agent_id == "agent-1")
            reviewer = next(step for step in run.steps if step.agent_id == "agent-2")

            source_id = "researcher-agent-1-r1-S1"
            assert researcher.status == "completed"
            assert researcher.evidence["status"] == "checked"
            assert researcher.evidence["cited_source_ids"] == [source_id]
            assert researcher.evidence["sources"][0]["content_excerpt"]
            semantic = researcher.evidence["semantic_review"]
            assert semantic["status"] == "assessed"
            assert semantic["review_required"] is False
            assert semantic["reviewer_independence"] == "same_model_second_pass"
            assert semantic["claims"][0]["quote_verified_against_excerpt"] is True

            assert reviewer.status == "partial"
            assert reviewer.evidence["status"] == "review_required"
            assert reviewer.evidence["unknown_source_ids"] == ["fabricated-source-S9"]
            inherited = next(
                source for source in reviewer.evidence["sources"]
                if source["source_id"] == source_id
            )
            assert inherited["origin_agent_id"] == "agent-1"
            assert inherited["origin_agent_name"] == "Researcher"
            assert inherited["content_sha256"]
            assert reviewer.evidence["source_support_verified"] is False
            assert "exact source IDs" in llm.calls[2]["agent_core_evidence_context"]

            reviewer_context = next(
                item[1] for item in llm.calls[2]["context"]
                if item[0] == "Researcher"
            )
            assert "Independent evidence provenance and citation audit" in reviewer_context
            assert source_id in reviewer_context
            assert "source_support_verified" in reviewer_context

        await engine.dispose()

    asyncio.run(scenario())

