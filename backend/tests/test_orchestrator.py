import asyncio
import json
from datetime import datetime, timezone

import pytest

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.llm import ResearchDecision
from app.models import (
    Agent, AgentIntegrationAccess, AgentToolAction, Base,
    IntegrationConnection, Provider, RunRecord, ServiceNotification, WorkspaceAsset, WorkspaceProduct,
)
from app.orchestrator import AgentOrchestrator
from app.products import MAX_PRODUCT_FILES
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
                "max_tokens": max_tokens,
                "context": context or [],
                "prompt": prompt,
                "web_evidence": web_evidence or [],
                "web_search_status": web_search_status,
            }
        )
        return f"Answer from {agent.name}"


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


def test_tool_enabled_agent_receives_ranked_tool_suggestions_for_implicit_tool_query(monkeypatch):
    monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="implicit-tool-agent",
            name="Repository assistant",
            role="Developer/tool executor",
            query="Inspect the GitHub repository branches and summarize the recent changes.",
            model="stub/tool-model",
            system_prompt="Help the user with repository work.",
            web_research_enabled=False,
            research_instructions="",
        )

        class CapturingToolLLM:
            def __init__(self):
                self.guidance = ""
                self.tool_names = []

            async def complete_with_tools(self, **kwargs):
                self.guidance = kwargs.get("tool_selection_guidance", "")
                self.tool_names = [
                    item["function"]["name"] for item in kwargs.get("tools", [])
                ]
                answer = "I would inspect the remote branches and commit history."
                return {
                    "content": answer,
                    "tool_calls": [],
                    "assistant_message": {"role": "assistant", "content": answer},
                }

        llm = CapturingToolLLM()
        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert "Tool-selection decision for this turn" in llm.guidance
            assert "github_repository_operation" in llm.guidance
            assert "git_workspace_operation" in llm.guidance
            assert "github_repository_operation" in llm.tool_names
            assert "git_workspace_operation" in llm.tool_names
            assert "run_workspace_powershell" not in llm.guidance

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

def test_each_specialist_runs_its_own_search_and_receives_its_own_sources():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            agents = _create_agents()
            agents[1].web_research_enabled = True
            agents[2].web_research_enabled = True
            session.add_all(agents)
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
            assert "Specialist research focus: Technical research" in searcher.queries[0][0]
            assert [len(call["web_evidence"]) for call in llm.calls] == [0, 1, 1]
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


def test_source_box_failure_stops_downstream_agents():
    class FailingSourceLLM(StubLLM):
        async def complete(self, agent, **kwargs):
            self.calls.append({"agent": agent.name})
            if agent.id == "question-1":
                raise RuntimeError("Source failed.")
            return "Unexpected downstream output"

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
            assert run.status == "failed"
            assert run.result is None
            assert [call["agent"] for call in llm.calls] == ["Market brief"]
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
            assert access.allow_write is True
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

        async def fake_send(api_key, **kwargs):
            assert api_key == "decrypted-resend-key"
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
            system_prompt="Inspect repository metadata without making changes.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class PublicGitHubLLM:
            def __init__(self):
                self.tools = []
                self.received_context = []

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                self.received_context = list(kwargs.get("context") or [])
                answer = (
                    "The repository is public and its default branch is main. "
                    "A commit could not be published because this run has no saved "
                    "GitHub write credential."
                )
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {
                        "role": "assistant",
                        "content": answer,
                    },
                }

        received_tokens = []

        async def fake_inspect(token, repository):
            received_tokens.append(token)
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

        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        llm = PublicGitHubLLM()

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["public-github-agent"]),
            )
            assert run.status == "waiting_for_connection"
            assert "public repository acme/widget was checked anonymously" in run.result
            assert "No repository changes have been made yet." in run.result
            assert received_tokens == [None]
            assert llm.tools == []
            assert llm.received_context == []
            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.operation_id == "inspect_repository"
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.arguments["repository"] == "acme/widget"
            assert action.arguments["product_id"] is None
            assert action.path == "/repos/acme/widget"

        await engine.dispose()

    asyncio.run(scenario())


def test_tool_execution_failure_does_not_fall_back_to_text_only_model_call():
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

        class FailingToolLLM:
            def __init__(self):
                self.turns = 0
                self.text_fallback_calls = 0

            async def complete_with_tools(self, **kwargs):
                self.turns += 1
                if self.turns == 1:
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

            async def complete(self, **kwargs):
                self.text_fallback_calls += 1
                raise AssertionError("A text-only fallback must not run after tool execution fails.")

        llm = FailingToolLLM()
        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=["tool-failure-agent"]),
            )
            assert run.status == "completed"
            assert "tool-enabled model execution failed" in run.result
            assert "provider rate limit" in run.result
            assert llm.turns == 2
            assert llm.text_fallback_calls == 0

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


def test_explicit_github_commit_waits_for_oauth_before_calling_model(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        agent.query = (
            "Inspect this public GitHub repository: "
            "[https://github.com/ldc902/ai-business-ecosystem]"
            "(https://github.com/ldc902/ai-business-ecosystem) "
            "You should create a \"test commit\" in the README.md file of that repository."
        )
        async def fake_inspect(token, repository):
            assert token is None
            assert repository == "ldc902/ai-business-ecosystem"
            return {
                "repository": repository,
                "private": False,
                "archived": False,
                "default_branch": "main",
                "html_url": "https://github.com/ldc902/ai-business-ecosystem",
                "description": "Public example repository",
                "permissions": {},
                "size_kb": 42,
            }

        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        llm = StubLLM()
        async with sessions() as session:
            session.add(agent)
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "waiting_for_connection"
            assert "paused before its first agent step" in run.result
            assert "No repository changes have been made yet." in run.result
            assert run.completed_at is None
            assert isinstance(run.execution_state, dict)
            assert run.execution_state["request"]["agent_ids"] == [agent.id]
            assert llm.calls == []
            notifications = list((await session.scalars(
                select(ServiceNotification).where(
                    ServiceNotification.run_id == run.id,
                    ServiceNotification.service == "github",
                )
            )).all())
            assert len(notifications) == 1
            assert notifications[0].status == "active"
            assert notifications[0].login_path == "/api/v1/auth/github/start"
            assert run.steps == []

        await engine.dispose()

    asyncio.run(scenario())


def test_saved_github_connection_without_push_access_pauses_before_agent_execution(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        agent.query = (
            "Inspect this GitHub repository: "
            "[https://github.com/ldc902/ai-business-ecosystem]"
            "(https://github.com/ldc902/ai-business-ecosystem) "
            "You should create a test commit in README.md."
        )
        provider = Provider(
            id="github-provider-no-push",
            provider_type="github",
            name="GitHub repository access",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-token",
            enabled=True,
        )

        async def fake_inspect(token, repository):
            assert token == "saved-github-token"
            assert repository == "ldc902/ai-business-ecosystem"
            return {
                "repository": repository,
                "private": True,
                "archived": False,
                "default_branch": "main",
                "html_url": "https://github.com/" + repository,
                "description": "Private test repository",
                "permissions": {"pull": True, "push": False},
                "size_kb": 42,
            }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda _value: "saved-github-token")
        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        llm = StubLLM()

        async with sessions() as session:
            session.add_all([agent, provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "waiting_for_connection"
            assert "paused before its first agent step" in run.result
            assert run.steps == []
            assert llm.calls == []
            notice = await session.scalar(
                select(ServiceNotification).where(ServiceNotification.run_id == run.id)
            )
            assert notice is not None
            assert notice.status == "active"
            assert notice.title == "GitHub write access required"
            assert "push permission" in notice.message.lower()

        await engine.dispose()

    asyncio.run(scenario())


def test_github_oauth_preflight_resumes_the_original_run_without_resubmission(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _create_agents()[0]
        agent.query = (
            "Inspect this public GitHub repository: "
            "[https://github.com/ldc902/ai-business-ecosystem]"
            "(https://github.com/ldc902/ai-business-ecosystem) "
            "You should create a \"test commit\" in the README.md file of that repository."
        )

        inspected = []

        async def fake_inspect(token, repository):
            assert token is None
            inspected.append(repository)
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

        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda _value: "new-github-token")
        llm = StubLLM()
        orchestrator = AgentOrchestrator(llm)

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            paused = await orchestrator.execute(session, RunCreate(agent_ids=[agent.id]))
            assert paused.status == "waiting_for_connection"
            assert llm.calls == []
            assert inspected == ["ldc902/ai-business-ecosystem"]
            assert paused.completed_at is None

            notification = await session.scalar(
                select(ServiceNotification).where(ServiceNotification.run_id == paused.id)
            )
            assert notification is not None
            notification.status = "resolved"
            notification.resolved_at = datetime.now(timezone.utc)
            session.add(Provider(
                id="github-provider-preflight-resume",
                provider_type="github",
                name="GitHub repository access",
                api_base="https://api.github.com",
                api_key_encrypted="encrypted-new-token",
                enabled=True,
            ))
            await session.commit()
            original_run_id = paused.id

        resumed = await orchestrator.resume_waiting_run(original_run_id, sessions)
        assert resumed is not None
        assert resumed.id == original_run_id
        assert resumed.status == "completed"
        assert len(resumed.steps) == 1
        assert resumed.steps[0].agent_id == agent.id
        assert len(llm.calls) == 1
        assert inspected == ["ldc902/ai-business-ecosystem"]

        await engine.dispose()

    asyncio.run(scenario())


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
            assert len(llm.calls) == 2
            assert llm.calls[0]["agent_id"] == "question-1"
            assert llm.calls[1]["agent_id"] == "agent-1"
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
        assert "completed after reconnecting" in resumed.result.lower()
        assert len(resumed.steps) == 2
        assert [step.agent_id for step in resumed.steps] == ["question-1", "agent-1"]
        assert [call["agent_id"] for call in llm.calls].count("question-1") == 1
        assert [call["agent_id"] for call in llm.calls].count("agent-1") == 2
        assert len(llm.calls[2]["tool_history"]) == 2
        assert llm.calls[2]["tool_history"][0]["role"] == "assistant"
        assert llm.calls[2]["tool_history"][1]["role"] == "tool"
        assert commit_calls == ["expired-token", "fresh-token"]
        # The original run performed one public pre-check; resumption must not repeat it.
        assert inspect_calls == ["ldc902/ai-business-ecosystem"]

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
                "You should create a \"test commit\" in the README.md file of that repository."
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


def test_explicit_readme_test_commit_executes_when_model_wrongly_requests_product_grant(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        task = (
            "Inspect this public GitHub repository: "
            "https://github.com/ldc902/ai-business-ecosystem "
            'You should create a "test commit" in the README.md file of that repository.'
        )
        agent = Agent(
            id="github-readme-test-commit-agent",
            name="Repository engineer",
            role="Developer and tool executor",
            query=task,
            model="stub/test-model",
            system_prompt="Use the connected GitHub tools to carry out direct, explicitly authorised writes.",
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

        class RefusingLLM:
            def __init__(self):
                self.tools = []

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                answer = (
                    "I cannot edit the repository because I do not have an explicit "
                    "GitHub automation grant. Please provide a workspace product ID."
                )
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {"role": "assistant", "content": answer},
                }

        inspect_calls = []
        commit_calls = []

        async def fake_inspect(token, repository):
            inspect_calls.append((token, repository))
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

        async def fake_commit(token, **kwargs):
            commit_calls.append((token, kwargs))
            return {
                "repository": kwargs["repository"],
                "path": kwargs["path"],
                "branch": "ai-ecosystem/ai-business-ecosystem-test-run",
                "commit_sha": "b" * 40,
                "commit_url": "https://github.com/" + kwargs["repository"] + "/commit/" + "b" * 40,
                "status": "committed",
                "message": "Appended the test text to README.md on a new review branch.",
            }

        async def fake_clone(token, repository, branch):
            assert token == "decrypted-github-key"
            assert repository == "ldc902/ai-business-ecosystem"
            assert branch == "ai-ecosystem/ai-business-ecosystem-test-run"
            return {
                "repository": repository,
                "branch": branch,
                "default_branch": "main",
                "commit_sha": "b" * 40,
                "files": {
                    "README.md": "# AI Business Ecosystem\n\n## Test commit\nCreated by the AI Ecosystem test.\n",
                },
            }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda value: "decrypted-github-key")
        monkeypatch.setattr("app.orchestrator.inspect_github_repository", fake_inspect)
        monkeypatch.setattr("app.orchestrator.commit_github_file", fake_commit)
        monkeypatch.setattr("app.orchestrator.clone_github_repository", fake_clone)
        llm = RefusingLLM()

        async with sessions() as session:
            session.add_all([agent, provider])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert commit_calls == [(
                "decrypted-github-key",
                {
                    "repository": "ldc902/ai-business-ecosystem",
                    "path": "README.md",
                    "append_text": "## Test commit\nCreated by the AI Ecosystem test.",
                    "commit_message": "Test commit: update README.md",
                    "run_id": run.id,
                },
            )]
            assert inspect_calls
            assert "test commit was created successfully" in run.result
            assert "Workspace product" in run.result
            assert "https://github.com/ldc902/ai-business-ecosystem/commit/" in run.result

            product = await session.scalar(
                select(WorkspaceProduct).where(
                    WorkspaceProduct.git_remote_repository == "ldc902/ai-business-ecosystem",
                    WorkspaceProduct.git_remote_branch == "ai-ecosystem/ai-business-ecosystem-test-run",
                )
            )
            assert product is not None
            assert product.git_remote_sha == "b" * 40
            assert "## Test commit" in product.files["README.md"]
            assert product.git_remote_base_files == product.files

            commit_action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "commit_file",
                    AgentToolAction.status == "executed",
                )
            )
            assert commit_action is not None
            assert commit_action.arguments["repository"] == "ldc902/ai-business-ecosystem"
            assert commit_action.arguments["file_path"] == "README.md"

        await engine.dispose()

    asyncio.run(scenario())

    
def test_explicit_github_branch_clone_is_saved_without_model_tool_selection(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        task = (
            "Clone [https://github.com/ldc902/ai-business-ecosystem]("
            "https://github.com/ldc902/ai-business-ecosystem) into a new workspace product "
            "from branch: ai-ecosystem/ai-business-ecosystem-test-commit-1c05b2d8. "
            "Save the repository source files in Products. "
            "Do not create commits or modify the remote repository."
        )
        agent = Agent(
            id="github-deterministic-clone-agent",
            name="Repository engineer",
            role="Developer/tool executor",
            query=task,
            model="stub/test-model",
            system_prompt="Save an explicitly requested GitHub branch as a workspace product.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class WrongToolLLM:
            def __init__(self):
                self.called = False

            async def complete_with_tools(self, **kwargs):
                self.called = True
                call = {
                    "id": "wrong-powershell-tool",
                    "name": "run_workspace_powershell",
                    "arguments": json.dumps({
                        "operation": "RUN_WORKSPACE_POWERSHELL",
                        "commit_sha": "https://github.com/ldc902/ai-business-ecosystem.git/ai-ecosystem/ai-business-ecosystem-test-commit-1c05b2d8",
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

        clone_calls = []

        async def fake_clone(token, repository, branch):
            clone_calls.append((token, repository, branch))
            assert token is None
            return {
                "repository": repository,
                "branch": branch,
                "default_branch": "main",
                "commit_sha": "c" * 40,
                "files": {
                    "README.md": "# AI Business Ecosystem\n",
                    "src/main.py": "print('hello')\n",
                },
            }

        monkeypatch.setattr("app.orchestrator.clone_github_repository", fake_clone)
        llm = WrongToolLLM()

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            products = list((await session.scalars(
                select(WorkspaceProduct).where(WorkspaceProduct.run_id == run.id)
            )).all())
            assert run.status == "completed"
            assert not llm.called
            assert clone_calls == [(
                None,
                "ldc902/ai-business-ecosystem",
                "ai-ecosystem/ai-business-ecosystem-test-commit-1c05b2d8",
            )]
            assert len(products) == 1
            assert products[0].git_remote_repository == "ldc902/ai-business-ecosystem"
            assert products[0].git_remote_branch == "ai-ecosystem/ai-business-ecosystem-test-commit-1c05b2d8"
            assert products[0].git_remote_sha == "c" * 40
            assert products[0].files["src/main.py"] == "print('hello')\n"
            assert "No commits, pushes, or remote changes were made" in run.result

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "clone_repository",
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.arguments["product_id"] == products[0].id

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

def test_agent_git_operation_synchronizes_worktree_back_to_workspace_product(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        product_id = "12345678-1234-5678-1234-567812345678"
        agent = Agent(
            id="git-sync-agent",
            name="Git workspace engineer",
            role="Developer and tool executor",
            query="Implement a feature in the software project and commit the changed files.",
            model="stub/test-model",
            system_prompt="Use the workspace Git tool for persistent local Git operations.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        original_files = {
            "README.md": "# Git workspace\n",
            "src/app.py": "print('before')\n",
        }
        product = WorkspaceProduct(
            id=product_id,
            name="Git workspace",
            description="Workspace product used to verify Git synchronization.",
            files=original_files,
            created_by_agent_id=agent.id,
            created_by_agent_name=agent.name,
        )

        class GitLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "git-commit-call",
                        "name": "git_workspace_operation",
                        "arguments": json.dumps({
                            "operation": "commit",
                            "product_id": product_id,
                            "message": "Implement the feature",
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
                answer = "The Git operation completed and its working-tree files were saved."
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {"role": "assistant", "content": answer},
                }

        updated_files = {
            "README.md": "# Git workspace\n",
            "src/app.py": "print('after')\n",
            "src/feature.py": "FEATURE_ENABLED = True\n",
        }
        calls = []

        async def fake_git_operation(files, repository_id, action, arguments=None):
            calls.append({
                "files": files,
                "repository_id": repository_id,
                "action": action,
                "arguments": arguments,
            })
            return {
                "status": "passed",
                "exit_code": 0,
                "stdout": "[main 1234567] Implement the feature",
                "stderr": "",
                "files": updated_files,
                "branch": "main",
                "duration_ms": 9,
            }

        monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.orchestrator.run_product_git_operation", fake_git_operation)
        llm = GitLLM()

        async with sessions() as session:
            session.add_all([agent, product])
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )

            assert run.status == "completed"
            assert len(calls) == 1
            assert calls[0]["files"] == original_files
            assert calls[0]["repository_id"] == product_id
            assert calls[0]["action"] == "git_commit"
            assert calls[0]["arguments"]["message"] == "Implement the feature"

            saved = await session.get(WorkspaceProduct, product_id)
            assert saved is not None
            assert saved.files == updated_files
            assert "git_workspace_operation" in {
                item["function"]["name"] for item in llm.tools
            }

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "git_commit",
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.arguments["product_id"] == product_id
            assert action.arguments["message"] == "Implement the feature"

        await engine.dispose()

    asyncio.run(scenario())




def test_explicit_new_project_creates_a_distinct_product_even_if_model_supplies_old_id():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="new-product-agent",
            name="Product builder",
            role="Software developer",
            query="Create a new task tracker project from scratch.",
            model="stub/test-model",
            system_prompt="Build independent software projects in the workspace.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        existing = WorkspaceProduct(
            id="existing-product-id",
            name="Existing finance dashboard",
            description="An unrelated saved project.",
            files={"README.md": "# Existing dashboard\n"},
            created_by_agent_id=agent.id,
            created_by_agent_name=agent.name,
        )

        class NewProductLLM:
            def __init__(self):
                self.turn = 0
                self.tool_names = set()

            async def complete_with_tools(self, **kwargs):
                self.tool_names = {
                    item["function"]["name"] for item in kwargs["tools"]
                }
                self.turn += 1
                if self.turn == 1:
                    call = {
                        "id": "create-new-product",
                        "name": "create_or_update_workspace_product",
                        "arguments": json.dumps({
                            "product_id": "existing-product-id",
                            "name": "Task Tracker",
                            "description": "A separate task tracking application.",
                            "files": {
                                "README.md": "# Task Tracker\n",
                                "index.html": "<h1>Task Tracker</h1>",
                            },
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
                answer = "Created a new Task Tracker product."
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {"role": "assistant", "content": answer},
                }

        llm = NewProductLLM()
        async with sessions() as session:
            session.add_all([agent, existing])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )
            assert run.status == "completed"
            assert "create_workspace_product" in llm.tool_names

            saved_existing = await session.get(WorkspaceProduct, "existing-product-id")
            assert saved_existing is not None
            assert saved_existing.name == "Existing finance dashboard"
            assert saved_existing.files == {"README.md": "# Existing dashboard\n"}

            products = list((await session.scalars(
                select(WorkspaceProduct).order_by(WorkspaceProduct.name.asc())
            )).all())
            assert len(products) == 2
            created = next(item for item in products if item.id != "existing-product-id")
            assert created.name == "Task Tracker"
            assert created.files["index.html"] == "<h1>Task Tracker</h1>"

            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "create_or_update_workspace_product",
                )
            )
            assert action is not None
            assert action.status == "executed"
            assert action.arguments["product_id"] == created.id

        await engine.dispose()

    asyncio.run(scenario())



@pytest.mark.parametrize(
    ("query", "expect_new_product"),
    [
        ("Use PowerShell to build a new independent website for my business.", True),
        ("Use PowerShell to update code files in an existing software codebase.", False),
    ],
)
def test_powershell_creates_a_workspace_product_only_for_explicit_new_projects(
    monkeypatch, query, expect_new_product
):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="powershell-new-agent",
            name="Website builder",
            role="Developer",
            query=query,
            model="stub/test-model",
            system_prompt="Create and save new software projects in workspace products.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class PowerShellNewProductLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "powershell-new-product-call",
                        "name": "run_workspace_powershell",
                        "arguments": json.dumps({
                            "product_name": "Launchpad website",
                            "script": "'<h1>Launchpad</h1>' | Set-Content index.html",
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
                answer = "Created and saved the Launchpad website."
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {"role": "assistant", "content": answer},
                }

        calls = []
        async def fake_run(files, script, timeout_seconds=None):
            calls.append({"files": files, "script": script})
            return {
                "action": "powershell_run",
                "status": "passed",
                "exit_code": 0,
                "stdout": "Created index.html",
                "stderr": "",
                "duration_ms": 5,
                "files": {
                    "README.md": files["README.md"],
                    "index.html": "<h1>Launchpad</h1>\n",
                },
            }

        monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.orchestrator.run_product_powershell", fake_run)
        llm = PowerShellNewProductLLM()

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session, RunCreate(agent_ids=[agent.id])
            )
            products = list((await session.scalars(
                select(WorkspaceProduct).where(WorkspaceProduct.run_id == run.id)
            )).all())
            assert run.status == "completed"
            if expect_new_product:
                assert len(products) == 1
                assert products[0].name == "Launchpad website"
                assert products[0].files["index.html"] == "<h1>Launchpad</h1>\n"
                assert products[0].created_by_agent_id == agent.id
                assert len(calls) == 1
                assert "README.md" in calls[0]["files"]
            else:
                # A missing target ID must not create a new product for an
                # existing-codebase task or execute the script against it.
                assert products == []
                assert calls == []

            powershell_tool = next(
                item for item in llm.tools
                if item["function"]["name"] == "run_workspace_powershell"
            )
            assert "product_id" not in powershell_tool["function"]["parameters"]["required"]

            product_tool_schemas = {
                item["function"]["name"]: item["function"]["parameters"]
                for item in llm.tools
                if item["function"]["name"] in {
                    "create_workspace_product",
                    "create_or_update_workspace_product",
                }
            }
            assert set(product_tool_schemas) == {
                "create_workspace_product",
                "create_or_update_workspace_product",
            }
            for schema in product_tool_schemas.values():
                assert schema["properties"]["files"]["maxProperties"] == MAX_PRODUCT_FILES

        await engine.dispose()

    asyncio.run(scenario())

def test_git_creates_a_new_workspace_product_when_id_is_omitted(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="git-new-agent",
            name="Git website builder",
            role="Developer",
            query="Initialize a Git repository for a software project.",
            model="stub/test-model",
            system_prompt="Save each new software project as a workspace product.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class GitNewProductLLM:
            def __init__(self):
                self.tools = []
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                self.tools = kwargs["tools"]
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "git-new-product-call",
                        "name": "git_workspace_operation",
                        "arguments": json.dumps({
                            "operation": "init",
                            "product_name": "Launchpad Git project",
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
                answer = "Initialized Git and saved the Launchpad project."
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {"role": "assistant", "content": answer},
                }

        calls = []
        async def fake_git_operation(files, repository_id, action, arguments=None):
            calls.append({"files": files, "repository_id": repository_id, "action": action})
            return {
                "status": "passed",
                "exit_code": 0,
                "stdout": "Initialized empty Git repository",
                "stderr": "",
                "files": files,
                "branch": "main",
                "duration_ms": 5,
            }

        monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.orchestrator.run_product_git_operation", fake_git_operation)
        llm = GitNewProductLLM()

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session, RunCreate(agent_ids=[agent.id])
            )
            products = list((await session.scalars(
                select(WorkspaceProduct).where(WorkspaceProduct.run_id == run.id)
            )).all())
            assert run.status == "completed"
            assert len(products) == 1
            assert products[0].name == "Launchpad Git project"
            assert products[0].files["README.md"].startswith("# Launchpad Git project")
            assert calls and calls[0]["repository_id"] == products[0].id
            assert calls[0]["action"] == "git_init"

            git_tool = next(
                item for item in llm.tools
                if item["function"]["name"] == "git_workspace_operation"
            )
            assert "product_id" not in git_tool["function"]["parameters"]["required"]

        await engine.dispose()

    asyncio.run(scenario())

def test_text_only_new_project_response_is_preserved_as_a_workspace_product():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="text-only-product-agent",
            name="Garden website builder",
            role="Developer",
            query="Build a new website for a community garden.",
            model="stub/test-model",
            system_prompt="Create a useful website project.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        async with sessions() as session:
            session.add(agent)
            await session.commit()

            # StubLLM exposes only complete(), so this run has no tool-call path.
            run = await AgentOrchestrator(StubLLM()).execute(
                session, RunCreate(agent_ids=[agent.id])
            )
            products = list((await session.scalars(
                select(WorkspaceProduct).where(WorkspaceProduct.run_id == run.id)
            )).all())

            assert run.status == "completed"
            assert len(products) == 1
            assert products[0].created_by_agent_id == agent.id
            assert products[0].files["README.md"].startswith("# Garden website builder deliverable")
            assert "Answer from Garden website builder" in products[0].files["README.md"]
            assert "not been verified as runnable source code" in products[0].files["README.md"]
            assert "text-only record" in run.result

        await engine.dispose()

    asyncio.run(scenario())


def test_informational_answer_does_not_create_a_workspace_product():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="informational-agent",
            name="Website explainer",
            role="Researcher",
            query="Explain how websites are built.",
            model="stub/test-model",
            system_prompt="Explain the topic clearly.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        async with sessions() as session:
            session.add(agent)
            await session.commit()
            run = await AgentOrchestrator(StubLLM()).execute(
                session, RunCreate(agent_ids=[agent.id])
            )
            products = list((await session.scalars(
                select(WorkspaceProduct).where(WorkspaceProduct.run_id == run.id)
            )).all())

            assert run.status == "completed"
            assert products == []

        await engine.dispose()

    asyncio.run(scenario())


def test_git_status_first_creates_a_workspace_for_an_explicit_new_git_repository(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="git-status-first-agent",
            name="Git repository creator",
            role="Developer",
            query="Initialize a Git repository for my codebase.",
            model="stub/test-model",
            system_prompt="Use the persistent Git workspace tool.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )

        class GitStatusFirstLLM:
            def __init__(self):
                self.turn = 0

            async def complete_with_tools(self, **kwargs):
                if self.turn == 0:
                    self.turn += 1
                    call = {
                        "id": "git-status-before-init",
                        "name": "git_workspace_operation",
                        "arguments": json.dumps({
                            "operation": "status",
                            "product_name": "Codebase Git workspace",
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
                answer = "The new Git workspace is initialized and saved."
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {"role": "assistant", "content": answer},
                }

        calls = []

        async def fake_git_operation(files, repository_id, action, arguments=None):
            calls.append({
                "files": files,
                "repository_id": repository_id,
                "action": action,
            })
            return {
                "status": "passed",
                "exit_code": 0,
                "stdout": "On branch main\\nNo commits yet",
                "stderr": "",
                "files": files,
                "branch": "main",
                "duration_ms": 4,
            }

        monkeypatch.setattr("app.orchestrator.settings.sandbox_enabled", True)
        monkeypatch.setattr("app.orchestrator.run_product_git_operation", fake_git_operation)

        async with sessions() as session:
            session.add(agent)
            await session.commit()

            run = await AgentOrchestrator(GitStatusFirstLLM()).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )
            products = list((await session.scalars(
                select(WorkspaceProduct).where(WorkspaceProduct.run_id == run.id)
            )).all())

            assert run.status == "completed"
            assert len(products) == 1
            assert products[0].name == "Codebase Git workspace"
            assert products[0].files["README.md"].startswith("# Codebase Git workspace")
            assert [call["action"] for call in calls] == ["git_init", "git_status"]
            assert all(call["repository_id"] == products[0].id for call in calls)

        await engine.dispose()

    asyncio.run(scenario())
