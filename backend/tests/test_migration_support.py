import importlib.util
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import JSON, Column, MetaData, String, Table, create_engine, inspect, insert, select

import app.migration_support as migration_support


def test_fresh_alembic_version_table_supports_long_revision_ids():
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as connection:
            migration_support.ensure_alembic_version_table_capacity(connection)
            column = next(
                item
                for item in inspect(connection).get_columns("alembic_version")
                if item["name"] == "version_num"
            )
            assert column["type"].length == 128

            # This revision identifier exceeds Alembic's default VARCHAR(32).
            revision = "0032_shared_workflow_memory_privacy"
            connection.exec_driver_sql(
                "INSERT INTO alembic_version (version_num) VALUES (?)",
                (revision,),
            )
            assert connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one() == revision
    finally:
        engine.dispose()


def test_existing_postgres_alembic_version_column_is_widened_in_place(monkeypatch):
    class FakeConnection:
        dialect = SimpleNamespace(name="postgresql")

        def __init__(self):
            self.statements = []

        def exec_driver_sql(self, statement):
            self.statements.append(statement)

    connection = FakeConnection()
    fake_inspector = SimpleNamespace(
        get_table_names=lambda: ["alembic_version"],
        get_columns=lambda table_name: [
            {"name": "version_num", "type": String(length=32)}
        ],
    )
    monkeypatch.setattr(migration_support, "inspect", lambda _: fake_inspector)

    migration_support.ensure_alembic_version_table_capacity(connection)

    assert connection.statements == [
        "ALTER TABLE alembic_version "
        "ALTER COLUMN version_num TYPE VARCHAR(128)"
    ]


def test_postgres_alembic_version_column_is_not_rewritten_when_already_wide(monkeypatch):
    class FakeConnection:
        dialect = SimpleNamespace(name="postgresql")

        def __init__(self):
            self.statements = []

        def exec_driver_sql(self, statement):
            self.statements.append(statement)

    connection = FakeConnection()
    fake_inspector = SimpleNamespace(
        get_table_names=lambda: ["alembic_version"],
        get_columns=lambda table_name: [
            {"name": "version_num", "type": String(length=128)}
        ],
    )
    monkeypatch.setattr(migration_support, "inspect", lambda _: fake_inspector)

    migration_support.ensure_alembic_version_table_capacity(connection)

    assert connection.statements == []



def test_workflow_edge_migration_backfills_directional_ports_and_downgrade(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0051_workflow_connection_ports.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_0051_workflow_connection_ports",
        migration_path,
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    diagrams = Table(
        "workflow_diagrams",
        metadata,
        Column("id", String(36), primary_key=True),
        Column("connections", JSON, nullable=False),
    )
    try:
        metadata.create_all(engine)
        original_edges = [
            {"source_id": "agent-a", "target_id": "agent-b"},
            {
                "source_id": "agent-b",
                "source_port": "output",
                "target_id": "agent-c",
                "target_port": "input",
            },
        ]
        with engine.begin() as connection:
            connection.execute(
                insert(diagrams).values(id="workspace", connections=original_edges)
            )
            monkeypatch.setattr(
                migration,
                "op",
                SimpleNamespace(get_bind=lambda: connection),
            )
            migration.upgrade()
            migrated = connection.execute(
                select(diagrams.c.connections).where(diagrams.c.id == "workspace")
            ).scalar_one()
            assert migrated == [
                {
                    "source_id": "agent-a",
                    "source_port": "output",
                    "target_id": "agent-b",
                    "target_port": "input",
                },
                {
                    "source_id": "agent-b",
                    "source_port": "output",
                    "target_id": "agent-c",
                    "target_port": "input",
                },
            ]

            migration.downgrade()
            downgraded = connection.execute(
                select(diagrams.c.connections).where(diagrams.c.id == "workspace")
            ).scalar_one()
            assert downgraded == [
                {"source_id": "agent-a", "target_id": "agent-b"},
                {"source_id": "agent-b", "target_id": "agent-c"},
            ]
    finally:
        engine.dispose()



def test_workflow_handoff_archive_migration_adds_and_removes_json_column(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0052_workflow_handoff_archive.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_0052_workflow_handoff_archive",
        migration_path,
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    runs = Table(
        "runs",
        metadata,
        Column("id", String(36), primary_key=True),
    )
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(insert(runs).values(id="run-archive"))
            monkeypatch.setattr(
                migration,
                "op",
                Operations(MigrationContext.configure(connection)),
            )
            migration.upgrade()
            assert "workflow_handoffs" in {
                item["name"] for item in inspect(connection).get_columns("runs")
            }
            archive = connection.execute(
                select(sa.column("workflow_handoffs")).select_from(runs)
            ).scalar_one()
            assert archive in ({}, "{}")

            migration.downgrade()
            assert "workflow_handoffs" not in {
                item["name"] for item in inspect(connection).get_columns("runs")
            }
    finally:
        engine.dispose()



def test_workflow_execution_snapshot_migration_adds_nullable_json_column(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0053_workflow_execution_snapshot.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_0053_workflow_execution_snapshot",
        migration_path,
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    runs = Table("runs", metadata, Column("id", String(36), primary_key=True))
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(insert(runs).values(id="run-snapshot"))
            monkeypatch.setattr(
                migration,
                "op",
                Operations(MigrationContext.configure(connection)),
            )
            migration.upgrade()
            columns = {
                item["name"]: item
                for item in inspect(connection).get_columns("runs")
            }
            assert columns["workflow_snapshot"]["nullable"] is True
            migration.downgrade()
            assert "workflow_snapshot" not in {
                item["name"] for item in inspect(connection).get_columns("runs")
            }
    finally:
        engine.dispose()



def test_mcp_integration_health_migration_adds_and_removes_health_columns(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0054_integration_health_state.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_0054_integration_health_state",
        migration_path,
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    integrations = Table(
        "integration_connections",
        metadata,
        Column("id", String(36), primary_key=True),
    )
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(insert(integrations).values(id="mcp-refresh"))
            monkeypatch.setattr(
                migration,
                "op",
                Operations(MigrationContext.configure(connection)),
            )
            migration.upgrade()
            columns = {
                item["name"]: item
                for item in inspect(connection).get_columns("integration_connections")
            }
            assert columns["last_health_check_at"]["nullable"] is True
            assert columns["last_health_error"]["type"].length == 500

            migration.downgrade()
            remaining = {
                item["name"] for item in inspect(connection).get_columns("integration_connections")
            }
            assert "last_health_check_at" not in remaining
            assert "last_health_error" not in remaining
    finally:
        engine.dispose()



def test_agent_execution_plan_migration_adds_and_removes_json_column(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0055_agent_execution_plans.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_0055_agent_execution_plans",
        migration_path,
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    agent_executions = Table(
        "agent_executions",
        metadata,
        Column("id", String(36), primary_key=True),
    )
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(insert(agent_executions).values(id="execution-plan-test"))
            monkeypatch.setattr(
                migration,
                "op",
                Operations(MigrationContext.configure(connection)),
            )
            migration.upgrade()
            columns = {
                item["name"]: item
                for item in inspect(connection).get_columns("agent_executions")
            }
            assert "execution_plan" in columns
            assert columns["execution_plan"]["nullable"] is True
            assert isinstance(columns["execution_plan"]["type"], sa.JSON)

            migration.downgrade()
            assert "execution_plan" not in {
                item["name"] for item in inspect(connection).get_columns("agent_executions")
            }
    finally:
        engine.dispose()



def test_income_expiry_migration_backfills_only_explicit_unambiguous_deadlines(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0065_income_opportunity_expiry_utc.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_0065_income_opportunity_expiry_utc",
        migration_path,
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    leads = Table(
        "income_opportunity_leads",
        metadata,
        Column("id", String(64), primary_key=True),
        Column("expires_at", String(80), nullable=True),
        Column("status", String(24), nullable=False),
    )
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(insert(leads), [
                {"id": "date-only", "expires_at": "2026-12-22", "status": "discovered"},
                {"id": "offset-time", "expires_at": "2026-12-22T11:00:00+02:00", "status": "discovered"},
                {"id": "naive-time", "expires_at": "2026-12-22T11:00:00", "status": "discovered"},
                {"id": "free-form", "expires_at": "Apply by end of month", "status": "discovered"},
                {"id": "missing", "expires_at": None, "status": "discovered"},
            ])
            monkeypatch.setattr(
                migration,
                "op",
                Operations(MigrationContext.configure(connection)),
            )
            migration.upgrade()

            migrated = Table(
                "income_opportunity_leads",
                MetaData(),
                autoload_with=connection,
            )
            rows = {
                row.id: row.expires_at_utc
                for row in connection.execute(
                    select(migrated.c.id, migrated.c.expires_at_utc)
                )
            }
            assert rows["date-only"] == datetime(2026, 12, 23)
            assert rows["offset-time"] == datetime(2026, 12, 22, 9, 0)
            assert rows["naive-time"] is None
            assert rows["free-form"] is None
            assert rows["missing"] is None
            assert "ix_income_opportunity_expiry_status" in {
                index["name"] for index in inspect(connection).get_indexes(
                    "income_opportunity_leads"
                )
            }

            migration.downgrade()
            assert "expires_at_utc" not in {
                item["name"] for item in inspect(connection).get_columns(
                    "income_opportunity_leads"
                )
            }
    finally:
        engine.dispose()
