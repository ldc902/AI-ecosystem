import asyncio
from types import SimpleNamespace

import pytest

from app.income_ledger import record_verified_payout_event


class FakeSession:
    def __init__(self, existing=None, transaction_existing=None):
        self.existing = existing
        self.transaction_existing = transaction_existing
        self.scalar_calls = 0
        self.added = None

    async def scalar(self, statement):
        self.scalar_calls += 1
        return self.existing if self.scalar_calls == 1 else self.transaction_existing

    def add(self, entry):
        self.added = entry

    async def flush(self):
        self.added.id = "ledger-entry-1"


def payout_event(**overrides):
    event = {
        "provider": "Example Provider",
        "event_id": "evt-001",
        "transaction_id": "txn-001",
        "event_type": "payout.paid",
        "amount": "42.50",
        "currency": "USD",
        "occurred_at": "2026-12-18T12:00:00+00:00",
        "destination_status": "credited",
        "destination_reference": "opaque-destination-ref",
        "signature_verified": True,
        "actual_income_verified": True,
    }
    event.update(overrides)
    return event


def test_records_credited_payout_as_received():
    session = FakeSession()
    result = asyncio.run(record_verified_payout_event(session, payout_event()))
    assert result == {
        "entry_id": "ledger-entry-1",
        "duplicate": False,
        "status": "received",
        "actual_income_verified": True,
    }
    assert session.added.amount == 42.50
    assert session.added.signature_verified is True


def test_records_unsettled_payout_as_pending():
    session = FakeSession()
    result = asyncio.run(record_verified_payout_event(
        session,
        payout_event(destination_status="processing", actual_income_verified=False),
    ))
    assert result["status"] == "pending"
    assert result["actual_income_verified"] is False
    assert session.added.destination_status == "processing"


def test_duplicate_provider_event_is_not_inserted_twice():
    event = payout_event()
    from datetime import datetime
    existing = SimpleNamespace(
        id="existing-entry",
        status="received",
        actual_income_verified=True,
        provider_transaction_id=event["transaction_id"],
        event_type=event["event_type"],
        amount=42.50,
        currency="USD",
        occurred_at=datetime.fromisoformat(event["occurred_at"]),
        destination_reference=event["destination_reference"],
    )
    session = FakeSession(existing=existing)
    result = asyncio.run(record_verified_payout_event(session, event))
    assert result["duplicate"] is True
    assert result["entry_id"] == "existing-entry"
    assert session.added is None


def _settled_transaction_from(event):
    from datetime import datetime
    return SimpleNamespace(
        id="existing-entry",
        status="received",
        actual_income_verified=True,
        provider_transaction_id=event["transaction_id"],
        amount=float(event["amount"]),
        currency=event["currency"],
        destination_reference=event["destination_reference"],
    )


def test_event_id_reuse_with_changed_amount_is_rejected():
    from datetime import datetime
    event = payout_event()
    existing = SimpleNamespace(
        id="existing-entry",
        status="received",
        actual_income_verified=True,
        provider_transaction_id=event["transaction_id"],
        event_type=event["event_type"],
        amount=42.50,
        currency="USD",
        occurred_at=datetime.fromisoformat(event["occurred_at"]),
        destination_reference=event["destination_reference"],
    )
    with pytest.raises(ValueError, match="reused"):
        asyncio.run(record_verified_payout_event(
            FakeSession(existing=existing), payout_event(amount="99.00")
        ))


def test_distinct_events_for_the_same_settled_transaction_do_not_double_count():
    event = payout_event()
    existing = _settled_transaction_from(event)
    session = FakeSession(transaction_existing=existing)
    result = asyncio.run(record_verified_payout_event(
        session, payout_event(event_id="evt-002", event_type="payout.settled")
    ))
    assert result["duplicate"] is True
    assert result["entry_id"] == "existing-entry"
    assert session.added is None


def test_same_transaction_with_conflicting_amount_is_rejected():
    event = payout_event()
    existing = _settled_transaction_from(event)
    with pytest.raises(ValueError, match="conflicting amount"):
        asyncio.run(record_verified_payout_event(
            FakeSession(transaction_existing=existing),
            payout_event(event_id="evt-002", amount="99.00"),
        ))


def test_rejects_events_without_verified_signature():
    with pytest.raises(ValueError, match="signature-verified"):
        asyncio.run(record_verified_payout_event(
            FakeSession(), payout_event(signature_verified=False)
        ))


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": "-1"},
        {"amount": "NaN"},
        {"currency": "US"},
        {"occurred_at": "2026-12-18T12:00:00"},
        {"event_id": ""},
        {"transaction_id": ""},
    ],
)
def test_rejects_invalid_ledger_events(overrides):
    with pytest.raises(ValueError):
        asyncio.run(record_verified_payout_event(FakeSession(), payout_event(**overrides)))


@pytest.mark.parametrize("destination_status", ["failed", "reversed"])
def test_non_received_payout_states_are_preserved_for_review(destination_status):
    session = FakeSession()
    result = asyncio.run(record_verified_payout_event(
        session,
        payout_event(destination_status=destination_status, actual_income_verified=False),
    ))
    assert result["status"] == "pending"
    assert result["actual_income_verified"] is False
    assert session.added.destination_status == destination_status


def test_credited_event_cannot_be_persisted_without_verified_income():
    with pytest.raises(ValueError, match="credited or settled"):
        asyncio.run(record_verified_payout_event(
            FakeSession(),
            payout_event(actual_income_verified=False),
        ))


@pytest.mark.parametrize("destination_status", ["unknown", "authorized", "initiated"])
def test_rejects_unsupported_destination_states(destination_status):
    with pytest.raises(ValueError, match="Unsupported payout destination status"):
        asyncio.run(record_verified_payout_event(
            FakeSession(),
            payout_event(destination_status=destination_status, actual_income_verified=False),
        ))


def test_income_ledger_summary_separates_pending_failed_and_reversed_events():
    from decimal import Decimal
    from app.income_ledger import get_income_ledger_summary

    class Result:
        def all(self):
            return [("USD", Decimal("42.50"))]

    class SummarySession:
        def __init__(self):
            self.counts = iter([3, 2, 1])

        async def execute(self, statement):
            return Result()

        async def scalar(self, statement):
            return next(self.counts)

    result = asyncio.run(get_income_ledger_summary(SummarySession()))
    assert result == {
        "received_by_currency": {"USD": "42.50"},
        "pending_events": 3,
        "failed_events": 2,
        "reversed_events": 1,
        "totals_are_not_converted": True,
    }
