import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Base, WorkspaceRepository
from app.orchestrator import _list_shared_repositories_for_agent


def _repository(repository_id: str, updated_at: datetime, agent_ids: list[str]):
    return WorkspaceRepository(
        id=repository_id,
        name=repository_id,
        description="Test shared repository.",
        scope="group",
        owner_agent_id=None,
        agent_ids=agent_ids,
        created_at=updated_at,
        updated_at=updated_at,
    )


def test_shared_repository_discovery_pages_past_nonmember_repositories():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime.now(timezone.utc)
        async with sessions() as session:
            # The first 250 repositories are newer but belong to someone else.
            # The target agent's groups are all older than the previous hard cap.
            repositories = [
                _repository(
                    f"other-{index:03d}",
                    now - timedelta(seconds=index),
                    ["different-agent"],
                )
                for index in range(250)
            ]
            repositories.extend(
                _repository(
                    f"target-{index:02d}",
                    now - timedelta(seconds=1000 + index),
                    ["target-agent"],
                )
                for index in range(10)
            )
            session.add_all(repositories)
            await session.commit()

            first_page, has_more = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"target-agent"},
                current_workflow_agent_ids={"target-agent"},
                limit=4,
                offset=0,
            )
            second_page, second_has_more = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"target-agent"},
                current_workflow_agent_ids={"target-agent"},
                limit=4,
                offset=4,
            )
            final_page, final_has_more = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"target-agent"},
                current_workflow_agent_ids={"target-agent"},
                limit=4,
                offset=8,
            )

            assert [item.id for item in first_page] == [
                "target-00", "target-01", "target-02", "target-03"
            ]
            assert has_more is True
            assert [item.id for item in second_page] == [
                "target-04", "target-05", "target-06", "target-07"
            ]
            assert second_has_more is True
            assert [item.id for item in final_page] == ["target-08", "target-09"]
            assert final_has_more is False

        await engine.dispose()

    asyncio.run(scenario())


def test_shared_repository_discovery_requires_current_and_saved_membership_for_workspace_repo():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime.now(timezone.utc)
        async with sessions() as session:
            session.add(WorkspaceRepository(
                id="workspace-shared",
                name="Workspace",
                description="Workspace shared repository.",
                scope="workspace",
                owner_agent_id=None,
                agent_ids=[],
                created_at=now,
                updated_at=now,
            ))
            await session.commit()

            saved_only, saved_only_more = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"target-agent"},
                current_workflow_agent_ids={"other-agent"},
                limit=10,
                offset=0,
            )
            current_only, current_only_more = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"other-agent"},
                current_workflow_agent_ids={"target-agent"},
                limit=10,
                offset=0,
            )
            eligible, eligible_more = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"target-agent"},
                current_workflow_agent_ids={"target-agent"},
                limit=10,
                offset=0,
            )

            assert saved_only == []
            assert current_only == []
            assert eligible == [await session.get(WorkspaceRepository, "workspace-shared")]
            assert saved_only_more is current_only_more is eligible_more is False

        await engine.dispose()

    asyncio.run(scenario())


def test_group_repository_discovery_requires_enabled_saved_and_current_membership():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        now = datetime.now(timezone.utc)
        async with sessions() as session:
            repository = _repository(
                "restricted-group",
                now,
                ["target-agent", "other-agent"],
            )
            session.add(repository)
            await session.commit()

            removed_from_saved = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"other-agent"},
                current_workflow_agent_ids={"target-agent"},
                limit=10,
                offset=0,
            )
            omitted_from_run = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"target-agent"},
                current_workflow_agent_ids={"other-agent"},
                limit=10,
                offset=0,
            )
            disabled_agent = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids=set(),
                current_workflow_agent_ids={"target-agent"},
                limit=10,
                offset=0,
            )
            eligible = await _list_shared_repositories_for_agent(
                session,
                agent_id="target-agent",
                saved_workflow_agent_ids={"target-agent"},
                current_workflow_agent_ids={"target-agent"},
                limit=10,
                offset=0,
            )

            assert removed_from_saved == ([], False)
            assert omitted_from_run == ([], False)
            assert disabled_agent == ([], False)
            assert eligible == ([repository], False)

        await engine.dispose()

    asyncio.run(scenario())
