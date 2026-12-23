import asyncio
import importlib.util
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import Column, MetaData, String, Table, create_engine, inspect

from app import main
from app.models import WorkspaceProductValidationEvidence
from app.schemas import WorkspaceProductValidationEvidenceIn


class FakeScalars:
    def __init__(self, values):
        self.values = values

    def all(self):
        return list(self.values)


class FakeSession:
    def __init__(self, product=None, evidence=None):
        self.product = product
        self.evidence = list(evidence or [])
        self.added = []
        self.commits = 0
        self.refreshed = None
        self.rolled_back = False

    async def get(self, model, key, **kwargs):
        assert model is main.WorkspaceProduct
        return self.product if self.product and self.product.id == key else None

    def add(self, value):
        self.added.append(value)
        self.evidence.append(value)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rolled_back = True

    async def refresh(self, value):
        self.refreshed = value
        if getattr(value, "id", None) is None:
            value.id = "evidence-record-1"
        if getattr(value, "recorded_at", None) is None:
            value.recorded_at = datetime.now(timezone.utc)

    async def scalars(self, statement):
        ordered = sorted(
            self.evidence,
            key=lambda item: (item.occurred_at, item.recorded_at, item.id),
            reverse=True,
        )
        return FakeScalars(ordered)


def _product(**overrides):
    fields = {
        "id": "product-1",
        "created_by_agent_id": "agent-1",
        "name": "Prototype",
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


def _payload(**overrides):
    values = {
        "event_type": "problem_interview",
        "outcome": "positive",
        "buyer_segment": "Small operations teams",
        "buyer_count": 3,
        "evidence_note": (
            "Three anonymised interviews described the same recurring reporting problem."
        ),
        "evidence_url": "https://evidence.example.org/interview-summary",
        "occurred_at": "2026-12-23T10:00:00+02:00",
        "owner_confirmed": True,
    }
    values.update(overrides)
    return WorkspaceProductValidationEvidenceIn(**values)


def test_validation_evidence_schema_requires_timezone_and_public_https_reference():
    with pytest.raises(ValueError, match="timezone"):
        _payload(occurred_at="2026-12-23T10:00:00")
    for url in (
        "http://evidence.example.org/summary",
        "https://user:pass@evidence.example.org/summary",
        "https://evidence.example.org/summary?token=secret",
        "https://localhost/summary",
        "https://127.0.0.1/summary",
        "https://192.168.1.4/summary",
    ):
        with pytest.raises(ValueError):
            _payload(evidence_url=url)


def test_record_product_validation_evidence_appends_owner_attested_observation():
    product = _product()
    session = FakeSession(product)
    result = asyncio.run(
        main.record_workspace_product_validation_evidence(
            product.id, _payload(), session
        )
    )

    assert isinstance(result, WorkspaceProductValidationEvidence)
    assert result.product_id == product.id
    assert result.event_type == "problem_interview"
    assert result.outcome == "positive"
    assert result.buyer_segment == "Small operations teams"
    assert result.buyer_count == 3
    assert result.occurred_at == datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc)
    assert result.owner_confirmed is True
    assert result.event_source == "owner_attestation"
    assert session.added == [result]
    assert session.commits == 1
    assert session.refreshed is result


def test_product_validation_evidence_requires_an_assigned_private_workspace():
    session = FakeSession(_product(created_by_agent_id=None))
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            main.record_workspace_product_validation_evidence(
                "product-1", _payload(), session
            )
        )
    assert error.value.status_code == 409
    assert session.added == []
    assert session.commits == 0


def test_product_validation_evidence_requires_owner_confirmation():
    session = FakeSession(_product())
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            main.record_workspace_product_validation_evidence(
                "product-1", _payload(owner_confirmed=False), session
            )
        )
    assert error.value.status_code == 422
    assert session.added == []
    assert session.commits == 0


def test_product_validation_evidence_rejects_missing_products():
    session = FakeSession(None)
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            main.record_workspace_product_validation_evidence(
                "unknown-product", _payload(), session
            )
        )
    assert error.value.status_code == 404


def test_list_product_validation_evidence_returns_newest_observations_first():
    earlier = WorkspaceProductValidationEvidence(
        id="evidence-1",
        product_id="product-1",
        event_type="problem_interview",
        outcome="neutral",
        buyer_segment="Small operations teams",
        buyer_count=1,
        evidence_note="The buyer described a relevant problem but no solution preference.",
        evidence_url=None,
        occurred_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
        recorded_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
        owner_confirmed=True,
        event_source="owner_attestation",
    )
    later = WorkspaceProductValidationEvidence(
        id="evidence-2",
        product_id="product-1",
        event_type="prototype_demo",
        outcome="negative",
        buyer_segment="Small operations teams",
        buyer_count=2,
        evidence_note="Both reviewers preferred their current process over the prototype.",
        evidence_url=None,
        occurred_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
        recorded_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
        owner_confirmed=True,
        event_source="owner_attestation",
    )
    session = FakeSession(_product(), [earlier, later])
    result = asyncio.run(
        main.list_workspace_product_validation_evidence(
            "product-1", limit=50, offset=0, session=session
        )
    )
    assert [item.id for item in result] == ["evidence-2", "evidence-1"]


def test_validation_evidence_migration_creates_index_and_cascade_foreign_key(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0067_product_validation_evidence.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_0067_product_validation_evidence",
        migration_path,
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    Table(
        "workspace_products",
        metadata,
        Column("id", String(36), primary_key=True),
    )
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            monkeypatch.setattr(
                migration,
                "op",
                Operations(MigrationContext.configure(connection)),
            )
            migration.upgrade()
            columns = {
                item["name"]: item
                for item in inspect(connection).get_columns(
                    "workspace_product_validation_evidence"
                )
            }
            assert columns["recorded_at"]["nullable"] is False
            assert columns["owner_confirmed"]["nullable"] is False
            assert "ix_product_validation_evidence_product_recorded" in {
                item["name"] for item in inspect(connection).get_indexes(
                    "workspace_product_validation_evidence"
                )
            }
            foreign_keys = inspect(connection).get_foreign_keys(
                "workspace_product_validation_evidence"
            )
            assert foreign_keys[0]["referred_table"] == "workspace_products"
            assert foreign_keys[0]["options"]["ondelete"] == "CASCADE"
            migration.downgrade()
            assert "workspace_product_validation_evidence" not in inspect(connection).get_table_names()
    finally:
        engine.dispose()
