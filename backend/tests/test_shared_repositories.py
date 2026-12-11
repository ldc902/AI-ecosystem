import asyncio
import base64

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, Base, WorkflowDiagram, WorkspaceRepositoryFile
from app.products import BINARY_PRODUCT_FILE_PREFIX
from app.schemas import WorkspaceRepositoryCreate, WorkspaceRepositoryFilesUpload


def _workflow_agents(count: int = 4):
    return [
        Agent(
            id=f"workflow-agent-{index}",
            name=f"Workflow Agent {index}",
            model="openai/gpt-4o-mini",
            system_prompt="You are a workflow agent.",
        )
        for index in range(count)
    ]


def test_user_can_create_and_upload_to_a_subset_group_repository():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            agents = _workflow_agents(4)
            session.add_all(agents)
            session.add(WorkflowDiagram(
                id="workspace",
                node_ids=[agent.id for agent in agents],
                positions={},
                scales={},
                connections=[],
            ))
            await session.commit()

            pdf_bytes = b"%PDF-1.7\n\x00group-shared-binary"
            created = await main.create_shared_group_repository(
                WorkspaceRepositoryCreate(
                    name="Research group",
                    description="Shared source data for a subset of the workflow.",
                    agent_ids=["workflow-agent-0", "workflow-agent-2"],
                    files={
                        "brief.txt": "Research baseline.",
                        "reports/source.pdf": (
                            BINARY_PRODUCT_FILE_PREFIX
                            + base64.b64encode(pdf_bytes).decode("ascii")
                        ),
                    },
                ),
                session=session,
            )

            assert created.scope == "group"
            assert created.agent_ids == ["workflow-agent-0", "workflow-agent-2"]
            assert created.file_count == 2
            assert created.total_bytes == len(b"Research baseline.") + len(pdf_bytes)
            assert {item.path for item in created.files} == {
                "brief.txt",
                "reports/source.pdf",
            }

            pdf_row = await session.scalar(select(WorkspaceRepositoryFile).where(
                WorkspaceRepositoryFile.repository_id == created.id,
                WorkspaceRepositoryFile.path == "reports/source.pdf",
            ))
            assert pdf_row is not None
            assert pdf_row.data == pdf_bytes
            assert pdf_row.source_type == "upload"

            updated = await main.upload_shared_group_repository_files(
                created.id,
                WorkspaceRepositoryFilesUpload(files={
                    "brief.txt": "Updated research baseline.",
                    "notes/strategy.md": "# Strategy notes",
                }),
                session=session,
            )
            assert updated.file_count == 3
            assert updated.total_bytes == (
                len(b"Updated research baseline.")
                + len(pdf_bytes)
                + len(b"# Strategy notes")
            )
            brief_row = await session.scalar(select(WorkspaceRepositoryFile).where(
                WorkspaceRepositoryFile.repository_id == created.id,
                WorkspaceRepositoryFile.path == "brief.txt",
            ))
            assert brief_row is not None
            assert brief_row.data == b"Updated research baseline."
            assert brief_row.uploader_name == "Workspace user"

            response = await main.download_shared_group_repository_file(
                created.id,
                "reports/source.pdf",
                session=session,
            )
            downloaded = bytearray()
            async for chunk in response.body_iterator:
                downloaded.extend(chunk.encode() if isinstance(chunk, str) else chunk)
            assert bytes(downloaded) == pdf_bytes
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.headers["cache-control"] == "private, no-store"

            listed = await main.list_shared_group_repositories(session=session)
            assert [item.id for item in listed] == [created.id]
            assert listed[0].agent_ids == ["workflow-agent-0", "workflow-agent-2"]

            with pytest.raises(HTTPException) as all_agents:
                await main.create_shared_group_repository(
                    WorkspaceRepositoryCreate(
                        name="Too broad",
                        agent_ids=[agent.id for agent in agents],
                    ),
                    session=session,
                )
            assert all_agents.value.status_code == 422
            assert "fewer than all" in all_agents.value.detail

            with pytest.raises(HTTPException) as unknown_member:
                await main.create_shared_group_repository(
                    WorkspaceRepositoryCreate(
                        name="Unknown member",
                        agent_ids=["workflow-agent-0", "not-in-workflow"],
                    ),
                    session=session,
                )
            assert unknown_member.value.status_code == 422

            with pytest.raises(HTTPException) as unsafe_path:
                await main.upload_shared_group_repository_files(
                    created.id,
                    WorkspaceRepositoryFilesUpload(files={"../outside.txt": "blocked"}),
                    session=session,
                )
            assert unsafe_path.value.status_code == 422

        await engine.dispose()

    asyncio.run(scenario())


def test_group_repository_requires_at_least_three_enabled_saved_workflow_agents():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            agents = _workflow_agents(2)
            session.add_all(agents)
            session.add(WorkflowDiagram(
                id="workspace",
                node_ids=[agent.id for agent in agents],
                positions={},
                scales={},
                connections=[],
            ))
            await session.commit()

            with pytest.raises(HTTPException) as insufficient_agents:
                await main.create_shared_group_repository(
                    WorkspaceRepositoryCreate(
                        name="Not yet",
                        agent_ids=[agent.id for agent in agents],
                    ),
                    session=session,
                )
            assert insufficient_agents.value.status_code == 409

        await engine.dispose()

    asyncio.run(scenario())
