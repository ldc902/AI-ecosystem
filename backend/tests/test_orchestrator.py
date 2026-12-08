import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.llm import ResearchDecision
from app.models import Agent, Base, RunRecord
from app.orchestrator import AgentOrchestrator
from app.schemas import RunCreate
from app.web_research import WebResearchResult, WebSource


class StubLLM:
    def __init__(self, fail_synthesis: bool = False):
        self.calls = []
        self.fail_synthesis = fail_synthesis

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
                "context": context or [],
                "is_synthesis": system_prompt_override is not None,
                "web_evidence": web_evidence or [],
                "web_search_status": web_search_status,
            }
        )
        if self.fail_synthesis and system_prompt_override is not None:
            raise RuntimeError("Synthesis provider failed.")
        return f"Answer from {agent.name}"


def _create_agents():
    return [
        Agent(
            id="agent-1",
            name="Researcher",
            role="Research",
            model="stub/research-model",
            system_prompt="You are a careful researcher.",
            max_research_searches=2,
            research_instructions="Prioritize official technical sources.",
            created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        ),
        Agent(
            id="agent-2",
            name="Reviewer",
            role="Review",
            model="stub/review-model",
            system_prompt="You are a critical reviewer.",
            max_research_searches=2,
            research_instructions="Look for independent corroboration.",
            created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
        ),
    ]


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_sequential_passes_previous_outputs_as_context():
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
                RunCreate(prompt="Review the proposal", strategy="sequential", agent_ids=["agent-1", "agent-2"], web_search=False),
            )
            assert run.status == "completed"
            assert run.result == "Answer from Reviewer"
            assert llm.calls[1]["context"] == [("Researcher", "Answer from Researcher")]
            assert len(run.steps) == 2
            reviewer_step = next(step for step in run.steps if step.agent_name == "Reviewer")
            assert "Prior context from: Researcher" in reviewer_step.input_summary
        await engine.dispose()

    asyncio.run(scenario())



def test_parallel_agents_do_not_receive_each_others_outputs():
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
                    prompt="Compare the proposal",
                    strategy="parallel",
                    agent_ids=["agent-1", "agent-2"],
                    web_search=False,
                ),
            )
            assert run.status == "completed"
            assert [call["context"] for call in llm.calls] == [[], []]
        await engine.dispose()

    asyncio.run(scenario())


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


def test_each_agent_runs_a_role_focused_search_and_receives_its_sources():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm, web_searcher=searcher).execute(
                session,
                RunCreate(
                    prompt="Compare battery recycling technologies",
                    strategy="parallel",
                    agent_ids=["agent-1", "agent-2"],
                    web_search=True,
                ),
            )
            assert run.status == "completed"
            assert len(searcher.queries) == 2
            assert searcher.queries[0][1] == "Researcher-agent-1-R1"
            assert searcher.queries[1][1] == "Reviewer-agent-2-R1"
            assert "Specialist research focus: Research" in searcher.queries[0][0]
            assert "Specialist research focus: Review" in searcher.queries[1][0]
            assert [call["web_evidence"][0].source_id for call in llm.calls] == [
                "researcher-agent-1-r1-S1",
                "reviewer-agent-2-r1-S1",
            ]
            researcher_step = next(step for step in run.steps if step.agent_name == "Researcher")
            assert "https://example.org/researcher" in researcher_step.input_summary
            assert "retrieving 1 distinct source" in researcher_step.input_summary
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
                    "instructions": agent.research_instructions,
                    "evidence_count": len(web_evidence or []),
                }
            )
            if history:
                return ResearchDecision(
                    query=f"{agent.role} independent corroborating evidence",
                    rationale="Add independent corroboration.",
                    stop=False,
                )
            return ResearchDecision(
                query=f"{agent.role} official battery recycling evidence",
                rationale="Establish specialist baseline evidence.",
                stop=False,
            )

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = SelfDirectedLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            agents = _create_agents()
            agents[1].max_research_searches = 1
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm, web_searcher=searcher).execute(
                session,
                RunCreate(
                    prompt="Compare battery recycling technologies",
                    strategy="parallel",
                    agent_ids=["agent-1", "agent-2"],
                    web_search=True,
                ),
            )
            assert run.status == "completed"
            assert len(searcher.queries) == 3
            assert len(llm.plans) == 3
            assert [plan["agent"] for plan in llm.plans] == [
                "Researcher",
                "Researcher",
                "Reviewer",
            ]
            assert llm.plans[1]["history"] == [
                "Research official battery recycling evidence"
            ]
            assert llm.plans[1]["evidence_count"] == 1
            assert "official technical sources" in llm.plans[0]["instructions"]
            researcher_call = next(call for call in llm.calls if call["agent"] == "Researcher")
            reviewer_call = next(call for call in llm.calls if call["agent"] == "Reviewer")
            assert len(researcher_call["web_evidence"]) == 2
            assert len(reviewer_call["web_evidence"]) == 1
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_can_disable_its_own_web_research_profile():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            agents = _create_agents()
            agents[0].web_research_enabled = False
            session.add_all(agents)
            await session.commit()
            run = await AgentOrchestrator(llm, web_searcher=searcher).execute(
                session,
                RunCreate(
                    prompt="Compare battery recycling technologies",
                    strategy="parallel",
                    agent_ids=["agent-1", "agent-2"],
                    web_search=True,
                ),
            )
            assert run.status == "completed"
            assert len(searcher.queries) == 1
            researcher_step = next(step for step in run.steps if step.agent_name == "Researcher")
            assert "disabled in this agent's individual profile" in researcher_step.input_summary
        await engine.dispose()

    asyncio.run(scenario())

def test_consensus_synthesis_receives_sources_collected_by_agents():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm, web_searcher=searcher).execute(
                session,
                RunCreate(
                    prompt="Compare battery recycling technologies",
                    strategy="consensus",
                    agent_ids=["agent-1", "agent-2"],
                    web_search=True,
                ),
            )
            assert run.status == "completed"
            synthesis_call = next(call for call in llm.calls if call["is_synthesis"])
            assert {source.source_id for source in synthesis_call["web_evidence"]} == {
                "researcher-agent-1-r1-S1",
                "reviewer-agent-2-r1-S1",
            }
            assert "no additional search was run" in synthesis_call["web_search_status"]
        await engine.dispose()

    asyncio.run(scenario())


def test_web_search_can_be_disabled_for_a_run():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        searcher = StubWebSearch()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm, web_searcher=searcher).execute(
                session,
                RunCreate(
                    prompt="Compare battery recycling technologies",
                    strategy="parallel",
                    agent_ids=["agent-1", "agent-2"],
                    web_search=False,
                ),
            )
            assert run.status == "completed"
            assert searcher.queries == []
            assert all(not call["web_evidence"] for call in llm.calls)
        await engine.dispose()

    asyncio.run(scenario())

def test_requested_agent_order_is_preserved_for_sequential_runs():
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
                    prompt="Review the proposal",
                    strategy="sequential",
                    agent_ids=["agent-2", "agent-1"],
                    web_search=False,
                ),
            )
            assert [call["agent"] for call in llm.calls] == ["Reviewer", "Researcher"]
            assert run.result == "Answer from Researcher"
        await engine.dispose()

    asyncio.run(scenario())


def test_consensus_keeps_independent_answers_if_synthesis_fails():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM(fail_synthesis=True)
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(prompt="Compare the options", strategy="consensus", agent_ids=["agent-1", "agent-2"], web_search=False),
            )
            assert run.status == "partial"
            assert "Answer from Researcher" in run.result
            assert "Answer from Reviewer" in run.result
            assert llm.calls[-1]["context"] == [("Researcher", "Answer from Researcher"), ("Reviewer", "Answer from Reviewer")]
            assert any(step.status == "failed" for step in run.steps)
        await engine.dispose()

    asyncio.run(scenario())


def test_cancelled_run_is_marked_terminal_instead_of_stuck_running():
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
                    RunCreate(prompt="Do a slow task", strategy="parallel", agent_ids=["agent-1"], web_search=False),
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
