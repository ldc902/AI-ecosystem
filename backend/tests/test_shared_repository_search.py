import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent_repository import search_shared_repository_files
from app.models import Base, WorkspaceRepository, WorkspaceRepositoryFile


def test_shared_repository_search_ranks_exact_phrase_and_bounds_results():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(WorkspaceRepository(
                id="search-repository",
                name="Research group",
                description="Shared research files.",
                scope="group",
                agent_ids=["agent-a", "agent-b"],
            ))
            session.add_all([
                WorkspaceRepositoryFile(
                    id="match-token-file",
                    repository_id="search-repository",
                    path="notes/token-match.md",
                    mime_type="text/markdown",
                    data=b"Conversion improved\\nThe model improved after the experiment.",
                    size_bytes=60,
                    source_type="agent-generated",
                    agent_name="Researcher A",
                ),
                WorkspaceRepositoryFile(
                    id="match-phrase-file",
                    repository_id="search-repository",
                    path="reports/final.md",
                    mime_type="text/markdown",
                    data=b"The conversion model improved after onboarding.",
                    size_bytes=49,
                    source_type="upload",
                    uploader_name="Workspace user",
                ),
                WorkspaceRepositoryFile(
                    id="binary-file",
                    repository_id="search-repository",
                    path="assets/model.bin",
                    mime_type="application/octet-stream",
                    data=b"\\x00\\xffconversion model",
                    size_bytes=20,
                    source_type="upload",
                ),
            ])
            await session.commit()

            result = await search_shared_repository_files(
                session,
                repository_id="search-repository",
                query="conversion model",
                limit=1,
            )
            assert result["total_matches"] == 2
            assert result["has_more"] is True
            assert result["searched_files"] == 3
            assert result["searched_text_files"] == 2
            assert result["skipped_binary_files"] == 1
            assert result["matches"][0]["path"] == "reports/final.md"
            assert result["matches"][0]["match_type"] == "content"
            assert "conversion model" in result["matches"][0]["snippet"].lower()

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "query,limit",
    [
        ("x", 10),
        (" " * 3, 10),
        ("useful query", 0),
        ("useful query", 21),
        ("useful query", True),
    ],
)
def test_shared_repository_search_rejects_invalid_query_or_limit(query, limit):
    async def scenario():
        with pytest.raises(ValueError):
            await search_shared_repository_files(
                None,
                repository_id="search-repository",
                query=query,
                limit=limit,
            )

    asyncio.run(scenario())
