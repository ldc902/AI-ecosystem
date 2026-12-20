"""Regression tests for binary-safe, bounded shared repository history."""
import asyncio
import base64

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent_repository import read_repository_file_chunk
from app.models import (
    Base,
    WorkspaceRepository,
    WorkspaceRepositoryFile,
    WorkspaceRepositoryFileVersion,
)
import app.repository_versions as repository_versions
from app.repository_versions import (
    archive_and_advance_repository_file,
    get_repository_file_version,
    list_repository_file_versions,
    restore_repository_file_version,
)


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_binary_version_restore_preserves_exact_bytes_and_provenance():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        original = b"\x00\xff\x89PNG\r\n\x1a\noriginal binary bytes"
        replacement = b"\x00\xfe replacement binary"
        async with sessions() as session:
            repository = WorkspaceRepository(
                id="binary-history-repo",
                name="Binary history",
                description="Binary recovery test repository.",
                scope="group",
                agent_ids=["agent-a", "agent-b"],
            )
            file_item = WorkspaceRepositoryFile(
                id="binary-history-file",
                repository_id=repository.id,
                path="assets/chart.bin",
                mime_type="application/octet-stream",
                data=original,
                size_bytes=len(original),
                version_number=1,
                source_type="upload",
                uploader_name="Workspace user",
            )
            session.add_all([repository, file_item])
            await session.commit()

            await archive_and_advance_repository_file(session, file_item)
            file_item.data = replacement
            file_item.size_bytes = len(replacement)
            await session.flush()

            archived_v1 = await get_repository_file_version(
                session,
                repository_id=repository.id,
                path=file_item.path,
                version_number=1,
            )
            assert archived_v1 is not None
            assert archived_v1.data == original
            chunk = read_repository_file_chunk(
                archived_v1,
                offset=0,
                max_bytes=24000,
            )
            assert chunk["encoding"] == "base64"
            assert base64.b64decode(chunk["content_base64"]) == original

            restored = await restore_repository_file_version(
                session,
                repository=repository,
                path=file_item.path,
                version_number=1,
                agent_id="agent-b",
                agent_name="Agent B",
            )
            assert restored.version_number == 3
            assert restored.data == original
            assert restored.source_type == "agent-generated"
            assert restored.agent_id == "agent-b"
            assert restored.agent_name == "Agent B"

            history = await list_repository_file_versions(
                session,
                repository_id=repository.id,
                path=file_item.path,
                limit=10,
            )
            assert history["current"]["version_number"] == 3
            assert [item["version_number"] for item in history["versions"]] == [2, 1]
            archived_v2 = await session.scalar(
                select(WorkspaceRepositoryFileVersion).where(
                    WorkspaceRepositoryFileVersion.repository_id == repository.id,
                    WorkspaceRepositoryFileVersion.path == file_item.path,
                    WorkspaceRepositoryFileVersion.version_number == 2,
                )
            )
            assert archived_v2 is not None
            assert archived_v2.data == replacement

        await engine.dispose()

    asyncio.run(scenario())


def test_repository_history_retention_keeps_only_the_newest_versions(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(repository_versions, "MAX_REPOSITORY_HISTORY_VERSIONS", 2)
        monkeypatch.setattr(repository_versions, "MAX_REPOSITORY_HISTORY_BYTES", 100)
        async with sessions() as session:
            repository = WorkspaceRepository(
                id="bounded-history-repo",
                name="Bounded history",
                description="Retention test repository.",
                scope="group",
                agent_ids=["agent-a", "agent-b"],
            )
            file_item = WorkspaceRepositoryFile(
                id="bounded-history-file",
                repository_id=repository.id,
                path="notes/brief.txt",
                mime_type="text/plain",
                data=b"v1",
                size_bytes=2,
                version_number=1,
                source_type="upload",
                uploader_name="Workspace user",
            )
            session.add_all([repository, file_item])
            await session.commit()

            for next_content in (b"v2", b"v3", b"v4"):
                await archive_and_advance_repository_file(session, file_item)
                file_item.data = next_content
                file_item.size_bytes = len(next_content)
                await session.flush()

            retained = list((await session.scalars(
                select(WorkspaceRepositoryFileVersion)
                .where(
                    WorkspaceRepositoryFileVersion.repository_id == repository.id,
                    WorkspaceRepositoryFileVersion.path == file_item.path,
                )
                .order_by(WorkspaceRepositoryFileVersion.version_number.asc())
            )).all())
            assert [(item.version_number, item.data) for item in retained] == [
                (2, b"v2"),
                (3, b"v3"),
            ]
            assert file_item.version_number == 4

        await engine.dispose()

    asyncio.run(scenario())
