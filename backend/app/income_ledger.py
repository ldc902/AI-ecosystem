"""Persistence helpers for authenticated inbound income events."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Mapping

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import IncomeLedgerEntry


class IncomeLedgerEventConflict(ValueError):
    """A signed provider event conflicts with an already-recorded payout."""


async def record_verified_payout_event(
    session: AsyncSession,
    event: Mapping[str, Any],
) -> dict[str, Any]:
    """Persist a verified normalized event without counting a payout twice.

    Exact event retries and repeated settlement events for one provider
    transaction are idempotent. Conflicting event IDs or transaction amounts
    are rejected. The caller must commit the session.
    """
    if event.get("signature_verified") is not True:
        raise ValueError("Only signature-verified payout events can enter the ledger.")

    provider = str(event.get("provider") or "").strip()[:100]
    event_id = str(event.get("event_id") or "").strip()
    transaction_id = str(event.get("transaction_id") or "").strip()
    currency = str(event.get("currency") or "").strip().upper()
    event_type = str(event.get("event_type") or "").strip().casefold()
    amount = Decimal(str(event.get("amount")))
    occurred_at = datetime.fromisoformat(str(event.get("occurred_at")).replace("Z", "+00:00"))
    if not provider or not event_id or not transaction_id:
        raise ValueError("Provider, event ID, and transaction ID are required.")
    if len(currency) != 3 or not currency.isalpha() or not amount.is_finite() or amount <= 0:
        raise ValueError("A positive amount and three-letter currency are required.")
    if occurred_at.tzinfo is None:
        raise ValueError("Payout event timestamp must include a timezone.")

    destination_status = str(event.get("destination_status") or "pending").strip().casefold()
    if destination_status not in {"pending", "processing", "credited", "settled", "failed", "reversed"}:
        raise ValueError("Unsupported payout destination status.")
    destination_reference = str(event.get("destination_reference") or "").strip()
    if destination_status in {"credited", "settled"} and not destination_reference:
        raise ValueError("Credited payouts require a destination reference.")
    if destination_status in {"credited", "settled"} and event.get("actual_income_verified") is not True:
        raise ValueError("Credited or settled payout events must be verified before receipt.")
    received = destination_status in {"credited", "settled"} and event.get("actual_income_verified") is True
    if event.get("actual_income_verified") is True and not received:
        raise ValueError("Only credited or settled payout events can be verified as received.")

    occurred_at = occurred_at.astimezone(timezone.utc)

    existing = await session.scalar(
        select(IncomeLedgerEntry).where(
            IncomeLedgerEntry.provider == provider,
            IncomeLedgerEntry.provider_event_id == event_id,
        )
    )
    if existing is not None:
        same_event = (
            existing.provider_transaction_id == transaction_id
            and existing.event_type == event_type
            and Decimal(str(existing.amount)) == amount
            and existing.currency == currency
            and (existing.occurred_at.replace(tzinfo=timezone.utc) if existing.occurred_at.tzinfo is None else existing.occurred_at) == occurred_at
            and existing.actual_income_verified is received
            and (
                getattr(existing, "destination_status", None) is None
                or existing.destination_status == destination_status
            )
            and (
                not destination_reference
                or existing.destination_reference == destination_reference[:200]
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

    # Different provider event IDs can describe the same payout as its state
    # changes. Never count one settled transaction twice.
    if received:
        settled_transaction = await session.scalar(
            select(IncomeLedgerEntry).where(
                IncomeLedgerEntry.provider == provider,
                IncomeLedgerEntry.provider_transaction_id == transaction_id,
                IncomeLedgerEntry.status == "received",
                IncomeLedgerEntry.actual_income_verified.is_(True),
            )
        )
        if settled_transaction is not None:
            same_transaction = (
                Decimal(str(settled_transaction.amount)) == amount
                and settled_transaction.currency == currency
                and (
                    not event.get("destination_reference")
                    or settled_transaction.destination_reference
                    == str(event.get("destination_reference")).strip()[:200]
                )
            )
            if not same_transaction:
                raise IncomeLedgerEventConflict(
                    "A settled payout transaction was reported with conflicting amount, currency, or destination."
                )
            return {
                "entry_id": settled_transaction.id,
                "duplicate": True,
                "status": settled_transaction.status,
                "actual_income_verified": settled_transaction.actual_income_verified,
            }
    entry = IncomeLedgerEntry(
        provider=provider,
        provider_event_id=event_id,
        provider_transaction_id=transaction_id,
        event_type=event_type,
        amount=amount,
        currency=currency,
        status="received" if received else "pending",
        destination_reference=destination_reference[:200] if destination_reference else None,
        destination_status=destination_status,
        occurred_at=occurred_at,
        signature_verified=True,
        actual_income_verified=received,
    )
    session.add(entry)
    await session.flush()
    return {
        "entry_id": entry.id,
        "duplicate": False,
        "status": entry.status,
        "actual_income_verified": entry.actual_income_verified,
    }


async def get_income_ledger_summary(session: AsyncSession) -> dict[str, Any]:
    """Return received totals grouped by currency, plus pending event count."""
    rows = await session.execute(
        select(
            IncomeLedgerEntry.currency,
            func.sum(IncomeLedgerEntry.amount),
        )
        .where(IncomeLedgerEntry.actual_income_verified.is_(True))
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
        .where(
            IncomeLedgerEntry.status == "pending",
            IncomeLedgerEntry.destination_status == "reversed",
        )
    )
    return {
        "received_by_currency": received_by_currency,
        "pending_events": int(pending_count or 0),
        "failed_events": int(failed_count or 0),
        "reversed_events": int(reversed_count or 0),
        "totals_are_not_converted": True,
    }
