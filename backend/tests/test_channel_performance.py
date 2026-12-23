from datetime import datetime, timezone
from decimal import Decimal
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import asyncio

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Column, MetaData, String, Table, create_engine, inspect

from app.channel_performance import (
    ChannelPerformanceError,
    append_channel_performance_snapshot,
    channel_performance_record_matches_task,
    channel_performance_owner_confirmation_matches_task,
    selected_plan_channel_ids,
    summarize_channel_performance,
)
from app.models import WorkspaceProductChannelPerformanceSnapshot
from app.schemas import WorkspaceProductChannelPerformanceSnapshotIn


PLAN_ID = "a1b2c3d4e5f60718"


def _product(**overrides):
    values = {
        "id": "product-1",
        "created_by_agent_id": "agent-1",
        "name": "Reporting Toolkit",
        "files": {
            f"go-to-market/plans/{PLAN_ID}/channel-experiments.json": json.dumps({
                "plan_id": PLAN_ID,
                "product_id": "product-1",
                "channels": [
                    {"channel_id": "search_content"},
                    {"channel_id": "communities"},
                ],
            }),
        },
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _payload(**overrides):
    values = {
        "plan_id": PLAN_ID,
        "measurement_reference": "search-week-01",
        "channel_id": "search_content",
        "observed_at": "2026-12-23T10:00:00+02:00",
        "impressions": 1000,
        "visits": 100,
        "qualified_leads": 10,
        "trials": 4,
        "reported_sales": 1,
        "spend_amount": Decimal("90.00"),
        "spend_currency": "usd",
        "evidence_note": "Owner-confirmed cumulative results for the first search experiment period.",
        "evidence_url": "https://evidence.example.org/search-week-01",
        "owner_confirmed": True,
    }
    values.update(overrides)
    return WorkspaceProductChannelPerformanceSnapshotIn(**values)


def test_channel_snapshot_keeps_unreported_metrics_unknown_instead_of_zero():
    payload = _payload(
        impressions=None,
        visits=None,
        qualified_leads=2,
        trials=None,
        reported_sales=None,
        spend_amount=None,
        spend_currency=None,
    )
    assert payload.impressions is None
    assert payload.visits is None
    assert payload.qualified_leads == 2
    assert payload.trials is None
    assert payload.reported_sales is None
    with pytest.raises(ValueError, match="at least one measured"):
        _payload(
            impressions=None, visits=None, qualified_leads=None,
            trials=None, reported_sales=None, spend_amount=None, spend_currency=None,
        )


def test_channel_performance_agent_write_requires_explicit_confirmation_and_labelled_values():
    task = (
        "I confirm these results. Record the channel performance results: "
        "impressions 1000, visits 100, qualified leads 10, trials 4, "
        "reported sales 1, spend USD 90.00."
    )
    metrics = {
        "impressions": 1000, "visits": 100, "qualified_leads": 10,
        "trials": 4, "reported_sales": 1, "spend_amount": Decimal("90.0"),
        "spend_currency": "USD",
    }
    assert channel_performance_owner_confirmation_matches_task(task, metrics)
    assert not channel_performance_owner_confirmation_matches_task(
        task.replace("I confirm these results.", "The results were mentioned."),
        metrics,
    )
    assert not channel_performance_owner_confirmation_matches_task(
        task.replace("visits 100", "visits 999"),
        metrics,
    )


def test_channel_snapshot_schema_requires_timezone_safe_evidence_and_currency_pair():
    with pytest.raises(ValueError, match="timezone"):
        _payload(observed_at="2026-12-23T10:00:00")
    with pytest.raises(ValueError, match="both spend_amount"):
        _payload(spend_currency=None)
    with pytest.raises(ValueError, match="both spend_amount"):
        _payload(spend_amount=None)
    with pytest.raises(ValueError, match="anonymised evidence notes"):
        _payload(evidence_note="Owner evidence for jane@example.org was copied into this note.")
    for url in (
        "http://evidence.example.org/results",
        "https://user:pass@evidence.example.org/results",
        "https://evidence.example.org/results?token=secret",
        "https://localhost/results",
        "https://127.0.0.1/results",
    ):
        with pytest.raises(ValueError):
            _payload(evidence_url=url)
    payload = _payload()
    assert payload.spend_currency == "USD"
    assert payload.observed_at == datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc)


def test_summary_uses_latest_cumulative_snapshot_per_channel_and_compares_same_currency():
    rows = [
        SimpleNamespace(
            id="old-search", plan_id=PLAN_ID, channel_id="search_content",
            observed_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            recorded_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            impressions=100, visits=10, qualified_leads=1, trials=0, reported_sales=0,
            spend_amount=Decimal("50"), spend_currency="USD",
            event_source="owner_attestation", owner_confirmed=True,
        ),
        SimpleNamespace(
            id="new-search", plan_id=PLAN_ID, channel_id="search_content",
            observed_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
            recorded_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
            impressions=1000, visits=200, qualified_leads=20, trials=6, reported_sales=2,
            spend_amount=Decimal("100"), spend_currency="USD",
            event_source="owner_attestation", owner_confirmed=True,
        ),
        SimpleNamespace(
            id="new-communities", plan_id=PLAN_ID, channel_id="communities",
            observed_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
            recorded_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
            impressions=500, visits=100, qualified_leads=20, trials=5, reported_sales=1,
            spend_amount=Decimal("40"), spend_currency="USD",
            event_source="owner_attestation", owner_confirmed=True,
        ),
    ]
    summary = summarize_channel_performance(rows, plan_id=PLAN_ID)
    search = next(item for item in summary["channels"] if item["channel_id"] == "search_content")
    assert search["history_snapshot_count"] == 2
    assert search["cumulative_metrics"]["impressions"] == 1000
    assert search["rates"]["qualified_lead_per_visit"] == 0.1
    assert search["owner_reported_spend"]["cost_per_qualified_lead"] == "5.000000"
    assert summary["lowest_reported_cost_per_qualified_lead"]["channel_id"] == "communities"
    assert summary["interpretation_guardrails"]["cash_revenue_verified"] is False
    assert search["evidence"]["reported_sales_are_verified"] is False
    assert "snapshots are never summed" in summary["comparison_basis"]


def test_summary_refuses_cross_currency_cost_leader():
    rows = [
        {"plan_id": PLAN_ID, "channel_id": "search_content", "observed_at": "2026-12-22T00:00:00Z",
         "impressions": 10, "visits": 4, "qualified_leads": 2, "trials": 0, "reported_sales": 0,
         "spend_amount": "10", "spend_currency": "USD"},
        {"plan_id": PLAN_ID, "channel_id": "communities", "observed_at": "2026-12-22T00:00:00Z",
         "impressions": 10, "visits": 5, "qualified_leads": 2, "trials": 0, "reported_sales": 0,
         "spend_amount": "8", "spend_currency": "EUR"},
    ]
    assert summarize_channel_performance(rows, plan_id=PLAN_ID)["lowest_reported_cost_per_qualified_lead"] is None


def test_plan_channels_are_loaded_from_the_owning_products_saved_plan():
    assert selected_plan_channel_ids(_product(), PLAN_ID) == {"search_content", "communities"}
    with pytest.raises(ChannelPerformanceError, match="does not exist"):
        selected_plan_channel_ids(_product(files={}), PLAN_ID)
    with pytest.raises(ChannelPerformanceError, match="16-character"):
        selected_plan_channel_ids(_product(), "invalid")


class FakeSession:
    def __init__(self, existing=None):
        self.existing = existing
        self.added = []
        self.commits = 0
        self.rollbacks = 0
        self.refreshed = None

    async def scalar(self, statement):
        return self.existing

    def add(self, value):
        self.added.append(value)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    async def refresh(self, value):
        self.refreshed = value
        value.id = "snapshot-1"
        value.recorded_at = datetime(2026, 12, 23, tzinfo=timezone.utc)


def test_append_channel_snapshot_persists_owner_attested_record():
    session = FakeSession()
    product = _product()
    snapshot, created = asyncio.run(append_channel_performance_snapshot(session, product, _payload()))
    assert created is True
    assert isinstance(snapshot, WorkspaceProductChannelPerformanceSnapshot)
    assert snapshot.product_id == product.id
    assert snapshot.channel_id == "search_content"
    assert snapshot.observed_at == datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc)
    assert snapshot.spend_currency == "USD"
    assert snapshot.owner_confirmed is True
    assert snapshot.event_source == "owner_attestation"
    assert session.commits == 1
    assert session.refreshed is snapshot


def test_append_channel_snapshot_requires_private_plan_selected_channel_and_owner_confirmation():
    with pytest.raises(ChannelPerformanceError, match="private workspace"):
        asyncio.run(append_channel_performance_snapshot(
            FakeSession(), _product(created_by_agent_id=None), _payload()
        ))
    with pytest.raises(ChannelPerformanceError, match="owner confirmation"):
        asyncio.run(append_channel_performance_snapshot(
            FakeSession(), _product(), _payload(owner_confirmed=False)
        ))
    with pytest.raises(ChannelPerformanceError, match="not part"):
        asyncio.run(append_channel_performance_snapshot(
            FakeSession(), _product(), _payload(channel_id="paid_acquisition")
        ))


def test_channel_performance_task_match_requires_explicit_recording_intent():
    assert channel_performance_record_matches_task("Record the channel performance results supplied here.")
    assert channel_performance_record_matches_task("Log the acquisition metrics for the experiment.")
    assert not channel_performance_record_matches_task("Analyze the channel performance results.")
    assert not channel_performance_record_matches_task("Do not record channel performance results.")
    assert not channel_performance_record_matches_task("Record a product source-file change.")


def test_channel_performance_migration_creates_indexes_constraints_and_cascade_foreign_key(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1] / "alembic" / "versions"
        / "0069_product_channel_performance.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0069_product_channel_performance", migration_path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    Table("workspace_products", metadata, Column("id", String(36), primary_key=True))
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
            migration.upgrade()
            columns = {
                item["name"]: item
                for item in inspect(connection).get_columns("workspace_product_channel_performance")
            }
            assert columns["recorded_at"]["nullable"] is False
            assert columns["owner_confirmed"]["nullable"] is False
            assert "ix_product_channel_performance_plan_channel_observed" in {
                item["name"] for item in inspect(connection).get_indexes("workspace_product_channel_performance")
            }
            constraints = inspect(connection).get_check_constraints("workspace_product_channel_performance")
            assert len(constraints) >= 12
            foreign_keys = inspect(connection).get_foreign_keys("workspace_product_channel_performance")
            assert foreign_keys[0]["referred_table"] == "workspace_products"
            assert foreign_keys[0]["options"]["ondelete"] == "CASCADE"
            migration.downgrade()
            assert "workspace_product_channel_performance" not in inspect(connection).get_table_names()
    finally:
        engine.dispose()


def test_channel_snapshot_is_idempotent_for_identical_reference_and_rejects_rewrites():
    existing = SimpleNamespace(
        id="snapshot-existing",
        product_id="product-1",
        plan_id=PLAN_ID,
        measurement_reference="search-week-01",
        channel_id="search_content",
        observed_at=datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc),
        impressions=1000,
        visits=100,
        qualified_leads=10,
        trials=4,
        reported_sales=1,
        spend_amount=Decimal("90.00"),
        spend_currency="USD",
        evidence_note="Owner-confirmed cumulative results for the first search experiment period.",
        evidence_url="https://evidence.example.org/search-week-01",
        owner_confirmed=True,
        event_source="owner_attestation",
    )
    session = FakeSession(existing=existing)
    product = _product()
    duplicate, created = asyncio.run(
        append_channel_performance_snapshot(session, product, _payload())
    )
    assert duplicate is existing
    assert created is False
    assert session.added == []
    assert session.commits == 0

    with pytest.raises(ChannelPerformanceError, match="different data"):
        asyncio.run(
            append_channel_performance_snapshot(
                session, product, _payload(visits=101)
            )
        )


def test_channel_plan_must_belong_to_the_product_whose_metrics_are_recorded():
    product = _product(files={
        f"go-to-market/plans/{PLAN_ID}/channel-experiments.json": json.dumps({
            "plan_id": PLAN_ID,
            "product_id": "some-other-product",
            "channels": [{"channel_id": "search_content"}],
        }),
    })
    with pytest.raises(ChannelPerformanceError, match="does not belong"):
        selected_plan_channel_ids(product, PLAN_ID)
