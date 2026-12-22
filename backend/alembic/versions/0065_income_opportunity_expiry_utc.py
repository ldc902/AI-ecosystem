"""Store normalized UTC income-opportunity deadlines for lifecycle maintenance.

Revision ID: 0065_income_opportunity_expiry_utc
Revises: 0064_income_ledger_destination_status
"""
from datetime import date, datetime, time, timedelta, timezone

from alembic import op
import sqlalchemy as sa


revision = "0065_income_opportunity_expiry_utc"
down_revision = "0064_income_ledger_destination_status"
branch_labels = None
depends_on = None


def _expiry_utc(value: str | None) -> datetime | None:
    """Mirror the conservative runtime parser for existing deadline evidence."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if len(raw) == 10:
        try:
            expiry_date = date.fromisoformat(raw)
        except ValueError:
            pass
        else:
            return datetime.combine(
                expiry_date + timedelta(days=1),
                time.min,
                tzinfo=timezone.utc,
            )
    try:
        expiry_datetime = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if expiry_datetime.tzinfo is None:
        return None
    return expiry_datetime.astimezone(timezone.utc)


def upgrade() -> None:
    op.add_column(
        "income_opportunity_leads",
        sa.Column("expires_at_utc", sa.DateTime(timezone=True), nullable=True),
    )
    bind = op.get_bind()
    leads = sa.table(
        "income_opportunity_leads",
        sa.column("id", sa.String(64)),
        sa.column("expires_at", sa.String(80)),
        sa.column("expires_at_utc", sa.DateTime(timezone=True)),
    )
    rows = bind.execute(
        sa.select(leads.c.id, leads.c.expires_at).where(leads.c.expires_at.is_not(None))
    ).all()
    updates = [
        {"row_key": row.id, "deadline_utc": parsed}
        for row in rows
        if (parsed := _expiry_utc(row.expires_at)) is not None
    ]
    if updates:
        statement = sa.update(leads).where(
            leads.c.id == sa.bindparam("row_key", type_=sa.String(64))
        ).values(
            expires_at_utc=sa.bindparam(
                "deadline_utc",
                type_=sa.DateTime(timezone=True),
            )
        )
        bind.execute(statement, updates)
    op.create_index(
        "ix_income_opportunity_expiry_status",
        "income_opportunity_leads",
        ["expires_at_utc", "status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_income_opportunity_expiry_status",
        table_name="income_opportunity_leads",
    )
    op.drop_column("income_opportunity_leads", "expires_at_utc")
