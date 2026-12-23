import asyncio
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.income_ledger import get_income_ledger_summary, record_verified_payout_event


class FakeSession:
    def __init__(
        self,
        existing=None,
        transaction_existing=None,
        transaction_entries=None,
        lead=None,
    ):
        self.existing = existing
        self.transaction_entries = list(
            transaction_entries
            if transaction_entries is not None
            else ([transaction_existing] if transaction_existing is not None else [])
        )
        self.lead = lead
        self.added_entries = []
        self.added = None
        self.scalar_calls = 0

    async def scalar(self, statement):
        self.scalar_calls += 1
        return self.existing

    async def scalars(self, statement):
        return SimpleNamespace(all=lambda: list(self.transaction_entries))

    async def get(self, model, key, **kwargs):
        if self.lead is not None and key == self.lead.id:
            return self.lead
        return None

    def add(self, entry):
        self.added = entry
        self.added_entries.append(entry)

    async def flush(self):
        for index, item in enumerate(self.added_entries, start=1):
            if getattr(item, "id", None) is None:
                item.id = f"ledger-entry-{index}"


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


def _settled_transaction_from(event):
    return SimpleNamespace(
        id="existing-entry",
        status="received",
        actual_income_verified=True,
        signature_verified=True,
        provider_transaction_id=event["transaction_id"],
        amount=Decimal(str(event["amount"])),
        currency=event["currency"],
        destination_reference=event["destination_reference"],
        destination_status="settled",
        invoice_id=None,
        income_opportunity_id=None,
    )


def test_records_credited_payout_as_received():
    session = FakeSession()
    result = asyncio.run(record_verified_payout_event(session, payout_event()))
    assert result == {
        "entry_id": "ledger-entry-1",
        "duplicate": False,
        "status": "received",
        "actual_income_verified": True,
        "transaction_reversed": False,
    }
    assert session.added.amount == Decimal("42.50")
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
    existing = SimpleNamespace(
        id="existing-entry",
        status="received",
        actual_income_verified=True,
        provider_transaction_id=event["transaction_id"],
        event_type=event["event_type"],
        amount=Decimal("42.50"),
        currency="USD",
        occurred_at=datetime.fromisoformat(event["occurred_at"]),
        destination_reference=event["destination_reference"],
    )
    session = FakeSession(existing=existing)
    result = asyncio.run(record_verified_payout_event(session, event))
    assert result["duplicate"] is True
    assert result["entry_id"] == "existing-entry"
    assert session.added is None


def test_event_id_reuse_with_changed_amount_is_rejected():
    event = payout_event()
    existing = SimpleNamespace(
        id="existing-entry",
        status="received",
        actual_income_verified=True,
        provider_transaction_id=event["transaction_id"],
        event_type=event["event_type"],
        amount=Decimal("42.50"),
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


def test_reversal_updates_the_received_transaction_without_erasing_receipt_evidence():
    existing = _settled_transaction_from(payout_event())
    session = FakeSession(transaction_existing=existing)

    result = asyncio.run(record_verified_payout_event(
        session,
        payout_event(
            event_id="evt-reversed",
            event_type="payout.reversed",
            destination_status="reversed",
            actual_income_verified=False,
        ),
    ))

    assert result["status"] == "reversed"
    assert result["actual_income_verified"] is False
    assert result["transaction_reversed"] is True
    assert existing.status == "reversed"
    # Preserve proof that the original signed event really was a credit.
    assert existing.actual_income_verified is True
    assert session.added.destination_status == "reversed"
    assert session.added.status == "reversed"


def test_reversal_before_credit_prevents_late_credit_event_from_counting_as_received():
    reversal_session = FakeSession()
    asyncio.run(record_verified_payout_event(
        reversal_session,
        payout_event(
            event_id="evt-reversed-first",
            event_type="payout.reversed",
            destination_status="reversed",
            actual_income_verified=False,
        ),
    ))
    reversal = reversal_session.added
    assert reversal.status == "reversed"

    later_credit_session = FakeSession(transaction_entries=[reversal])
    result = asyncio.run(record_verified_payout_event(
        later_credit_session,
        payout_event(event_id="evt-late-credit", event_type="payout.settled"),
    ))

    assert result["status"] == "reversed"
    assert result["actual_income_verified"] is True
    assert later_credit_session.added.actual_income_verified is True
    assert later_credit_session.added.status == "reversed"


def test_reversal_with_conflicting_destination_reference_is_rejected():
    existing = _settled_transaction_from(payout_event())
    with pytest.raises(ValueError, match="conflicting amount, currency, or destination"):
        asyncio.run(record_verified_payout_event(
            FakeSession(transaction_existing=existing),
            payout_event(
                event_id="evt-reversed",
                destination_status="reversed",
                actual_income_verified=False,
                destination_reference="different-destination",
            ),
        ))


def test_reversal_replay_with_the_same_event_id_is_idempotent():
    event = payout_event(
        event_id="evt-reversed",
        event_type="payout.reversed",
        destination_status="reversed",
        actual_income_verified=False,
    )
    existing = SimpleNamespace(
        id="reversal-entry",
        status="reversed",
        actual_income_verified=False,
        provider_transaction_id=event["transaction_id"],
        event_type=event["event_type"],
        amount=Decimal("42.50"),
        currency="USD",
        occurred_at=datetime.fromisoformat(event["occurred_at"]),
        destination_reference=event["destination_reference"],
        destination_status="reversed",
    )
    session = FakeSession(existing=existing)
    result = asyncio.run(record_verified_payout_event(session, event))
    assert result["duplicate"] is True
    assert result["entry_id"] == "reversal-entry"
    assert session.added is None


def test_reversal_recalculates_an_allocated_invoice_and_reopens_its_balance():
    invoice = {
        "invoice_id": "invoice-1",
        "total_amount": "110.00",
        "currency": "USD",
        "status": "paid",
        "amount_paid": "110.00",
        "balance_due": "0.00",
        "paid_at": "2026-12-18T12:00:00+00:00",
        "reconciliations": [{
            "reconciliation_id": "recon-1",
            "ledger_entry_id": "receipt-1",
            "amount": "110.00",
            "currency": "USD",
            "status": "received",
        }],
        "history": [],
    }
    lead = SimpleNamespace(
        id="lead-1",
        status="received",
        actual_income_verified=True,
        assessment={"invoice": invoice, "actual_income_verified": True},
    )
    receipt = SimpleNamespace(
        id="receipt-1",
        status="received",
        actual_income_verified=True,
        signature_verified=True,
        provider_transaction_id="txn-001",
        provider="Example Provider",
        amount=Decimal("110.00"),
        currency="USD",
        destination_reference="opaque-destination-ref",
        destination_status="settled",
        invoice_id="invoice-1",
        income_opportunity_id="lead-1",
    )
    session = FakeSession(transaction_existing=receipt, lead=lead)

    asyncio.run(record_verified_payout_event(
        session,
        payout_event(
            amount="110.00",
            event_id="evt-invoice-reversal",
            event_type="payout.reversed",
            destination_status="reversed",
            actual_income_verified=False,
        ),
    ))

    updated_invoice = lead.assessment["invoice"]
    assert receipt.status == "reversed"
    assert updated_invoice["status"] == "issued"
    assert updated_invoice["amount_paid"] == "0.00"
    assert updated_invoice["balance_due"] == "110.00"
    assert updated_invoice["paid_at"] is None
    assert updated_invoice["reconciliations"][0]["status"] == "reversed"
    assert updated_invoice["reconciliations"][0]["reversal_event_id"] == "evt-invoice-reversal"
    assert updated_invoice["history"][-1]["event"] == "verified_receipt_reversed"
    assert lead.status == "completed"
    assert lead.actual_income_verified is False
    assert lead.assessment["actual_income_verified"] is False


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
        {"amount": "not-a-number"},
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
        payout_event(
            destination_status=destination_status,
            actual_income_verified=False,
            event_type="payout." + destination_status,
        ),
    ))
    assert result["status"] == ("reversed" if destination_status == "reversed" else "pending")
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
