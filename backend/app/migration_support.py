"""Compatibility helpers for running Alembic against supported databases."""
from __future__ import annotations

from sqlalchemy import Column, MetaData, String, Table, inspect


ALEMBIC_VERSION_TABLE = "alembic_version"
ALEMBIC_VERSION_COLUMN = "version_num"
ALEMBIC_VERSION_LENGTH = 128


def ensure_alembic_version_table_capacity(connection) -> None:
    """Create or widen Alembic's version table for descriptive revision IDs.

    Alembic currently creates version_num as VARCHAR(32). This project has
    revision identifiers longer than that. Provisioning the table before
    MigrationContext does prevents Alembic from creating the undersized default
    table on a fresh database. Existing PostgreSQL installations are widened
    in place, preserving the current revision and all application data.
    """
    inspector = inspect(connection)
    if ALEMBIC_VERSION_TABLE not in inspector.get_table_names():
        Table(
            ALEMBIC_VERSION_TABLE,
            MetaData(),
            Column(
                ALEMBIC_VERSION_COLUMN,
                String(length=ALEMBIC_VERSION_LENGTH),
                nullable=False,
                primary_key=True,
            ),
        ).create(connection)
        return

    # SQLite does not enforce VARCHAR lengths; PostgreSQL does. Keep the
    # existing PostgreSQL version value intact while expanding its capacity.
    if connection.dialect.name != "postgresql":
        return

    version_column = next(
        (
            column
            for column in inspector.get_columns(ALEMBIC_VERSION_TABLE)
            if column["name"] == ALEMBIC_VERSION_COLUMN
        ),
        None,
    )
    if version_column is None:
        raise RuntimeError(
            "The existing Alembic version table has no version_num column."
        )

    current_length = getattr(version_column["type"], "length", None)
    if current_length is not None and current_length < ALEMBIC_VERSION_LENGTH:
        connection.exec_driver_sql(
            "ALTER TABLE alembic_version "
            "ALTER COLUMN version_num TYPE VARCHAR(128)"
        )
