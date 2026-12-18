import asyncio

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.dialects import postgresql

from app.main import delete_agent, save_workflow_diagram
from app.models import Agent, Base, WorkflowDiagram
from app.schemas import WorkflowDiagramUpdate

from app.agent_repository import (
    _agent_private_repository_lock_statement,
    workspace_repository_lock_statement,
)


def test_repository_mutation_statements_lock_and_refresh_the_parent_row():
    shared_sql = str(
        workspace_repository_lock_statement("group-project")
        .compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    private_sql = str(
        _agent_private_repository_lock_statement("private-agent-repository")
        .compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "FOR UPDATE" in shared_sql
    assert "workspace_repositories.id = 'group-project'" in shared_sql
    assert "FOR UPDATE" in private_sql
    assert "workspace_repositories.id = 'private-agent-repository'" in private_sql
    assert "workspace_repositories.scope = 'agent'" in private_sql


def test_private_repository_lock_never_matches_a_group_or_workspace_repository():
    sql = str(
        _agent_private_repository_lock_statement("shared-repository")
        .compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "workspace_repositories.scope = 'agent'" in sql
    assert "FOR UPDATE" in sql



@pytest.mark.parametrize("operation", ["save_diagram", "delete_agent"])
def test_workflow_mutations_lock_graph_before_agent_rows(operation):
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id=f"lock-order-{operation}",
            name="Workflow Lock Order",
            model="openai/gpt-4o-mini",
            system_prompt="You are a reliable autonomous agent.",
            query="Perform the requested task.",
        )
        statements = []

        def capture_statement(connection, cursor, statement, parameters, context, executemany):
            normalized = statement.lstrip().lower()
            if normalized.startswith("select") and (
                "workflow_diagrams" in normalized or "from agents" in normalized
            ):
                statements.append(normalized)

        async with sessions() as session:
            session.add_all([
                agent,
                WorkflowDiagram(
                    id="workspace",
                    node_ids=[agent.id],
                    positions={},
                    scales={},
                    connections=[],
                ),
            ])
            await session.commit()

            event.listen(engine.sync_engine, "before_cursor_execute", capture_statement)
            try:
                if operation == "save_diagram":
                    await save_workflow_diagram(
                        WorkflowDiagramUpdate(node_ids=[agent.id]),
                        session,
                    )
                else:
                    await delete_agent(agent.id, session)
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
            f"{operation} acquired an Agent row before the workflow graph: {statements}"
        )
        await engine.dispose()

    asyncio.run(scenario())
