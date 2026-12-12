import asyncio
import base64
import json

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.agent_repository import (
    agent_private_repository_operation,
    get_or_create_agent_private_repository,
)
from app.models import Agent, Base, WorkspaceRepository, WorkspaceRepositoryFile
from app.products import BINARY_PRODUCT_FILE_PREFIX
from app.schemas import WorkspaceRepositoryFilesUpload


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _agent(agent_id: str) -> Agent:
    return Agent(
        id=agent_id,
        name=f"Private Agent {agent_id}",
        query="Maintain private working files for this agent.",
        model="openai/gpt-4o-mini",
        system_prompt="You are a reliable autonomous workflow agent.",
        web_research_enabled=False,
        max_research_searches=1,
        research_instructions="",
    )


def test_agent_private_repository_isolated_and_supports_workspace_owner_uploads():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("private-owner")
        other = _agent("private-other")
        async with sessions() as session:
            session.add_all([owner, other])
            await session.commit()

            # The workspace owner can upload initial source files into an agent's
            # private repository without granting other agents access.
            payload = WorkspaceRepositoryFilesUpload(files={
                "briefs/owner-upload.md": "# Confidential brief\nOwner-provided context.",
                "binary/reference.bin": (
                    BINARY_PRODUCT_FILE_PREFIX
                    + base64.b64encode(b"\x00binary private source").decode("ascii")
                ),
            })
            summary = await main.upload_agent_private_repository_files(
                owner.id, payload, session
            )
            assert summary.scope == "agent"
            assert summary.agent_ids == [owner.id]
            assert summary.file_count == 2

            owner_repository = await get_or_create_agent_private_repository(
                session, agent_id=owner.id
            )
            assert owner_repository.owner_agent_id == owner.id
            assert owner_repository.scope == "agent"

            # Repeated initialization is idempotent: each agent has exactly one
            # private repository, even when accessed repeatedly.
            created_again = await agent_private_repository_operation(
                session, agent_id=owner.id, operation="create"
            )
            assert created_again["repository_id"] == owner_repository.id
            count = await session.scalar(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.scope == "agent",
                    WorkspaceRepository.owner_agent_id == owner.id,
                )
            )
            assert count.id == owner_repository.id

            read_result = await agent_private_repository_operation(
                session,
                agent_id=owner.id,
                operation="read_file",
                path="briefs/owner-upload.md",
            )
            assert read_result["status"] == "read"
            assert "Confidential brief" in read_result["content"]

            binary_result = await agent_private_repository_operation(
                session,
                agent_id=owner.id,
                operation="read_file",
                path="binary/reference.bin",
            )
            assert binary_result["status"] == "binary"
            assert binary_result["size_bytes"] == len(b"\x00binary private source")

            # A second agent gets its own empty repository and cannot discover or
            # read the first agent's file by guessing its path.
            other_list = await agent_private_repository_operation(
                session, agent_id=other.id, operation="list"
            )
            assert other_list["owner_agent_id"] == other.id
            assert other_list["files"] == []
            assert other_list["repository_id"] != owner_repository.id
            with pytest.raises(ValueError, match="does not exist"):
                await agent_private_repository_operation(
                    session,
                    agent_id=other.id,
                    operation="read_file",
                    path="briefs/owner-upload.md",
                )

            # Owner downloads are served as private/no-store attachments.
            response = await main.download_agent_private_repository_file(
                owner.id, "briefs/owner-upload.md", session
            )
            body = b"".join([chunk async for chunk in response.body_iterator])
            assert body == b"# Confidential brief\nOwner-provided context."
            assert response.headers["Cache-Control"] == "private, no-store"

            repositories = list((await session.scalars(
                select(WorkspaceRepository).where(WorkspaceRepository.scope == "agent")
            )).all())
            assert {item.owner_agent_id for item in repositories} == {owner.id, other.id}
            files = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == owner_repository.id
                )
            )).all())
            assert all(item.agent_id is None for item in files[:1]) or any(
                item.source_type == "upload" and item.uploader_name == "Workspace user"
                for item in files
            )

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_private_repository_rejects_unsafe_paths_and_enforces_owner_scope():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        first, second = _agent("path-owner"), _agent("path-other")
        async with sessions() as session:
            session.add_all([first, second])
            await session.commit()

            with pytest.raises(ValueError, match="safe relative"):
                await agent_private_repository_operation(
                    session,
                    agent_id=first.id,
                    operation="write_file",
                    path="../escape.txt",
                    content="must not escape repository",
                )

            saved = await agent_private_repository_operation(
                session,
                agent_id=first.id,
                operation="write_file",
                path="notes/private.md",
                content="# Private\nOnly this agent should read it.",
            )
            assert saved["status"] == "saved"

            with pytest.raises(ValueError, match="does not exist"):
                await agent_private_repository_operation(
                    session,
                    agent_id=second.id,
                    operation="read_file",
                    path="notes/private.md",
                )

            deleted = await agent_private_repository_operation(
                session,
                agent_id=first.id,
                operation="delete_file",
                path="notes/private.md",
            )
            assert deleted["status"] == "deleted"

            repeated_delete = await agent_private_repository_operation(
                session,
                agent_id=first.id,
                operation="delete_file",
                path="notes/private.md",
            )
            assert repeated_delete["status"] == "not_found"

        await engine.dispose()

    asyncio.run(scenario())
