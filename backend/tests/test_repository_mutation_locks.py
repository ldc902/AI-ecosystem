from sqlalchemy.dialects import postgresql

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
