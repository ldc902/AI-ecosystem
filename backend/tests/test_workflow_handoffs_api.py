import asyncio
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Base, RunRecord


def _handoff_payload(run_id: str, source_agent_id: str = "agent-a") -> dict:
    return {
        "version": 1,
        "handoff_id": f"{run_id}:{source_agent_id}:v1",
        "run_id": run_id,
        "source_agent_id": source_agent_id,
        "source_agent_name": "Research agent",
        "recipient_agent_ids": ["agent-b"],
        "query": "Research the market and identify opportunities.",
        "context": [
            {
                "kind": "execution_plan",
                "content": "Compare addressable market, costs, and risks.",
            }
        ],
        "response": "The market has three attractive segments.",
        "memory": "Earlier shared workflow findings were considered.",
        "rendered": "This is the duplicate prompt rendering and should not be exposed.",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def test_run_handoffs_api_returns_validated_structured_archive():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(RunRecord(
                id="handoff-run",
                prompt="Research and evaluate the market.",
                strategy="workflow",
                status="completed",
                workflow_handoffs={
                    "agent-a": _handoff_payload("handoff-run"),
                },
            ))
            await session.commit()

            handoffs = await main.list_run_workflow_handoffs("handoff-run", session)

            assert len(handoffs) == 1
            item = handoffs[0]
            assert item.run_id == "handoff-run"
            assert item.source_agent_id == "agent-a"
            assert item.recipient_agent_ids == ["agent-b"]
            assert item.context[0].kind == "execution_plan"
            assert item.response.startswith("The market")
            assert item.memory.startswith("Earlier shared")
            assert not hasattr(item, "rendered")
            assert set(item.privacy.excluded_private_data) >= {
                "private_agent_configuration",
                "system_prompt",
                "private_repository_content",
                "private_working_memory",
                "raw_tool_transcripts",
                "credentials",
            }

        await engine.dispose()

    asyncio.run(scenario())


def test_run_handoffs_api_rejects_tampered_run_provenance():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(RunRecord(
                id="real-run",
                prompt="Inspect the saved archive.",
                strategy="workflow",
                status="completed",
                workflow_handoffs={
                    "agent-a": _handoff_payload("different-run"),
                },
            ))
            await session.commit()

            with pytest.raises(HTTPException) as error:
                await main.list_run_workflow_handoffs("real-run", session)
            assert error.value.status_code == 409
            assert "provenance" in error.value.detail

            with pytest.raises(HTTPException) as missing:
                await main.list_run_workflow_handoffs("missing-run", session)
            assert missing.value.status_code == 404

        await engine.dispose()

    asyncio.run(scenario())


def test_run_handoffs_api_returns_an_empty_archive_for_legacy_runs():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(RunRecord(
                id="legacy-run",
                prompt="Legacy workflow.",
                strategy="workflow",
                status="completed",
                workflow_handoffs={},
            ))
            await session.commit()
            assert await main.list_run_workflow_handoffs("legacy-run", session) == []

        await engine.dispose()

    asyncio.run(scenario())
