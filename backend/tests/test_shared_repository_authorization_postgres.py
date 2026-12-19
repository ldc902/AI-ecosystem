"""PostgreSQL coverage for shared-repository membership freshness and revocation fencing."""
import asyncio
import os
from uuid import uuid4

import asyncpg
import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent_repository import workspace_repository_lock_statement
from app.models import Agent, Base, WorkflowDiagram, WorkspaceRepository, WorkspaceRepositoryFile
from app.orchestrator import (
    _authorize_shared_repository_for_agent,
    _current_saved_enabled_workflow_agent_ids,
    _list_shared_repositories_for_agent,
)


@pytest.mark.skipif(
    not os.environ.get("CI_POSTGRES_ADMIN_URL"),
    reason="CI_POSTGRES_ADMIN_URL is required for live PostgreSQL repository authorization coverage.",
)
def test_group_repository_membership_refresh_and_workflow_revocation_are_postgres_fenced():
    async def scenario():
        admin_url = make_url(os.environ["CI_POSTGRES_ADMIN_URL"])
        database_name = "group_repo_acl_" + uuid4().hex

        async def connect(database: str):
            return await asyncpg.connect(
                host=admin_url.host or "127.0.0.1",
                port=admin_url.port or 5432,
                user=admin_url.username or "postgres",
                password=admin_url.password,
                database=database,
                command_timeout=10,
            )

        admin = await connect("postgres")
        try:
            await admin.execute(f'CREATE DATABASE "{database_name}"')
        finally:
            await admin.close()

        database_url = admin_url.set(
            drivername="postgresql+asyncpg",
            database=database_name,
        )
        engine = create_async_engine(
            database_url,
            pool_size=5,
            max_overflow=2,
            pool_pre_ping=True,
        )
        revoke_task = None
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            sessions = async_sessionmaker(engine, expire_on_commit=False)
            agents = [
                Agent(
                    id=f"acl-agent-{index}",
                    name=f"ACL agent {index}",
                    query="Use only the shared repositories authorized for this workflow.",
                    model="openai/gpt-4o-mini",
                    system_prompt="Respect repository membership and current workflow authorization.",
                    web_research_enabled=False,
                    max_research_searches=1,
                    research_instructions="",
                )
                for index in range(3)
            ]
            authorized_id, sibling_id, excluded_id = [agent.id for agent in agents]
            repository_id = "team-group-repository"
            async with sessions() as session:
                session.add_all([
                    *agents,
                    WorkflowDiagram(
                        id="workspace",
                        node_ids=[agent.id for agent in agents],
                        positions={},
                        scales={},
                        connections=[],
                    ),
                    WorkspaceRepository(
                        id=repository_id,
                        name="Shared specialist team",
                        description="A parent-managed group repository.",
                        scope="group",
                        agent_ids=[authorized_id, sibling_id],
                    ),
                    WorkspaceRepositoryFile(
                        id="team-source",
                        repository_id=repository_id,
                        path="team/source.txt",
                        mime_type="text/plain",
                        data=b"team-only source",
                        size_bytes=len(b"team-only source"),
                        source_type="agent-generated",
                        agent_id=sibling_id,
                        agent_name=agents[1].name,
                        uploader_name=agents[1].name,
                    ),
                ])
                await session.commit()

            # Two long-lived run sessions cache the original membership. A
            # different workflow transaction then reconfigures the team JSON
            # membership while keeping the agent in the saved workflow. The
            # cached session must not keep granting access to that former member.
            async with sessions() as access_session:
                cached = await access_session.get(WorkspaceRepository, repository_id)
                assert cached is not None and authorized_id in cached.agent_ids
                await access_session.commit()

                async with sessions() as list_session:
                    cached_for_list = await list_session.get(
                        WorkspaceRepository,
                        repository_id,
                    )
                    assert cached_for_list is not None
                    assert authorized_id in cached_for_list.agent_ids
                    await list_session.commit()

                    async with sessions() as admin_session:
                        diagram = await admin_session.scalar(
                            select(WorkflowDiagram)
                            .where(WorkflowDiagram.id == "workspace")
                            .with_for_update()
                            .execution_options(populate_existing=True)
                        )
                        assert diagram is not None
                        repository = await admin_session.scalar(
                            workspace_repository_lock_statement(repository_id)
                        )
                        assert repository is not None
                        repository.agent_ids = [sibling_id]
                        await admin_session.commit()

                    with pytest.raises(ValueError, match="not a member"):
                        await _authorize_shared_repository_for_agent(
                            access_session,
                            repository_id=repository_id,
                            agent_id=authorized_id,
                            current_workflow_agent_ids={authorized_id, sibling_id, excluded_id},
                        )
                    await access_session.rollback()

                    saved_ids = await _current_saved_enabled_workflow_agent_ids(
                        list_session
                    )
                    listed, has_more = await _list_shared_repositories_for_agent(
                        list_session,
                        agent_id=authorized_id,
                        saved_workflow_agent_ids=saved_ids,
                        current_workflow_agent_ids={
                            authorized_id,
                            sibling_id,
                            excluded_id,
                        },
                    )
                    assert repository_id not in {item.id for item in listed}
                    assert has_more is False
                    await list_session.rollback()

            # The prompt-context hydration path must also refresh a cached
            # WorkflowDiagram. Remove the member only from the saved workflow,
            # leaving the group repository's own membership unchanged.
            async with sessions() as admin_session:
                diagram = await admin_session.scalar(
                    select(WorkflowDiagram)
                    .where(WorkflowDiagram.id == "workspace")
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                repository = await admin_session.scalar(
                    workspace_repository_lock_statement(repository_id)
                )
                assert diagram is not None and repository is not None
                repository.agent_ids = [authorized_id, sibling_id]
                await admin_session.commit()

            async with sessions() as context_session:
                cached_diagram = await context_session.get(
                    WorkflowDiagram,
                    "workspace",
                )
                cached_repository = await context_session.get(
                    WorkspaceRepository,
                    repository_id,
                )
                assert cached_diagram is not None
                assert authorized_id in cached_diagram.node_ids
                assert cached_repository is not None
                assert authorized_id in cached_repository.agent_ids
                await context_session.commit()

                async with sessions() as admin_session:
                    diagram = await admin_session.scalar(
                        select(WorkflowDiagram)
                        .where(WorkflowDiagram.id == "workspace")
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                    assert diagram is not None
                    diagram.node_ids = [
                        agent_id
                        for agent_id in diagram.node_ids
                        if agent_id != authorized_id
                    ]
                    await admin_session.commit()

                saved_ids = await _current_saved_enabled_workflow_agent_ids(
                    context_session
                )
                assert authorized_id not in saved_ids
                listed, has_more = await _list_shared_repositories_for_agent(
                    context_session,
                    agent_id=authorized_id,
                    saved_workflow_agent_ids=saved_ids,
                    current_workflow_agent_ids={
                        authorized_id,
                        sibling_id,
                        excluded_id,
                    },
                )
                assert repository_id not in {item.id for item in listed}
                assert has_more is False
                await context_session.rollback()

            # Restore workflow and team membership, then hold the authorization locks while an
            # administrator concurrently removes the agent from the saved
            # workflow. The admin update must wait until the authorized write
            # commits, establishing a clear before/after revocation order.
            async with sessions() as admin_session:
                diagram = await admin_session.scalar(
                    select(WorkflowDiagram)
                    .where(WorkflowDiagram.id == "workspace")
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                repository = await admin_session.scalar(
                    workspace_repository_lock_statement(repository_id)
                )
                assert diagram is not None and repository is not None
                diagram.node_ids = [agent.id for agent in agents]
                repository.agent_ids = [authorized_id, sibling_id]
                await admin_session.commit()

            async with sessions() as operator_session:
                repository = await _authorize_shared_repository_for_agent(
                    operator_session,
                    repository_id=repository_id,
                    agent_id=authorized_id,
                    current_workflow_agent_ids={
                        authorized_id,
                        sibling_id,
                        excluded_id,
                    },
                )
                assert repository.id == repository_id

                async def revoke_workflow_membership():
                    async with sessions() as admin_session:
                        diagram = await admin_session.scalar(
                            select(WorkflowDiagram)
                            .where(WorkflowDiagram.id == "workspace")
                            .with_for_update()
                            .execution_options(populate_existing=True)
                        )
                        assert diagram is not None
                        diagram.node_ids = [
                            agent_id
                            for agent_id in diagram.node_ids
                            if agent_id != authorized_id
                        ]
                        await admin_session.commit()

                revoke_task = asyncio.create_task(revoke_workflow_membership())
                observer = await connect(database_name)
                try:
                    observed_lock_wait = False
                    for _ in range(300):
                        observed_lock_wait = await observer.fetchval(
                            """
                            SELECT EXISTS (
                                SELECT 1
                                FROM pg_stat_activity
                                WHERE datname = $1
                                  AND pid <> pg_backend_pid()
                                  AND state = 'active'
                                  AND wait_event_type = 'Lock'
                                  AND query ILIKE '%workflow_diagrams%'
                            )
                            """,
                            database_name,
                        )
                        if observed_lock_wait:
                            break
                        await asyncio.sleep(0.01)
                finally:
                    await observer.close()

                assert observed_lock_wait, (
                    "Workflow membership mutation did not wait for the in-flight "
                    "shared-repository authorization transaction."
                )
                operator_session.add(WorkspaceRepositoryFile(
                    id=str(uuid4()),
                    repository_id=repository.id,
                    path="team/pre-revocation-write.txt",
                    mime_type="text/plain",
                    data=b"committed before revocation",
                    size_bytes=len(b"committed before revocation"),
                    source_type="agent-generated",
                    agent_id=authorized_id,
                    agent_name=agents[0].name,
                    uploader_name=agents[0].name,
                ))
                await operator_session.commit()
                await asyncio.wait_for(revoke_task, timeout=10)
                revoke_task = None

            async with sessions() as session:
                diagram = await session.get(WorkflowDiagram, "workspace")
                assert diagram is not None
                assert authorized_id not in diagram.node_ids
                persisted_write = await session.scalar(
                    select(WorkspaceRepositoryFile).where(
                        WorkspaceRepositoryFile.repository_id == repository_id,
                        WorkspaceRepositoryFile.path == "team/pre-revocation-write.txt",
                    )
                )
                assert persisted_write is not None
                assert persisted_write.data == b"committed before revocation"

                with pytest.raises(ValueError, match="not a member"):
                    await _authorize_shared_repository_for_agent(
                        session,
                        repository_id=repository_id,
                        agent_id=authorized_id,
                        current_workflow_agent_ids={
                            authorized_id,
                            sibling_id,
                            excluded_id,
                        },
                    )

            assert revoke_task is None
        finally:
            if revoke_task is not None and not revoke_task.done():
                revoke_task.cancel()
                await asyncio.gather(revoke_task, return_exceptions=True)
            await engine.dispose()
            admin = await connect("postgres")
            try:
                await admin.execute(f'DROP DATABASE IF EXISTS "{database_name}"')
            finally:
                await admin.close()

    asyncio.run(scenario())
