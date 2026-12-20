import asyncio
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent_core import (
    _insert_memory_entry_or_get_existing,
    _specialist_name_exists,
    allocate_agent_budget,
    _currency,
    create_specialist_agent,
    ecosystem_budget_snapshot,
    ensure_ecosystem_budget,
    ecosystem_usage_snapshot,
    load_agent_memory,
    load_workflow_memory,
    normalize_delegation_contract,
    record_agent_usage,
    record_budget_expense,
    remember_agent_turn,
    search_workflow_memory,
    set_specialist_connection,
    set_specialist_dependency,
    update_ecosystem_budget,
)
from app.models import (
    Agent, AgentBudgetAllocation, AgentMemoryEntry, AgentUsageRecord, Base,
    BudgetTransaction, EcosystemBudget, RunRecord, WorkflowDiagram, WorkflowMemoryEntry,
    WorkspaceRepository,
    WorkspaceRepositoryFile,
)


def _agent(agent_id: str, name: str) -> Agent:
    return Agent(
        id=agent_id,
        name=name,
        model="openai/gpt-4o-mini",
        system_prompt="You are a reliable autonomous specialist.",
        query="Handle the supplied task.",
    )


def _run(run_id: str) -> RunRecord:
    return RunRecord(
        id=run_id, prompt="Task", strategy="workflow", status="completed"
    )


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    return engine, sessions


def test_specialist_delegation_contract_normalizes_and_bounds_acceptance_criteria():
    contract = normalize_delegation_contract(
        [
            "  Include   three quantified customer segments. ",
            "Cite the source and date for market-size assumptions.",
        ],
        " Markdown decision memo with an assumptions table ",
        "work-02",
        ["research", "market_analysis"],
        "Research the market and compare three providers.",
        ["work-01"],
        2,
        "User brief, market evidence and confirmed constraints",
        "Markdown market brief with three quantified segments",
        "All market-size claims cite dated evidence.",
    )

    assert contract == {
        "version": 4,
        "work_unit_id": "work-02",
        "work_unit_objective": "Research the market and compare three providers.",
        "capability_domains": ["research", "market_analysis"],
        "work_unit_dependencies": ["work-01"],
        "parallel_wave": 2,
        "work_unit_inputs": "User brief, market evidence and confirmed constraints",
        "work_unit_outputs": "Markdown market brief with three quantified segments",
        "work_unit_acceptance_checks": "All market-size claims cite dated evidence.",
        "acceptance_criteria": [
            "Include three quantified customer segments.",
            "Cite the source and date for market-size assumptions.",
        ],
        "deliverable_format": "Markdown decision memo with an assumptions table",
    }

    with pytest.raises(ValueError, match="at most 8"):
        normalize_delegation_contract(["Criterion number one"] * 9)
    with pytest.raises(ValueError, match="must be unique"):
        normalize_delegation_contract(["Provide source links", "  PROVIDE SOURCE LINKS "])
    with pytest.raises(ValueError, match="3-500 characters"):
        normalize_delegation_contract(["x"])
    with pytest.raises(ValueError, match="cannot exceed 160"):
        normalize_delegation_contract([], "x" * 161)
    with pytest.raises(ValueError, match="valid 1-48 character identifier"):
        normalize_delegation_contract([], "", "invalid id")
    with pytest.raises(ValueError, match="at most 10 capability domains"):
        normalize_delegation_contract([], "", None, [f"domain_{i}" for i in range(11)])
    with pytest.raises(ValueError, match="must be unique"):
        normalize_delegation_contract([], "", None, ["research", "Research"])
    with pytest.raises(ValueError, match="cannot exceed 1200 characters"):
        normalize_delegation_contract([], "", None, [], "x" * 1201)
    with pytest.raises(ValueError, match="at most 5 work-unit dependencies"):
        normalize_delegation_contract([], "", "work-06", [], "", ["work-01"] * 6)
    with pytest.raises(ValueError, match="must be unique"):
        normalize_delegation_contract([], "", "work-06", [], "", ["work-01", "work-01"])
    with pytest.raises(ValueError, match="cannot depend on itself"):
        normalize_delegation_contract([], "", "work-02", [], "", ["work-02"])
    with pytest.raises(ValueError, match="integer from 1 to 5"):
        normalize_delegation_contract([], "", None, [], "", None, 0)
    with pytest.raises(ValueError, match="integer from 1 to 5"):
        normalize_delegation_contract([], "", None, [], "", None, True)
    with pytest.raises(ValueError, match="1-600 characters when supplied"):
        normalize_delegation_contract([], "", None, [], "", None, None, " " * 5)
    with pytest.raises(ValueError, match="must be text or null"):
        normalize_delegation_contract([], "", None, [], "", None, None, 123)
    with pytest.raises(ValueError, match="1-600 characters when supplied"):
        normalize_delegation_contract([], "", None, [], "", None, None, "x" * 601)

    from app.agent_core import _render_delegation_contract_instruction
    instruction = _render_delegation_contract_instruction(contract)
    assert "Parent-plan prerequisite work units: work-01" in instruction
    assert "parallel-ready wave (planning metadata only): 2" in instruction
    assert "Parent-plan work-unit inputs: User brief, market evidence and confirmed constraints" in instruction
    assert "Required parent-plan output deliverable: Markdown market brief with three quantified segments" in instruction
    assert "Parent-plan work-unit acceptance checks: All market-size claims cite dated evidence." in instruction


def test_resumed_memory_uses_last_updated_time_for_recall_without_pruning_durable_history():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("agent-resume", "Resumable Agent"))
            session.add_all([_run(f"resume-run-{index}") for index in range(13)])
            await session.commit()

            for index in range(12):
                await remember_agent_turn(
                    session,
                    agent_id="agent-resume",
                    run_id=f"resume-run-{index}",
                    task=f"Task {index} shared memory topic",
                    context=[("Brief", "Shared memory topic for recency testing.")],
                    response=f"Outcome {index}",
                    status="completed",
                )
            await session.commit()

            rows = list((await session.scalars(
                select(AgentMemoryEntry).where(
                    AgentMemoryEntry.agent_id == "agent-resume"
                )
            )).all())
            for index, row in enumerate(rows):
                row.created_at = datetime(2020, 1, 1) + timedelta(days=index)
                row.updated_at = datetime(2021, 1, 1) + timedelta(days=index)

            resumed = next(row for row in rows if row.run_id == "resume-run-0")
            resumed.created_at = datetime(2000, 1, 1)
            resumed.updated_at = datetime(2099, 1, 1)
            stale = next(row for row in rows if row.run_id == "resume-run-11")
            stale.created_at = datetime(2090, 1, 1)
            stale.updated_at = datetime(2000, 1, 1)

            shared_rows = list((await session.scalars(
                select(WorkflowMemoryEntry).where(
                    WorkflowMemoryEntry.agent_id == "agent-resume"
                )
            )).all())
            for row in shared_rows:
                index = int(row.run_id.rsplit("-", 1)[-1])
                row.created_at = datetime(2020, 1, 1) + timedelta(days=index)
                row.updated_at = datetime(2021, 1, 1) + timedelta(days=index)
                if index == 0:
                    row.created_at = datetime(2000, 1, 1)
                    row.updated_at = datetime(2099, 1, 1)
                elif index == 11:
                    row.created_at = datetime(2090, 1, 1)
                    row.updated_at = datetime(2000, 1, 1)
            await session.commit()

            # Upserting a resumed session should refresh its recency. The
            # oldest-created row is retained; the newest-created stale row is pruned.
            await remember_agent_turn(
                session,
                agent_id="agent-resume",
                run_id="resume-run-12",
                task="Task 12 shared memory topic",
                context=[],
                response="Outcome 12",
                status="completed",
            )
            await session.commit()

            private_rows = list((await session.scalars(
                select(AgentMemoryEntry).where(
                    AgentMemoryEntry.agent_id == "agent-resume"
                )
            )).all())
            private_run_ids = {row.run_id for row in private_rows}
            assert len(private_rows) == 13
            assert "resume-run-0" in private_run_ids
            assert "resume-run-11" in private_run_ids

            private_memory = await load_agent_memory(
                session, agent_id="agent-resume"
            )
            assert "Outcome 0" in private_memory
            assert "Outcome 11" not in private_memory

            shared_memory = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-resume"],
            )
            assert "Outcome 0" in shared_memory
            assert "Outcome 11" not in shared_memory

            search = await search_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-resume"],
                query="shared memory",
                limit=1,
            )
            assert search["matches"][0]["task"] == "Task 0 shared memory topic"
            assert search["matches"][0]["updated_at"].startswith("2099-01-01")
        await engine.dispose()

    asyncio.run(scenario())


def test_same_run_revisions_preserve_private_and_sanitized_shared_attempt_history():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("revision-agent", "Revision Agent"))
            session.add(_run("revision-run"))
            await session.commit()

            await remember_agent_turn(
                session,
                agent_id="revision-agent",
                run_id="revision-run",
                task="Prepare the first project architecture.",
                context=[("Upstream brief", "Initial project requirements.")],
                response="First draft: a single-region deployment.",
                status="completed",
                tool_history=[{
                    "role": "tool",
                    "content": "PRIVATE_FIRST_ATTEMPT_TOOL_RESULT",
                }],
            )
            await remember_agent_turn(
                session,
                agent_id="revision-agent",
                run_id="revision-run",
                task="Revise the project architecture for regional resilience.",
                context=[("Upstream brief", "Updated regional-resilience requirements.")],
                response="Revised draft: paired regions with tested failover.",
                status="completed",
                tool_history=[{
                    "role": "tool",
                    "content": "PRIVATE_SECOND_ATTEMPT_TOOL_RESULT",
                }],
                private_context_sections=[(
                    "User feedback for this revision",
                    "Keep regional failure testing in scope.",
                )],
            )

            private_memory = await load_agent_memory(
                session,
                agent_id="revision-agent",
                query="regional resilience",
            )
            assert "First draft: a single-region deployment." in private_memory
            assert "Revised draft: paired regions with tested failover." in private_memory
            assert "Earlier invocation (superseded; status: completed)" in private_memory
            assert "PRIVATE_FIRST_ATTEMPT_TOOL_RESULT" in private_memory
            assert "PRIVATE_SECOND_ATTEMPT_TOOL_RESULT" in private_memory
            assert "Keep regional failure testing in scope." in private_memory

            shared_memory = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["revision-agent"],
                query="regional resilience",
            )
            assert "First draft: a single-region deployment." in shared_memory
            assert "Revised draft: paired regions with tested failover." in shared_memory
            assert "PRIVATE_FIRST_ATTEMPT_TOOL_RESULT" not in shared_memory
            assert "PRIVATE_SECOND_ATTEMPT_TOOL_RESULT" not in shared_memory
            assert "Keep regional failure testing in scope." not in shared_memory

            # Replaying the exact latest invocation is idempotent: it does not
            # add another superseded attempt or duplicate the memory row.
            await remember_agent_turn(
                session,
                agent_id="revision-agent",
                run_id="revision-run",
                task="Revise the project architecture for regional resilience.",
                context=[("Upstream brief", "Updated regional-resilience requirements.")],
                response="Revised draft: paired regions with tested failover.",
                status="completed",
                tool_history=[{
                    "role": "tool",
                    "content": "PRIVATE_SECOND_ATTEMPT_TOOL_RESULT",
                }],
                private_context_sections=[(
                    "User feedback for this revision",
                    "Keep regional failure testing in scope.",
                )],
            )
            rows = list((await session.scalars(
                select(AgentMemoryEntry).where(
                    AgentMemoryEntry.agent_id == "revision-agent",
                    AgentMemoryEntry.run_id == "revision-run",
                )
            )).all())
            assert len(rows) == 1
            assert rows[0].context_summary.count("Earlier invocation (superseded") == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_private_revision_feedback_survives_large_upstream_context_without_sharing():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("feedback-memory-agent", "Feedback Memory Agent"))
            session.add(_run("feedback-memory-run"))
            await session.commit()

            feedback = "Preserve the public API and add tested cross-region failover."
            await remember_agent_turn(
                session,
                agent_id="feedback-memory-agent",
                run_id="feedback-memory-run",
                task="Revise the architecture according to owner feedback.",
                context=[("Large inherited handoff", "X" * 9000)],
                private_context_sections=[("User feedback for this revision", feedback)],
                response="The revised architecture preserves compatibility.",
                status="completed",
            )

            private = await load_agent_memory(
                session,
                agent_id="feedback-memory-agent",
                query="cross-region failover",
            )
            shared = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["feedback-memory-agent"],
                query="cross-region failover",
            )
            assert feedback in private
            assert feedback not in shared
            assert len(private) <= 9500
            assert len(shared) <= 12500

        await engine.dispose()

    asyncio.run(scenario())


def test_private_memory_recall_combines_recent_context_with_relevant_older_sessions():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("memory-search-agent", "Memory Search Agent"))
            session.add_all([_run(f"memory-search-run-{index}") for index in range(15)])
            await session.commit()

            for index in range(15):
                task = f"Routine platform status note {index}"
                response = f"Routine baseline observation {index}"
                if index == 0:
                    task = "Investigate Falcon model quantization regression"
                    response = "The quantization regression affects the low-memory inference kernel."
                elif index == 1:
                    task = "Tối ưu định tuyến mô hình ngôn ngữ lớn"
                    response = "Đã xác định lỗi định tuyến mô hình khi chuyển vùng."
                await remember_agent_turn(
                    session,
                    agent_id="memory-search-agent",
                    run_id=f"memory-search-run-{index}",
                    task=task,
                    context=[],
                    response=response,
                    status="completed",
                )

            rows = list((await session.scalars(
                select(AgentMemoryEntry).where(
                    AgentMemoryEntry.agent_id == "memory-search-agent"
                )
            )).all())
            for row in rows:
                index = int(row.run_id.rsplit("-", 1)[-1])
                row.updated_at = datetime(2026, 1, 1) + timedelta(days=index)
            await session.commit()

            english_recall = await load_agent_memory(
                session,
                agent_id="memory-search-agent",
                query="Falcon quantization regression",
            )
            assert "Investigate Falcon model quantization regression" in english_recall
            assert "Routine platform status note 14" in english_recall
            assert "Routine platform status note 13" in english_recall
            assert "Routine platform status note 2" not in english_recall

            vietnamese_recall = await load_agent_memory(
                session,
                agent_id="memory-search-agent",
                query="định tuyến mô hình",
            )
            assert "Tối ưu định tuyến mô hình ngôn ngữ lớn" in vietnamese_recall

            recent_only = await load_agent_memory(
                session,
                agent_id="memory-search-agent",
            )
            assert "Routine platform status note 14" in recent_only
            assert "Investigate Falcon model quantization regression" not in recent_only

        await engine.dispose()

    asyncio.run(scenario())


def test_private_agent_memory_is_persisted_bounded_and_isolated():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add_all([_agent("agent-a", "Alpha"), _agent("agent-b", "Beta")])
            session.add_all([_run(f"run-{index}") for index in range(15)])
            session.add(_run("beta-run"))
            await session.commit()
            for index in range(15):
                await remember_agent_turn(
                    session,
                    agent_id="agent-a",
                    run_id=f"run-{index}",
                    task=f"Task {index}",
                    context=[("Upstream", "Shared workflow context")],
                    tool_history=[{
                        "role": "assistant",
                        "content": "Checking the project.",
                        "tool_calls": [{
                            "function": {"name": "inspect_repository", "arguments": "{}"}
                        }],
                    }],
                    response=f"Outcome {index}",
                    status="completed",
                )
            await remember_agent_turn(
                session,
                agent_id="agent-b",
                run_id="beta-run",
                task="A different private task",
                context=[],
                response="Beta-only outcome",
                status="completed",
            )
            await session.commit()
            alpha_memory = await load_agent_memory(session, agent_id="agent-a")
            beta_memory = await load_agent_memory(session, agent_id="agent-b")
            assert "Outcome 14" in alpha_memory
            assert "Outcome 0" not in alpha_memory
            assert "inspect_repository" in alpha_memory
            assert "Beta-only outcome" not in alpha_memory
            assert "Outcome 14" not in beta_memory
            assert "Beta-only outcome" in beta_memory
            rows = list((await session.scalars(
                select(AgentMemoryEntry).where(AgentMemoryEntry.agent_id == "agent-a")
            )).all())
            assert len(rows) == 15
            assert {row.run_id for row in rows} == {f"run-{index}" for index in range(15)}
            await remember_agent_turn(
                session,
                agent_id="agent-a",
                run_id="run-14",
                task="Revised task",
                context=[],
                response="Updated outcome",
                status="completed",
            )
            await session.commit()
            duplicate_rows = list((await session.scalars(
                select(AgentMemoryEntry).where(
                    AgentMemoryEntry.agent_id == "agent-a",
                    AgentMemoryEntry.run_id == "run-14",
                )
            )).all())
            assert len(duplicate_rows) == 1
            assert duplicate_rows[0].response == "Updated outcome"
        await engine.dispose()
    asyncio.run(scenario())




def test_shared_workflow_memory_excludes_private_tool_history():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(_agent("agent-private", "Private Agent"))
            session.add(_run("private-run"))
            await session.commit()

            await remember_agent_turn(
                session,
                agent_id="agent-private",
                run_id="private-run",
                task="Summarize the approved project brief.",
                context=[("Upstream", "Shared project brief for the workflow.")],
                tool_history=[
                    {
                        "role": "assistant",
                        "content": "Reading the specifically requested mailbox item.",
                        "tool_calls": [{
                            "function": {
                                "name": "google_workspace_operation",
                                "arguments": (
                                    '{"operation":"read_gmail_message",'
                                    '"message_id":"private-message-123"}'
                                ),
                            }
                        }],
                    },
                    {
                        "role": "tool",
                        "content": "PRIVATE_MAIL_BODY_SENTINEL",
                    },
                ],
                response="The requested message confirms the project deadline.",
                status="completed",
            )
            await session.commit()

            private_memory = await load_agent_memory(
                session, agent_id="agent-private"
            )
            shared_memory = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-private"],
            )
            assert "PRIVATE_MAIL_BODY_SENTINEL" in private_memory
            assert "read_gmail_message" in private_memory
            assert "Shared project brief" in shared_memory
            assert "PRIVATE_MAIL_BODY_SENTINEL" not in shared_memory
            assert "read_gmail_message" not in shared_memory

            # Older releases copied private transcripts into shared context_summary.
            # Readers must suppress those legacy records as well as new writes.
            row = await session.scalar(select(WorkflowMemoryEntry))
            row.context_summary = (
                "Upstream: Shared project brief for the workflow.\n\n"
                "Prior tool conversation:\n"
                "tool: PRIVATE_MAIL_BODY_SENTINEL"
            )
            await session.commit()

            legacy_shared = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-private"],
            )
            assert "Shared project brief" in legacy_shared
            assert "PRIVATE_MAIL_BODY_SENTINEL" not in legacy_shared

            search_result = await search_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-private"],
                query="PRIVATE_MAIL_BODY_SENTINEL",
            )
            assert search_result["match_count"] == 0
            # The query is echoed as request metadata; inspect only returned data.
            assert "PRIVATE_MAIL_BODY_SENTINEL" not in str(search_result["matches"])
        await engine.dispose()

    asyncio.run(scenario())


def test_shared_workflow_memory_is_visible_only_to_current_participants():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add_all([
                _agent("agent-a", "Alpha"),
                _agent("agent-b", "Beta"),
                _agent("agent-outsider", "Outside agent"),
            ])
            session.add_all([_run("run-a"), _run("run-b"), _run("run-outside"), _run("current-run")])
            await session.commit()

            await remember_agent_turn(
                session, agent_id="agent-a", run_id="run-a",
                task="Plan the workflow architecture.",
                context=[("Input", "The first workflow session began with a project brief.")],
                response="Alpha's shared architecture decision.",
                status="completed",
            )
            await remember_agent_turn(
                session, agent_id="agent-b", run_id="run-b",
                task="Review the architecture.",
                context=[("Alpha", "Alpha's shared architecture decision.")],
                response="Beta's review decision.",
                status="completed",
            )
            await remember_agent_turn(
                session, agent_id="agent-outsider", run_id="run-outside",
                task="An unrelated private workflow.",
                context=[],
                response="Outside agent's unrelated result.",
                status="completed",
            )
            await remember_agent_turn(
                session, agent_id="agent-b", run_id="current-run",
                task="Current session result.",
                context=[],
                response="This run must not be recalled as prior history.",
                status="completed",
            )
            await session.commit()

            shared = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-a", "agent-b"],
                exclude_run_id="current-run",
            )
            assert "Alpha's shared architecture decision." in shared
            assert "Beta's review decision." in shared
            assert "Outside agent's unrelated result." not in shared
            assert "This run must not be recalled as prior history." not in shared
            assert "private agent repositories and private working memory" in shared

            rows = list((await session.scalars(select(WorkflowMemoryEntry))).all())
            assert len(rows) == 4
        await engine.dispose()
    asyncio.run(scenario())


def test_shared_workflow_memory_search_recovers_older_participant_history():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add_all([
                _agent("agent-a", "Alpha"),
                _agent("agent-b", "Beta"),
                _agent("agent-outsider", "Outside agent"),
            ])
            run_ids = ["old-plan-run"] + [f"recent-run-{index}" for index in range(10)] + [
                "outsider-run", "current-run",
            ]
            session.add_all([_run(run_id) for run_id in run_ids])
            await session.commit()

            await remember_agent_turn(
                session,
                agent_id="agent-a",
                run_id="old-plan-run",
                task="Design the OpenStack cloud failover architecture.",
                context=[("Brief", "The deployment must survive a regional outage.")],
                response="Use paired regions with automated failover and tested recovery.",
                status="completed",
            )
            for index in range(10):
                await remember_agent_turn(
                    session,
                    agent_id="agent-b",
                    run_id=f"recent-run-{index}",
                    task=f"Routine workflow note {index}.",
                    context=[],
                    response=f"Routine contribution {index}.",
                    status="completed",
                )
            await remember_agent_turn(
                session,
                agent_id="agent-outsider",
                run_id="outsider-run",
                task="OpenStack cloud failover for an unrelated workflow.",
                context=[],
                response="Outside agent secret contribution.",
                status="completed",
            )
            await remember_agent_turn(
                session,
                agent_id="agent-b",
                run_id="current-run",
                task="OpenStack cloud failover in the current run.",
                context=[],
                response="Current run result must not be searchable as history.",
                status="completed",
            )
            await session.commit()

            recent = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-a", "agent-b"],
            )
            assert "paired regions with automated failover" not in recent

            relevant_recall = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-a", "agent-b"],
                exclude_run_id="current-run",
                query="OpenStack cloud failover",
            )
            assert "paired regions with automated failover" in relevant_recall
            assert "Routine contribution 9" in relevant_recall
            assert "Outside agent secret contribution" not in relevant_recall
            assert "Current run result must not be recalled" not in relevant_recall
            assert "Recent contributions and older task-relevant history are included" in relevant_recall

            result = await search_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-a", "agent-b"],
                query="OpenStack cloud failover",
                exclude_run_id="current-run",
                limit=5,
            )
            assert result["searched_entries"] == 11
            assert result["match_count"] == 1
            assert result["matches"][0]["agent_name"] == "Alpha"
            assert "paired regions with automated failover" in result["matches"][0]["outcome"]
            assert "Outside agent secret contribution" not in str(result)
            assert "Current run result must not be searchable" not in str(result)
            assert "private agent repositories" in result["scope"].lower()

            with pytest.raises(ValueError, match="limit"):
                await search_workflow_memory(
                    session,
                    agent_ids=["agent-a"],
                    query="OpenStack",
                    limit=11,
                )
            with pytest.raises(ValueError, match="searchable word"):
                await search_workflow_memory(
                    session,
                    agent_ids=["agent-a"],
                    query="the and",
                )
        await engine.dispose()
    asyncio.run(scenario())


def test_budget_currency_codes_must_exist_in_iso_4217():
    assert _currency("usd") == "USD"
    assert _currency("eur") == "EUR"
    for invalid in ("ÅBC", "US1", "US", "USDD", "ZZZ"):
        with pytest.raises(ValueError, match="ISO 4217"):
            _currency(invalid)


def test_budget_allocations_expenses_and_idempotency_are_enforced():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add_all([_agent("agent-a", "Alpha"), _agent("agent-b", "Beta")])
            session.add(_run("run-1"))
            session.add(_run("run-2"))
            await session.commit()
            await update_ecosystem_budget(
                session, total_limit=Decimal("100.00"), currency="USD"
            )
            allocation = await allocate_agent_budget(
                session, target_agent_id="agent-a", amount="60.00"
            )
            assert allocation.allocated_amount == Decimal("60.000000")
            await allocate_agent_budget(
                session, target_agent_id="agent-b", amount="40.00"
            )
            with pytest.raises(ValueError, match="Currency cannot change"):
                await update_ecosystem_budget(
                    session, total_limit="100.00", currency="EUR"
                )
            with pytest.raises(ValueError, match="unallocated"):
                await allocate_agent_budget(
                    session, target_agent_id="agent-a", amount="70.00"
                )

            first = await record_budget_expense(
                session,
                agent_id="agent-a",
                run_id="run-1",
                amount="20.50",
                category="research",
                note="Verified research API invoice.",
                idempotency_key="run-1:agent-a:research",
            )
            repeated = await record_budget_expense(
                session,
                agent_id="agent-a",
                run_id="run-1",
                amount="20.50",
                category="research",
                note="Same invocation retry.",
                idempotency_key="run-1:agent-a:research",
            )
            assert first.id == repeated.id
            # A retry may refresh its explanatory note, but it must not move
            # the same idempotency key to another run or expense category.
            with pytest.raises(ValueError, match="different expense"):
                await record_budget_expense(
                    session,
                    agent_id="agent-a",
                    run_id="run-2",
                    amount="20.50",
                    category="research",
                    note="Misattributed retry.",
                    idempotency_key="run-1:agent-a:research",
                )
            with pytest.raises(ValueError, match="different expense"):
                await record_budget_expense(
                    session,
                    agent_id="agent-a",
                    run_id="run-1",
                    amount="20.50",
                    category="build",
                    note="Reclassified retry.",
                    idempotency_key="run-1:agent-a:research",
                )
            with pytest.raises(ValueError, match="180 characters"):
                await record_budget_expense(
                    session,
                    agent_id="agent-a",
                    run_id="run-1",
                    amount="1.00",
                    category="research",
                    note="Oversized key should not be truncated.",
                    idempotency_key="x" * 181,
                )
            with pytest.raises(ValueError, match="remaining allocation"):
                await record_budget_expense(
                    session,
                    agent_id="agent-a",
                    run_id="run-2",
                    amount="40.00",
                    category="build",
                    note="Would exceed the agent allocation.",
                    idempotency_key="run-2:agent-a:build",
                )
            await session.commit()
            snapshot = await ecosystem_budget_snapshot(session)
            assert snapshot["total_limit"] == Decimal("100.000000")
            assert snapshot["total_allocated"] == Decimal("100.000000")
            assert snapshot["total_spent"] == Decimal("20.500000")
            assert snapshot["available"] == Decimal("79.500000")
            expenses = list((await session.scalars(select(BudgetTransaction))).all())
            allocations = list((await session.scalars(select(AgentBudgetAllocation))).all())
            assert len(expenses) == 1
            assert len(allocations) == 2
        await engine.dispose()
    asyncio.run(scenario())


def test_agent_specific_allocation_caps_expenses_without_global_budget_ceiling():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            agent = _agent("unlimited-ledger-capped-agent", "Capped specialist")
            session.add(agent)
            session.add(_run("unlimited-ledger-run"))
            await session.commit()

            allocation = await allocate_agent_budget(
                session,
                target_agent_id=agent.id,
                amount="10.00",
            )
            assert allocation.allocated_amount == Decimal("10.000000")
            assert allocation.currency == "USD"

            first = await record_budget_expense(
                session,
                agent_id=agent.id,
                run_id="unlimited-ledger-run",
                amount="7.00",
                category="research",
                note="Verified actual research invoice.",
                idempotency_key="unlimited-ledger-run:agent:expense-one",
            )
            assert first.amount == Decimal("7.000000")

            with pytest.raises(ValueError, match="remaining allocation"):
                await record_budget_expense(
                    session,
                    agent_id=agent.id,
                    run_id="unlimited-ledger-run",
                    amount="3.01",
                    category="research",
                    note="Would exceed the child-specific expense ceiling.",
                    idempotency_key="unlimited-ledger-run:agent:expense-two",
                )

            snapshot = await ecosystem_budget_snapshot(session)
            assert snapshot["total_limit"] is None
            assert snapshot["total_allocated"] == Decimal("10.000000")
            assert snapshot["total_spent"] == Decimal("7.000000")

        await engine.dispose()

    asyncio.run(scenario())


def test_specialist_creation_assigns_parent_defined_expense_recording_ceiling():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        parent = _agent("delegated-budget-parent", "Budget parent")
        async with sessions() as session:
            session.add(parent)
            await session.commit()

            child, linked = await create_specialist_agent(
                session,
                parent=parent,
                name="Capped research specialist",
                query="Prepare a scoped research deliverable.",
                system_prompt="You are a specialist completing scoped work.",
                budget_limit="18.75",
            )
            allocation = await session.scalar(
                select(AgentBudgetAllocation).where(
                    AgentBudgetAllocation.agent_id == child.id
                )
            )
            assert linked is True
            assert allocation is not None
            assert allocation.allocated_amount == Decimal("18.750000")
            assert allocation.currency == "USD"
            assert allocation.allocated_by_agent_id == parent.id
            assert child.config["delegation_contract"]["budget_limit"] == "18.750000"
            assert child.config["delegation_contract"]["budget_currency"] == "USD"
            assert "expense-recording ceiling" in child.system_prompt
            assert "not permission to make a purchase" in child.system_prompt

        await engine.dispose()

    asyncio.run(scenario())


def test_specialist_budget_allocation_failure_does_not_leave_or_link_a_child():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        parent = _agent("delegated-budget-limited-parent", "Budget-limited parent")
        async with sessions() as session:
            session.add(parent)
            await session.commit()
            await update_ecosystem_budget(session, total_limit="5.00")

            with pytest.raises(ValueError, match="unallocated"):
                await create_specialist_agent(
                    session,
                    parent=parent,
                    name="Unaffordable specialist",
                    query="Complete a scoped deliverable.",
                    system_prompt="You are a specialist completing scoped work.",
                    budget_limit="10.00",
                )

            assert await session.scalar(
                select(Agent.id).where(Agent.name == "Unaffordable specialist")
            ) is None
            diagram = await session.get(WorkflowDiagram, "workspace")
            assert diagram is not None
            assert diagram.node_ids == []
            assert diagram.connections == []

        await engine.dispose()

    asyncio.run(scenario())


def test_agents_can_allocate_only_to_themselves_or_direct_specialist_children():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        parent = _agent("budget-parent", "Parent")
        child = _agent("budget-child", "Child")
        child.parent_agent_id = parent.id
        peer = _agent("budget-peer", "Peer")
        other_parent = _agent("budget-other-parent", "Other parent")
        grandchild = _agent("budget-grandchild", "Grandchild")
        grandchild.parent_agent_id = child.id
        async with sessions() as session:
            session.add_all([parent, child, peer, other_parent, grandchild])
            await session.commit()
            await update_ecosystem_budget(session, total_limit="100.00")

            own = await allocate_agent_budget(
                session, target_agent_id=parent.id, amount="10.00",
                allocated_by_agent_id=parent.id,
            )
            assert own.agent_id == parent.id
            child_allocation = await allocate_agent_budget(
                session, target_agent_id=child.id, amount="20.00",
                allocated_by_agent_id=parent.id,
            )
            assert child_allocation.agent_id == child.id

            for target_id in (peer.id, other_parent.id, grandchild.id):
                with pytest.raises(ValueError, match="direct specialist children"):
                    await allocate_agent_budget(
                        session, target_agent_id=target_id, amount="5.00",
                        allocated_by_agent_id=parent.id,
                    )

            # A child cannot reallocate its parent's or a sibling's budget.
            with pytest.raises(ValueError, match="direct specialist children"):
                await allocate_agent_budget(
                    session, target_agent_id=parent.id, amount="5.00",
                    allocated_by_agent_id=child.id,
                )
            await allocate_agent_budget(
                session, target_agent_id=peer.id, amount="5.00"
            )

        await engine.dispose()

    asyncio.run(scenario())


def test_budget_allocation_refreshes_the_locked_ledger_before_enforcing_ceiling():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([_agent("agent-a", "Alpha"), _agent("agent-b", "Beta")])
            await session.commit()
            await update_ecosystem_budget(
                session, total_limit=Decimal("100.00"), currency="USD"
            )
            await allocate_agent_budget(
                session, target_agent_id="agent-a", amount="40.00"
            )

            # Simulate a different owner request lowering the persisted ceiling
            # after this session loaded the ORM object but before its lock read.
            original_scalar = session.scalar
            changed = False

            async def scalar_with_concurrent_budget_update(statement, *args, **kwargs):
                nonlocal changed
                entity = statement.column_descriptions[0].get("entity")
                if entity is EcosystemBudget and not changed:
                    changed = True
                    await session.execute(
                        update(EcosystemBudget)
                        .where(EcosystemBudget.id == "workspace")
                        .values(total_limit=Decimal("50.00"))
                        .execution_options(synchronize_session=False)
                    )
                return await original_scalar(statement, *args, **kwargs)

            session.scalar = scalar_with_concurrent_budget_update
            try:
                with pytest.raises(ValueError, match="unallocated"):
                    await allocate_agent_budget(
                        session, target_agent_id="agent-b", amount="20.00"
                    )
            finally:
                session.scalar = original_scalar

            assert changed is True
            assert (await session.get(EcosystemBudget, "workspace")).total_limit == Decimal("50.00")

        await engine.dispose()

    asyncio.run(scenario())


def test_budget_expense_rechecks_idempotency_after_acquiring_ledger_lock():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("agent-a", "Alpha"))
            session.add(_run("run-1"))
            await session.commit()
            await update_ecosystem_budget(
                session, total_limit=Decimal("100.00"), currency="USD"
            )
            await allocate_agent_budget(
                session, target_agent_id="agent-a", amount="100.00"
            )

            original_scalar = session.scalar
            inserted = False
            key = "run-1:agent-a:concurrent-retry"
            concurrent_transaction = BudgetTransaction(
                id="concurrent-transaction",
                agent_id="agent-a",
                run_id="run-1",
                amount=Decimal("10.00"),
                currency="USD",
                category="research",
                note="The first request committed while the retry waited.",
                idempotency_key=key,
            )

            async def scalar_with_concurrent_retry(statement, *args, **kwargs):
                nonlocal inserted
                entity = statement.column_descriptions[0].get("entity")
                if entity is EcosystemBudget and not inserted:
                    inserted = True
                    session.add(concurrent_transaction)
                    await session.flush()
                return await original_scalar(statement, *args, **kwargs)

            session.scalar = scalar_with_concurrent_retry
            try:
                replay = await record_budget_expense(
                    session,
                    agent_id="agent-a",
                    run_id="run-1",
                    amount="10.00",
                    category="research",
                    note="Retry after the original request committed.",
                    idempotency_key=key,
                )
            finally:
                session.scalar = original_scalar

            assert inserted is True
            assert replay.id == "concurrent-transaction"
            await session.commit()
            rows = list((await session.scalars(select(BudgetTransaction))).all())
            assert len(rows) == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_specialist_agent_inherits_runtime_and_is_linked_to_parent():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            parent = _agent("parent", "Parent")
            parent.max_tokens = 2048
            parent.web_research_enabled = False
            parent.max_research_searches = 1
            session.add(parent)
            session.add(WorkflowDiagram(
                id="workspace",
                node_ids=["parent"],
                positions={"parent": {"x": 100, "y": 80}},
                scales={"parent": 1.0},
                connections=[],
            ))
            await session.commit()
            child, linked = await create_specialist_agent(
                session,
                parent=parent,
                name="Documentation specialist",
                description="Researches official product documentation.",
                query="Research the official API documentation and summarize integration steps.",
                system_prompt="You are a documentation research specialist. Cite official sources.",
                acceptance_criteria=["Document the official API integration sequence."],
                deliverable_format="Markdown implementation guide",
                work_unit_id="work-02",
                capability_domains=["research", "engineering"],
                work_unit_objective="Research the official API documentation and summarize integration steps.",
            )
            await session.commit()
            assert child.parent_agent_id == "parent"
            assert child.model == parent.model
            assert child.max_tokens == 2048
            assert child.web_research_enabled is False
            assert linked is True
            assert child.config["delegation_contract"]["version"] == 4
            assert child.config["delegation_contract"]["work_unit_id"] == "work-02"
            assert child.config["delegation_contract"]["work_unit_objective"] == (
                "Research the official API documentation and summarize integration steps."
            )
            assert child.config["delegation_contract"]["capability_domains"] == [
                "research", "engineering"
            ]
            assert "Parent plan work-unit reference: work-02" in child.system_prompt
            assert "Task capability-domain labels" in child.system_prompt
            diagram = await session.get(WorkflowDiagram, "workspace")
            assert child.id in diagram.node_ids
            assert {
                "source_id": "parent",
                "source_port": "output",
                "target_id": child.id,
                "target_port": "input",
            } in diagram.connections
            assert diagram.positions[child.id]["x"] == 380.0
            private_repository = await session.scalar(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.scope == "agent",
                    WorkspaceRepository.owner_agent_id == child.id,
                )
            )
            assert private_repository is not None
            assert private_repository.agent_ids == [child.id]
        await engine.dispose()
    asyncio.run(scenario())



def test_specialist_creation_rejects_cyclic_parent_hierarchies():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            first = _agent("cycle-parent-a", "Cycle parent A")
            second = _agent("cycle-parent-b", "Cycle parent B")
            first.parent_agent_id = second.id
            second.parent_agent_id = first.id
            session.add_all([first, second])
            await session.commit()

            with pytest.raises(ValueError, match="parent hierarchy contains a cycle"):
                await create_specialist_agent(
                    session,
                    parent=first,
                    name="Cycle blocked specialist",
                    query="Handle a task without entering a cyclic hierarchy.",
                    system_prompt="You are a focused project specialist.",
                )
            assert await session.scalar(
                select(Agent.id).where(Agent.name == "Cycle blocked specialist")
            ) is None
        await engine.dispose()

    asyncio.run(scenario())


def test_specialist_name_stream_closes_when_match_is_found_early():
    class FakeScalarStream:
        def __init__(self, values):
            self.values = list(values)
            self.index = 0
            self.closed = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self.index >= len(self.values):
                raise StopAsyncIteration
            value = self.values[self.index]
            self.index += 1
            return value

        async def close(self):
            self.closed = True

    class FakeSession:
        def __init__(self, values):
            self.stream = FakeScalarStream(values)

        async def stream_scalars(self, statement):
            return self.stream

    async def scenario():
        session = FakeSession(["Straße specialist", "A later agent"])
        assert await _specialist_name_exists(session, "STRASSE SPECIALIST")
        assert session.stream.closed

        session = FakeSession(["An unrelated agent"])
        assert not await _specialist_name_exists(session, "Missing specialist")
        assert session.stream.closed

    asyncio.run(scenario())


def test_specialist_creation_rejects_duplicate_names():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            parent = _agent("parent", "Parent")
            session.add(parent)
            await session.commit()
            with pytest.raises(ValueError, match="already exists"):
                await create_specialist_agent(
                    session,
                    parent=parent,
                    name="PARENT",
                    query="Prepare a technical review.",
                    system_prompt="You are a technical reviewer.",
                )
        await engine.dispose()
    asyncio.run(scenario())


def test_specialist_name_uniqueness_uses_unicode_casefold_and_normalized_whitespace():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            parent = _agent("unicode-name-parent", "Unicode Parent")
            session.add(parent)
            session.add(Agent(
                id="unicode-name-existing",
                name="Straße   specialist",
                model="openai/gpt-4o-mini",
                system_prompt="You are a reliable autonomous specialist.",
                query="Handle the supplied task.",
            ))
            session.add(WorkflowDiagram(
                id="workspace", node_ids=[parent.id], positions={}, scales={}, connections=[]
            ))
            await session.commit()
            with pytest.raises(ValueError, match="already exists"):
                await create_specialist_agent(
                    session,
                    parent=parent,
                    name="ＳＴＲＡＳＳＥ specialist",
                    query="Prepare a technical review.",
                    system_prompt="You are a technical reviewer.",
                )
            assert await session.scalar(
                select(Agent.id).where(Agent.id == "unicode-name-existing")
            ) == "unicode-name-existing"
        await engine.dispose()
    asyncio.run(scenario())


def test_agent_usage_meter_aggregates_only_provider_reported_tokens():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add_all([_agent("agent-a", "Alpha"), _agent("agent-b", "Beta")])
            session.add_all([_run("run-1"), _run("run-2")])
            await session.commit()
            await record_agent_usage(
                session, agent_id="agent-a", run_id="run-1",
                model="openai/gpt-4o-mini", operation="research_plan",
                input_tokens=120, output_tokens=30, total_tokens=150,
            )
            await record_agent_usage(
                session, agent_id="agent-a", run_id="run-1",
                model="openai/gpt-4o-mini", operation="tool_completion",
                input_tokens=250, output_tokens=50, total_tokens=300,
            )
            await record_agent_usage(
                session, agent_id="agent-b", run_id="run-2",
                model="ollama/qwen3", operation="completion",
                input_tokens=40, output_tokens=10, total_tokens=50,
            )
            await session.commit()
            snapshot = await ecosystem_usage_snapshot(session)
            assert snapshot["input_tokens"] == 410
            assert snapshot["output_tokens"] == 90
            assert snapshot["total_tokens"] == 500
            alpha = next(item for item in snapshot["agents"] if item["agent_id"] == "agent-a")
            assert alpha["total_tokens"] == 450
            assert len(list((await session.scalars(select(AgentUsageRecord))).all())) == 3
            with pytest.raises(ValueError, match="non-negative integers"):
                await record_agent_usage(
                    session, agent_id="agent-a", run_id="run-1",
                    model="openai/gpt-4o-mini", operation="completion",
                    input_tokens=-1, output_tokens=0, total_tokens=-1,
                )
        await engine.dispose()
    asyncio.run(scenario())


def test_specialist_spawn_serializes_parent_cap_and_shared_diagram_updates():
    from sqlalchemy.dialects import postgresql
    from app.agent_core import (
        _specialist_parent_lock_statement,
        _workflow_diagram_lock_statement,
    )

    parent_sql = str(
        _specialist_parent_lock_statement("parent-id").compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    diagram_sql = str(
        _workflow_diagram_lock_statement().compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "FOR UPDATE" in parent_sql.upper()
    assert "FOR UPDATE" in diagram_sql.upper()
    assert "parent-id" in parent_sql


def test_specialist_spawning_enforces_direct_child_cap():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            parent = _agent("parent", "Parent")
            session.add(parent)
            session.add(WorkflowDiagram(
                id="workspace",
                node_ids=["parent"],
                positions={},
                scales={},
                connections=[],
            ))
            await session.commit()

            for index in range(8):
                child, linked = await create_specialist_agent(
                    session,
                    parent=parent,
                    name=f"Specialist {index + 1}",
                    query=f"Handle specialist task number {index + 1}.",
                    system_prompt="You are a focused project specialist.",
                )
                assert child.parent_agent_id == parent.id
                assert linked is True

            try:
                await create_specialist_agent(
                    session,
                    parent=parent,
                    name="Ninth specialist",
                    query="Handle one more task.",
                    system_prompt="You are a focused project specialist.",
                )
                raise AssertionError("The direct-child cap must reject a ninth specialist.")
            except ValueError as exc:
                assert "at most 8" in str(exc)

            await session.commit()
            diagram = await session.get(WorkflowDiagram, "workspace")
            stored_agents = list((await session.scalars(select(Agent))).all())
            assert len(stored_agents) == 9
            assert len(diagram.node_ids) == 9
            assert len(diagram.connections) == 8
            assert len(set(diagram.node_ids)) == 9
        await engine.dispose()
    asyncio.run(scenario())



def test_specialist_spawning_enforces_maximum_nesting_depth():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            parent = _agent("depth-root", "Depth root")
            session.add(parent)
            await session.commit()
            current = parent
            for index in range(4):
                current, _ = await create_specialist_agent(
                    session,
                    parent=current,
                    name=f"Depth specialist {index + 1}",
                    query=f"Nested task {index + 1}.",
                    system_prompt="You are a focused project specialist.",
                )
            try:
                await create_specialist_agent(
                    session,
                    parent=current,
                    name="Depth specialist five",
                    query="One level too deep.",
                    system_prompt="You are a focused project specialist.",
                )
                raise AssertionError("The maximum specialist depth must reject level five.")
            except ValueError as exc:
                assert "limited to 4" in str(exc)
        await engine.dispose()
    asyncio.run(scenario())



def test_parent_can_connect_and_disconnect_only_its_direct_specialist_child():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            parent = _agent("connection-parent", "Connection parent")
            child = _agent("connection-child", "Connection child")
            child.parent_agent_id = parent.id
            unrelated = _agent("connection-unrelated", "Unrelated agent")
            session.add_all([parent, child, unrelated, WorkflowDiagram(
                id="workspace", node_ids=[parent.id, child.id, unrelated.id],
                positions={}, scales={},
                connections=[{"source_id": parent.id, "target_id": child.id}],
            )])
            await session.commit()

            result = await set_specialist_connection(
                session, parent_agent_id=parent.id, child_agent_id=child.id, connected=False
            )
            assert result["changed"] is True and result["connected"] is False
            await session.commit()
            diagram = await session.get(WorkflowDiagram, "workspace")
            assert not any(
                edge["source_id"] == parent.id and edge["target_id"] == child.id
                for edge in diagram.connections
            )

            repeated = await set_specialist_connection(
                session, parent_agent_id=parent.id, child_agent_id=child.id, connected=False
            )
            assert repeated["changed"] is False
            await session.commit()

            result = await set_specialist_connection(
                session, parent_agent_id=parent.id, child_agent_id=child.id, connected=True
            )
            assert result["changed"] is True and result["connected"] is True
            await session.commit()
            diagram = await session.get(WorkflowDiagram, "workspace")
            assert {
                "source_id": parent.id,
                "source_port": "output",
                "target_id": child.id,
                "target_port": "input",
            } in diagram.connections

            try:
                await set_specialist_connection(
                    session, parent_agent_id=unrelated.id, child_agent_id=child.id, connected=True
                )
                raise AssertionError("An unrelated agent must not manage this child connection.")
            except ValueError as exc:
                assert "direct child specialists" in str(exc)
        await engine.dispose()
    asyncio.run(scenario())


def test_parent_cannot_connect_a_specialist_when_the_saved_edge_would_create_a_cycle():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            parent = _agent("cycle-parent", "Cycle parent")
            child = _agent("cycle-child", "Cycle child")
            child.parent_agent_id = parent.id
            session.add_all([parent, child, WorkflowDiagram(
                id="workspace", node_ids=[parent.id, child.id], positions={}, scales={},
                connections=[{"source_id": child.id, "target_id": parent.id}],
            )])
            await session.commit()
            try:
                await set_specialist_connection(
                    session, parent_agent_id=parent.id, child_agent_id=child.id, connected=True
                )
                raise AssertionError("A connection that closes a cycle must be rejected.")
            except ValueError as exc:
                assert "workflow cycle" in str(exc)
            diagram = await session.get(WorkflowDiagram, "workspace")
            assert diagram.connections == [{"source_id": child.id, "target_id": parent.id}]
        await engine.dispose()
    asyncio.run(scenario())


def test_budget_singleton_recovers_when_another_transaction_wins_first_insert():
    from sqlalchemy.exc import IntegrityError

    class Savepoint:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

    class ConcurrentBudgetSession:
        def __init__(self, existing_budget):
            self.existing_budget = existing_budget
            self.added = []
            self.savepoints = 0
            self.flushes = 0
            self.reloads = 0

        async def get(self, model, identity):
            assert model is EcosystemBudget
            assert identity == "workspace"
            return None

        def begin_nested(self):
            self.savepoints += 1
            return Savepoint()

        def add(self, instance):
            self.added.append(instance)

        async def flush(self):
            self.flushes += 1
            raise IntegrityError(
                "INSERT INTO ecosystem_budgets",
                {"id": "workspace"},
                RuntimeError("duplicate key: another request created the workspace budget"),
            )

        async def scalar(self, statement):
            self.reloads += 1
            return self.existing_budget

    async def scenario():
        winner = EcosystemBudget(
            id="workspace",
            currency="EUR",
            total_limit=Decimal("250.00"),
        )
        session = ConcurrentBudgetSession(winner)

        result = await ensure_ecosystem_budget(session)

        assert result is winner
        assert session.savepoints == 1
        assert session.flushes == 1
        assert session.reloads == 1
        assert len(session.added) == 1
        assert session.added[0].id == "workspace"
        assert session.added[0] is not winner

    asyncio.run(scenario())




def test_private_and_shared_memory_budgets_keep_every_selected_entry():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("budget-memory-agent", "N" * 120))
            session.add_all([_run(f"budget-memory-run-{index}") for index in range(8)])
            await session.commit()

            for index in range(8):
                await remember_agent_turn(
                    session,
                    agent_id="budget-memory-agent",
                    run_id=f"budget-memory-run-{index}",
                    task=f"Distinct memory task {index} " + ("T" * 1800),
                    context=[("Upstream", f"Distinct collaborator context {index} " + ("C" * 1800))],
                    response=f"Distinct recorded outcome {index} " + ("R" * 2400),
                    status="completed",
                )
            await session.commit()

            # Fix timestamps explicitly so the two most recent private rows
            # and the retained shared-workflow order are deterministic.
            private_rows = list((await session.scalars(
                select(AgentMemoryEntry).where(
                    AgentMemoryEntry.agent_id == "budget-memory-agent"
                )
            )).all())
            shared_rows = list((await session.scalars(
                select(WorkflowMemoryEntry).where(
                    WorkflowMemoryEntry.agent_id == "budget-memory-agent"
                )
            )).all())
            for row in [*private_rows, *shared_rows]:
                index = int(row.run_id.rsplit("-", 1)[-1])
                row.updated_at = datetime(2026, 1, 1) + timedelta(days=index)
            await session.commit()

            private_memory = await load_agent_memory(
                session,
                agent_id="budget-memory-agent",
                query="Distinct memory task",
            )
            assert len(private_memory) <= 9000
            # Private recall is capped at six records. The two most recent
            # sessions plus the four remaining relevant sessions must all
            # survive prompt-budget construction.
            for index in range(2, 8):
                assert f"Distinct memory task {index}" in private_memory
            assert "Distinct memory task 0" not in private_memory
            assert "Distinct memory task 1" not in private_memory

            workflow_memory = await load_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["budget-memory-agent"],
            )
            assert len(workflow_memory) <= 12000
            for index in range(8):
                assert f"Distinct memory task {index}" in workflow_memory
                assert f"Distinct recorded outcome {index}" in workflow_memory

        await engine.dispose()

    asyncio.run(scenario())


def test_memory_upsert_recovers_duplicate_key_races_inside_savepoints():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_agent("memory-race-agent", "Memory Race Agent"))
            session.add(_run("memory-race-run"))
            await session.commit()

            private_existing = AgentMemoryEntry(
                id="private-existing",
                agent_id="memory-race-agent",
                run_id="memory-race-run",
                task="Original private task",
                context_summary="Original private context",
                response="Original private outcome",
                status="completed",
            )
            session.add(private_existing)
            await session.commit()

            private_statement = select(AgentMemoryEntry).where(
                AgentMemoryEntry.agent_id == "memory-race-agent",
                AgentMemoryEntry.run_id == "memory-race-run",
            )
            private_result = await _insert_memory_entry_or_get_existing(
                session,
                candidate=AgentMemoryEntry(
                    id="private-racer",
                    agent_id="memory-race-agent",
                    run_id="memory-race-run",
                    task="Retry task",
                    context_summary="Retry context",
                    response="Retry outcome",
                    status="completed",
                ),
                statement=private_statement,
            )
            assert private_result.id == "private-existing"
            assert private_result.task == "Original private task"

            shared_existing = WorkflowMemoryEntry(
                id="shared-existing",
                workflow_id="workspace",
                agent_id="memory-race-agent",
                run_id="memory-race-run",
                task="Original shared task",
                context_summary="Original shared context",
                response="Original shared outcome",
                status="completed",
            )
            session.add(shared_existing)
            await session.commit()

            shared_statement = select(WorkflowMemoryEntry).where(
                WorkflowMemoryEntry.workflow_id == "workspace",
                WorkflowMemoryEntry.agent_id == "memory-race-agent",
                WorkflowMemoryEntry.run_id == "memory-race-run",
            )
            shared_result = await _insert_memory_entry_or_get_existing(
                session,
                candidate=WorkflowMemoryEntry(
                    id="shared-racer",
                    workflow_id="workspace",
                    agent_id="memory-race-agent",
                    run_id="memory-race-run",
                    task="Retry shared task",
                    context_summary="Retry shared context",
                    response="Retry shared outcome",
                    status="completed",
                ),
                statement=shared_statement,
            )
            assert shared_result.id == "shared-existing"
            assert shared_result.task == "Original shared task"

            # Both duplicate attempts roll back only their savepoints; the
            # surrounding transaction remains usable.
            shared_result.status = "reviewed"
            await session.commit()
            assert shared_result.status == "reviewed"

        await engine.dispose()

    asyncio.run(scenario())





@pytest.mark.parametrize("mutation", ["spawn", "connection", "dependency"])
def test_specialist_graph_mutations_lock_workflow_before_agent_rows(mutation):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        parent = _agent(f"lock-order-parent-{mutation}", "Lock Order Parent")
        child_a = _agent(f"lock-order-child-a-{mutation}", "Lock Order Child A")
        child_b = _agent(f"lock-order-child-b-{mutation}", "Lock Order Child B")
        child_a.parent_agent_id = parent.id
        child_b.parent_agent_id = parent.id
        node_ids = [parent.id, child_a.id, child_b.id]
        statements = []

        def capture_statement(connection, cursor, statement, parameters, context, executemany):
            normalized = statement.lstrip().lower()
            if normalized.startswith("select") and (
                "workflow_diagrams" in normalized or "from agents" in normalized
            ):
                statements.append(normalized)

        async with sessions() as session:
            session.add_all([
                parent,
                child_a,
                child_b,
                WorkflowDiagram(
                    id="workspace",
                    node_ids=node_ids,
                    positions={},
                    scales={},
                    connections=[],
                ),
            ])
            await session.commit()

            event.listen(engine.sync_engine, "before_cursor_execute", capture_statement)
            try:
                if mutation == "spawn":
                    await create_specialist_agent(
                        session,
                        parent=parent,
                        name="New specialist",
                        query="Build a reliable kernel test.",
                        system_prompt="You are a careful implementation specialist.",
                    )
                elif mutation == "connection":
                    await set_specialist_connection(
                        session,
                        parent_agent_id=parent.id,
                        child_agent_id=child_a.id,
                        connected=True,
                    )
                else:
                    await set_specialist_dependency(
                        session,
                        parent_agent_id=parent.id,
                        source_child_agent_id=child_a.id,
                        target_child_agent_id=child_b.id,
                        connected=True,
                    )
                await session.commit()
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", capture_statement)

        graph_index = next(
            index for index, statement in enumerate(statements)
            if "from workflow_diagrams" in statement
        )
        agent_index = next(
            index for index, statement in enumerate(statements)
            if "from agents" in statement
        )
        assert graph_index < agent_index, (
            f"{mutation} acquired an Agent row before the workflow graph: {statements}"
        )
        await engine.dispose()

    asyncio.run(scenario())



def test_specialist_spawn_auto_provisions_and_expands_parent_team_repository():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            parent = _agent("team-parent", "Team coordinator")
            parent.description = "Coordinates a cross-functional team."
            session.add(parent)
            session.add(WorkflowDiagram(
                id="workspace",
                node_ids=[parent.id],
                positions={},
                scales={},
                connections=[],
            ))
            await session.commit()

            first, _ = await create_specialist_agent(
                session,
                parent=parent,
                name="Market researcher",
                query="Research the addressable market.",
                system_prompt="Research the market and cite reliable sources.",
            )
            await session.commit()

            repositories = list((await session.scalars(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.scope == "group"
                )
            )).all())
            assert len(repositories) == 1
            repository = repositories[0]
            assert repository.name == "Team coordinator team"
            assert set(repository.agent_ids) == {parent.id, first.id}

            roster = await session.scalar(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository.id,
                    WorkspaceRepositoryFile.path == "TEAM.md",
                )
            )
            assert roster is not None
            assert roster.source_type == "system"
            assert b"Team coordinator" in roster.data
            assert b"Market researcher" in roster.data

            second, _ = await create_specialist_agent(
                session,
                parent=parent,
                name="Engineering specialist",
                query="Design the technical solution.",
                system_prompt="Design a maintainable implementation.",
            )
            await session.commit()

            expanded = await session.get(WorkspaceRepository, repository.id)
            assert set(expanded.agent_ids) == {parent.id, first.id, second.id}
            await session.refresh(roster)
            assert b"Market researcher" in roster.data
            assert b"Engineering specialist" in roster.data

            all_group_repositories = list((await session.scalars(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.scope == "group"
                )
            )).all())
            assert len(all_group_repositories) == 1

            private_repositories = list((await session.scalars(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.scope == "agent"
                )
            )).all())
            assert {item.owner_agent_id for item in private_repositories} >= {
                first.id,
                second.id,
            }

        await engine.dispose()

    asyncio.run(scenario())



def test_specialist_inherits_run_snapshot_but_requires_live_enabled_parent():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            live_parent = _agent("snapshot-parent", "Snapshot parent")
            session.add(live_parent)
            session.add(WorkflowDiagram(
                id="workspace",
                node_ids=[live_parent.id],
                positions={},
                scales={},
                connections=[],
            ))
            await session.commit()

            # Simulate the detached parent object supplied by a resumed run:
            # its execution config is the original queue-time snapshot, whereas
            # the database row still contains the current editable config.
            runtime_parent = Agent(
                id=live_parent.id,
                name="Snapshot parent",
                description="Queue-time description.",
                query="Queue-time task.",
                model="anthropic/queue-time-model",
                system_prompt="You are the original workflow coordinator.",
                max_tokens=2048,
                node_type="coordinator",
                web_research_enabled=False,
                max_research_searches=4,
                research_instructions="Use the original research policy.",
                config={"agent": "Queue-time context."},
                enabled=True,
            )
            session.expunge(live_parent)

            child, linked = await create_specialist_agent(
                session,
                parent=runtime_parent,
                name="Snapshot specialist",
                query="Complete the specialist assignment.",
                system_prompt="You are a careful delegated specialist.",
            )
            await session.commit()

            assert linked is True
            assert child.parent_agent_id == live_parent.id
            assert child.model == "anthropic/queue-time-model"
            assert child.max_tokens == 2048
            assert child.web_research_enabled is False
            assert child.max_research_searches == 4
            assert child.research_instructions == "Use the original research policy."
            assert child.config["agent"].startswith("Specialist created by Snapshot parent.")

            current_parent = await session.get(Agent, live_parent.id)
            assert current_parent.model == "openai/gpt-4o-mini"
            assert current_parent.enabled is True
            current_parent.enabled = False
            await session.commit()

            # A still-enabled snapshot object must not bypass a live revocation.
            with pytest.raises(ValueError, match="does not exist or is disabled"):
                await create_specialist_agent(
                    session,
                    parent=runtime_parent,
                    name="Blocked after revocation",
                    query="This child must not be created after parent revocation.",
                    system_prompt="You are a focused project specialist.",
                )
            assert await session.scalar(
                select(Agent.id).where(Agent.name == "Blocked after revocation")
            ) is None

        await engine.dispose()

    asyncio.run(scenario())
