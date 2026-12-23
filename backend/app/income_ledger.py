"""Persistence helpers for authenticated inbound income events."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import IncomeLedgerEntry, IncomeLedgerTransactionGuard, IncomeOpportunityLead


class IncomeLedgerEventConflict(ValueError):
    """A signed provider event conflicts with an already-recorded payout."""


def _decimal_amount(value: Any) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Payout amount must be a finite positive decimal.") from exc
    if not result.is_finite() or result <= 0:
        raise ValueError("Payout amount must be a finite positive decimal.")
    return result


async def _acquire_transaction_guard(
    session: AsyncSession,
    *,
    provider: str,
    transaction_id: str,
) -> None:
    """Serialize all events for a provider transaction, including its first event.

    Locking existing ledger rows is insufficient when a transaction has no rows
    yet. The permanent composite-key guard is created with an atomic upsert and
    then locked. PostgreSQL row locks and SQLite's write transaction both ensure
    a concurrent first credit/reversal waits until the previous event commits.
    """
    dialect = session.get_bind().dialect.name
    values = {
        "provider": provider,
        "provider_transaction_id": transaction_id,
    }
    if dialect == "postgresql":
        statement = postgresql_insert(IncomeLedgerTransactionGuard).values(**values)
    elif dialect == "sqlite":
        statement = sqlite_insert(IncomeLedgerTransactionGuard).values(**values)
    else:
        raise RuntimeError(
            f"Income transaction serialization is not supported for database dialect '{dialect}'."
        )
    await session.execute(statement.on_conflict_do_nothing(
        index_elements=[
            IncomeLedgerTransactionGuard.provider,
            IncomeLedgerTransactionGuard.provider_transaction_id,
        ]
    ))
    guard = await session.scalar(
        select(IncomeLedgerTransactionGuard)
        .where(
            IncomeLedgerTransactionGuard.provider == provider,
            IncomeLedgerTransactionGuard.provider_transaction_id == transaction_id,
        )
        .with_for_update()
    )
    if guard is None:
        raise RuntimeError("Unable to acquire the income transaction serialization guard.")


def _transaction_entry_matches(
    entry: IncomeLedgerEntry,
    *,
    amount: Decimal,
    currency: str,
    destination_reference: str,
) -> bool:
    try:
        existing_amount = Decimal(str(entry.amount))
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        return False
    existing_reference = str(getattr(entry, "destination_reference", None) or "").strip()
    return (
        existing_amount == amount
        and str(entry.currency or "").upper() == currency
        and (
            not destination_reference
            or not existing_reference
            or existing_reference == destination_reference
        )
    )


async def _refresh_invoice_after_reversal(
    session: AsyncSession,
    *,
    receipt: IncomeLedgerEntry,
    reversal_event_id: str,
    reversed_at: datetime,
) -> bool:
    """Recalculate an allocated invoice after its linked receipt is reversed.

    The receipt and reversal event remain in the ledger. Invoice totals are
    derived from the still-received ledger rows, so a reversed receipt cannot
    leave an invoice incorrectly marked paid.
    """
    lead_id = str(getattr(receipt, "income_opportunity_id", None) or "")
    invoice_id = str(getattr(receipt, "invoice_id", None) or "")
    if not lead_id or not invoice_id:
        return False

    lead = await session.get(IncomeOpportunityLead, lead_id, with_for_update=True)
    if lead is None:
        return False

    assessment = lead.assessment if isinstance(lead.assessment, dict) else {}
    invoice = assessment.get("invoice")
    if not isinstance(invoice, dict) or str(invoice.get("invoice_id") or "") != invoice_id:
        return False

    reconciliations = invoice.get("reconciliations")
    reconciliations = reconciliations if isinstance(reconciliations, list) else []
    updated_reconciliations = []
    matched_reconciliation = False
    for item in reconciliations:
        if not isinstance(item, dict):
            updated_reconciliations.append(item)
            continue
        if str(item.get("ledger_entry_id") or "") == str(receipt.id):
            matched_reconciliation = True
            updated_reconciliations.append({
                **item,
                "status": "reversed",
                "reversal_event_id": reversal_event_id,
                "reversed_at": reversed_at.isoformat(),
            })
        else:
            updated_reconciliations.append(item)
    if not matched_reconciliation:
        # The ledger link is authoritative. If an older/malformed invoice
        # snapshot omitted its reconciliation row, add an explicit audit row
        # rather than leaving a paid invoice untouched after a trusted reversal.
        updated_reconciliations.append({
            "reconciliation_id": str(uuid4()),
            "ledger_entry_id": receipt.id,
            "provider": receipt.provider,
            "provider_transaction_id": receipt.provider_transaction_id,
            "amount": format(Decimal(str(receipt.amount)), "f"),
            "currency": receipt.currency,
            "occurred_at": receipt.occurred_at.isoformat(),
            "status": "reversed",
            "reversal_event_id": reversal_event_id,
            "reversed_at": reversed_at.isoformat(),
            "receipt_signature_verified": True,
            "receipt_destination_credited": True,
            "evidence_note": "Recovered from the authoritative ledger link during reversal reconciliation.",
        })

    linked_entries = list((await session.scalars(
        select(IncomeLedgerEntry).where(
            IncomeLedgerEntry.invoice_id == invoice_id,
            IncomeLedgerEntry.income_opportunity_id == lead_id,
            IncomeLedgerEntry.signature_verified.is_(True),
            IncomeLedgerEntry.actual_income_verified.is_(True),
            IncomeLedgerEntry.status == "received",
        ).with_for_update()
    )).all())
    # Keep this guard in Python as well as in SQL so adapters and lightweight
    # test sessions cannot accidentally treat an unrelated row as a receipt.
    valid_entries = [
        entry for entry in linked_entries
        if str(getattr(entry, "invoice_id", None) or "") == invoice_id
        and str(getattr(entry, "income_opportunity_id", None) or "") == lead_id
        and getattr(entry, "signature_verified", False) is True
        and getattr(entry, "actual_income_verified", False) is True
        and getattr(entry, "status", None) == "received"
    ]
    try:
        total = _decimal_amount(invoice.get("total_amount"))
        amount_paid = sum(
            (Decimal(str(entry.amount)) for entry in valid_entries),
            Decimal("0"),
        )
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        amount_paid = Decimal("-1")
        total = Decimal("0")

    history = invoice.get("history")
    history = history if isinstance(history, list) else []
    invoice_is_valid = (
        amount_paid.is_finite()
        and total.is_finite()
        and amount_paid >= 0
        and total > 0
        and amount_paid <= total
    )
    if invoice_is_valid:
        balance_due = total - amount_paid
        fully_paid = balance_due == 0
        invoice_status = (
            "paid" if fully_paid
            else "partially_paid" if amount_paid > 0
            else "issued"
        )
        # Preserve the invoice's recorded decimal scale (at least cents) when
        # serializing recalculated totals; Decimal arithmetic can otherwise
        # turn "0.00" into "0" and make financial displays inconsistent.
        invoice_decimal_places = max(2, max(0, -total.as_tuple().exponent))
        invoice_amount_format = f".{invoice_decimal_places}f"
        paid_amount_text = format(amount_paid, invoice_amount_format)
        balance_due_text = format(balance_due, invoice_amount_format)
        paid_at = invoice.get("paid_at") if fully_paid else None
    else:
        paid_amount_text = invoice.get("amount_paid")
        balance_due_text = invoice.get("balance_due")
        # Preserve all evidence, stop further normal reconciliation, and make
        # the inconsistent invoice state visible for manual review.
        balance_due = None
        amount_paid = None
        fully_paid = False
        invoice_status = "reversal_review_required"
        paid_at = None

    updated_invoice = {
        **invoice,
        "status": invoice_status,
        "reconciliations": updated_reconciliations,
        "amount_paid": paid_amount_text,
        "balance_due": balance_due_text,
        "paid_at": paid_at,
        "history": [*history, {
            "event_id": str(uuid4()),
            "event": "verified_receipt_reversed",
            "recorded_at": reversed_at.isoformat(),
            "reversal_event_id": reversal_event_id,
            "ledger_entry_id": receipt.id,
            "amount": format(Decimal(str(receipt.amount)), "f"),
            "currency": receipt.currency,
            "event_source": "signature_verified_payout_webhook",
            "manual_review_required": not invoice_is_valid,
        }],
    }
    lead.assessment = {
        **assessment,
        "invoice": updated_invoice,
        "actual_income_verified": bool(invoice_is_valid and fully_paid),
    }
    lead.actual_income_verified = bool(invoice_is_valid and fully_paid)
    if invoice_is_valid and not fully_paid and lead.status == "received":
        lead.status = "completed"
    elif not invoice_is_valid and lead.status == "received":
        lead.status = "completed"
    return True


async def record_verified_payout_event(
    session: AsyncSession,
    event: Mapping[str, Any],
) -> dict[str, Any]:
    """Persist a verified event, applying transaction-level reversal state.

    Exact event retries are idempotent. A reversal suppresses the transaction
    from current received totals and invalidates any allocated invoice receipt,
    while the original signed receipt and the signed reversal are both retained.
    A reversal is terminal for a provider transaction ID: later-delivered credit
    events cannot silently restore it; a new payout must use a new transaction ID.
    The caller must commit the session.
    """
    if event.get("signature_verified") is not True:
        raise ValueError("Only signature-verified payout events can enter the ledger.")

    provider = str(event.get("provider") or "").strip()[:100]
    event_id = str(event.get("event_id") or "").strip()
    transaction_id = str(event.get("transaction_id") or "").strip()
    currency = str(event.get("currency") or "").strip().upper()
    event_type = str(event.get("event_type") or "").strip().casefold()
    amount = _decimal_amount(event.get("amount"))
    try:
        occurred_at = datetime.fromisoformat(
            str(event.get("occurred_at")).replace("Z", "+00:00")
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("Payout event timestamp must be a valid timezone-aware datetime.") from exc

    if (
        not provider or not event_id or not transaction_id
        or len(event_id) > 200 or len(transaction_id) > 200
        or len(event_type) > 40
    ):
        raise ValueError("Provider, bounded event ID, transaction ID, and event type are required.")
    if len(currency) != 3 or not currency.isalpha():
        raise ValueError("A positive amount and three-letter currency are required.")
    if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
        raise ValueError("Payout event timestamp must include a timezone.")

    destination_status = str(event.get("destination_status") or "pending").strip().casefold()
    if destination_status not in {"pending", "processing", "credited", "settled", "failed", "reversed"}:
        raise ValueError("Unsupported payout destination status.")
    destination_reference = str(event.get("destination_reference") or "").strip()[:200]
    if destination_status in {"credited", "settled"} and not destination_reference:
        raise ValueError("Credited payouts require a destination reference.")
    if destination_status in {"credited", "settled"} and event.get("actual_income_verified") is not True:
        raise ValueError("credited or settled payout events must be verified before receipt.")
    if event.get("actual_income_verified") is True and destination_status not in {"credited", "settled"}:
        raise ValueError("Only credited or settled payout events can be verified as received.")
    received = destination_status in {"credited", "settled"} and event.get("actual_income_verified") is True
    occurred_at = occurred_at.astimezone(timezone.utc)

    # Always acquire this key before reading the event/transaction history.
    # The stable row exists even when there is not yet an event row to lock.
    await _acquire_transaction_guard(
        session,
        provider=provider,
        transaction_id=transaction_id,
    )

    existing = await session.scalar(
        select(IncomeLedgerEntry).where(
            IncomeLedgerEntry.provider == provider,
            IncomeLedgerEntry.provider_event_id == event_id,
        ).with_for_update()
    )
    if existing is not None:
        same_event = (
            existing.provider_transaction_id == transaction_id
            and existing.event_type == event_type
            and Decimal(str(existing.amount)) == amount
            and existing.currency == currency
            and (
                existing.occurred_at.replace(tzinfo=timezone.utc)
                if existing.occurred_at.tzinfo is None else existing.occurred_at
            ) == occurred_at
            and existing.actual_income_verified is received
            and (
                getattr(existing, "destination_status", None) is None
                or existing.destination_status == destination_status
            )
            and (
                not destination_reference
                or existing.destination_reference == destination_reference
            )
        )
        if not same_event:
            raise IncomeLedgerEventConflict(
                "Provider event ID was reused with a different payout payload."
            )
        return {
            "entry_id": existing.id,
            "duplicate": True,
            "status": existing.status,
            "actual_income_verified": existing.actual_income_verified,
        }

    transaction_entries = list((await session.scalars(
        select(IncomeLedgerEntry).where(
            IncomeLedgerEntry.provider == provider,
            IncomeLedgerEntry.provider_transaction_id == transaction_id,
        ).with_for_update()
    )).all())
    for entry in transaction_entries:
        if not _transaction_entry_matches(
            entry,
            amount=amount,
            currency=currency,
            destination_reference=destination_reference,
        ):
            raise IncomeLedgerEventConflict(
                "A payout transaction was reported with conflicting amount, currency, or destination."
            )

    transaction_reversed = any(
        str(getattr(entry, "destination_status", "") or "").casefold() == "reversed"
        or getattr(entry, "status", None) == "reversed"
        for entry in transaction_entries
    )
    if destination_status == "reversed":
        # Only the first reversal changes the transaction. The new event is
        # still recorded below, so its own event ID remains replay-protected.
        if not transaction_reversed:
            for entry in transaction_entries:
                if entry.status == "received" and entry.actual_income_verified is True:
                    entry.status = "reversed"
                    await _refresh_invoice_after_reversal(
                        session,
                        receipt=entry,
                        reversal_event_id=event_id,
                        reversed_at=occurred_at,
                    )
        transaction_reversed = True

    if transaction_reversed:
        ledger_status = "reversed"
    elif received:
        prior_receipt = next((
            entry for entry in transaction_entries
            if entry.status == "received" and entry.actual_income_verified is True
        ), None)
        if prior_receipt is not None:
            return {
                "entry_id": prior_receipt.id,
                "duplicate": True,
                "status": prior_receipt.status,
                "actual_income_verified": prior_receipt.actual_income_verified,
            }
        ledger_status = "received"
    else:
        ledger_status = "pending"

    entry = IncomeLedgerEntry(
        provider=provider,
        provider_event_id=event_id,
        provider_transaction_id=transaction_id,
        event_type=event_type,
        amount=amount,
        currency=currency,
        status=ledger_status,
        destination_reference=destination_reference or None,
        destination_status=destination_status,
        occurred_at=occurred_at,
        signature_verified=True,
        # A late credit notification remains verified historical evidence, but
        # the transaction's current status stays reversed and is not cash-in.
        actual_income_verified=received,
    )
    session.add(entry)
    await session.flush()
    return {
        "entry_id": entry.id,
        "duplicate": False,
        "status": entry.status,
        "actual_income_verified": entry.actual_income_verified,
        "transaction_reversed": transaction_reversed,
    }


async def get_income_ledger_summary(session: AsyncSession) -> dict[str, Any]:
    """Return current verified receipts grouped by currency, plus event counts."""
    rows = await session.execute(
        select(
            IncomeLedgerEntry.currency,
            func.sum(IncomeLedgerEntry.amount),
        )
        .where(
            IncomeLedgerEntry.status == "received",
            IncomeLedgerEntry.signature_verified.is_(True),
            IncomeLedgerEntry.actual_income_verified.is_(True),
        )
        .group_by(IncomeLedgerEntry.currency)
    )
    received_by_currency = {
        currency: format(amount, "f")
        for currency, amount in rows.all()
    }
    pending_count = await session.scalar(
        select(func.count())
        .select_from(IncomeLedgerEntry)
        .where(
            IncomeLedgerEntry.status == "pending",
            or_(
                IncomeLedgerEntry.destination_status.is_(None),
                IncomeLedgerEntry.destination_status.in_(["pending", "processing"]),
            ),
        )
    )
    failed_count = await session.scalar(
        select(func.count())
        .select_from(IncomeLedgerEntry)
        .where(
            IncomeLedgerEntry.status == "pending",
            IncomeLedgerEntry.destination_status == "failed",
        )
    )
    reversed_count = await session.scalar(
        select(func.count())
        .select_from(IncomeLedgerEntry)
        .where(IncomeLedgerEntry.destination_status == "reversed")
    )
    return {
        "received_by_currency": received_by_currency,
        "pending_events": int(pending_count or 0),
        "failed_events": int(failed_count or 0),
        "reversed_events": int(reversed_count or 0),
        "totals_are_not_converted": True,
    }
