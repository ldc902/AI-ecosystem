"""Add agent ancestry, private long-term memory, and the ecosystem budget ledger."""
from alembic import op
import sqlalchemy as sa


revision = "0028_agent_memory_budget_and_spawn"
down_revision = "0027_shared_repositories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite needs batch mode to create a self-referencing FK. Name the
    # constraint explicitly because SQLite reflection returns unnamed FKs.
    with op.batch_alter_table("agents") as batch_op:
        batch_op.add_column(sa.Column(
            "parent_agent_id", sa.String(length=36), nullable=True,
        ))
        batch_op.create_foreign_key(
            "fk_agents_parent_agent_id",
            "agents",
            ["parent_agent_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_agents_parent_agent_id", "agents", ["parent_agent_id"])
    # SQLite batch recreation drops expression indexes, while PostgreSQL
    # preserves them when it applies these operations with ALTER TABLE. Restore
    # the index only when it is actually absent; unconditional creation fails
    # on PostgreSQL databases that already carry the index from revision 0021.
    existing_indexes = {
        index["name"] for index in sa.inspect(op.get_bind()).get_indexes("agents")
    }
    if "uq_agents_name_normalized" not in existing_indexes:
        op.create_index(
            "uq_agents_name_normalized",
            "agents",
            [sa.text("lower(trim(name))")],
            unique=True,
        )

    op.create_table(
        "agent_memory_entries",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("agent_id", sa.String(length=36),
                  sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id", sa.String(length=36),
                  sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("context_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("response", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="completed"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("agent_id", "run_id", name="uq_agent_memory_agent_run"),
    )
    op.create_index(
        "ix_agent_memory_agent_created", "agent_memory_entries", ["agent_id", "created_at"]
    )

    op.create_table(
        "ecosystem_budgets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column("total_limit", sa.Numeric(18, 6), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "agent_budget_allocations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("agent_id", sa.String(length=36),
                  sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("allocated_amount", sa.Numeric(18, 6), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column("allocated_by_agent_id", sa.String(length=36),
                  sa.ForeignKey("agents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("agent_id", name="uq_agent_budget_allocation_agent"),
    )
    op.create_table(
        "budget_transactions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("agent_id", sa.String(length=36),
                  sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id", sa.String(length=36),
                  sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("amount", sa.Numeric(18, 6), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=180), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("idempotency_key", name="uq_budget_transaction_idempotency"),
    )
    op.create_index(
        "ix_budget_transactions_agent_created",
        "budget_transactions", ["agent_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_budget_transactions_agent_created", table_name="budget_transactions")
    op.drop_table("budget_transactions")
    op.drop_table("agent_budget_allocations")
    op.drop_table("ecosystem_budgets")
    op.drop_index("ix_agent_memory_agent_created", table_name="agent_memory_entries")
    op.drop_table("agent_memory_entries")
    with op.batch_alter_table("agents") as batch_op:
        batch_op.drop_index("ix_agents_parent_agent_id")
        batch_op.drop_constraint("fk_agents_parent_agent_id", type_="foreignkey")
        batch_op.drop_column("parent_agent_id")
    # The index survives native PostgreSQL column/FK changes but is dropped
    # when SQLite recreates the table; restore it only when needed.
    existing_indexes = {
        index["name"] for index in sa.inspect(op.get_bind()).get_indexes("agents")
    }
    if "uq_agents_name_normalized" not in existing_indexes:
        op.create_index(
            "uq_agents_name_normalized",
            "agents",
            [sa.text("lower(trim(name))")],
            unique=True,
        )
