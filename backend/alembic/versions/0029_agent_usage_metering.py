"""Record provider-reported model usage for budget visibility."""
from alembic import op
import sqlalchemy as sa


revision = "0029_agent_usage_metering"
down_revision = "0028_agent_memory_budget_and_spawn"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_usage_records",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "agent_id", sa.String(length=36),
            sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "run_id", sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("model", sa.String(length=240), nullable=False),
        sa.Column("operation", sa.String(length=40), nullable=False, server_default="completion"),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_agent_usage_agent_created", "agent_usage_records", ["agent_id", "created_at"]
    )
    op.create_index(
        "ix_agent_usage_run_id", "agent_usage_records", ["run_id"]
    )
    # Seed the singleton budget row before requests can contend for the ledger lock.
    op.execute(sa.text(
        "INSERT INTO ecosystem_budgets (id, currency, total_limit) "
        "VALUES ('workspace', 'USD', NULL) ON CONFLICT (id) DO NOTHING"
    ))


def downgrade() -> None:
    op.drop_index("ix_agent_usage_run_id", table_name="agent_usage_records")
    op.drop_index("ix_agent_usage_agent_created", table_name="agent_usage_records")
    op.drop_table("agent_usage_records")
