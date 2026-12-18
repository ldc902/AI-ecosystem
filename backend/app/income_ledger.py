"""Persistence helpers for authenticated inbound income events."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Mapping

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import IncomeLedgerEntry


async def record_verified_payout_event(
    session: AsyncSession,
    event: Mapping[str, Any],
) -> dict[str, Any]:
    """Persist an already signature-verified normalized event exactly once.

    The caller must commit the session. Duplicate provider event IDs return the
    existing row. Only destination-credited/settled events count as received cash.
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

    existing = await session.scalar(
        select(IncomeLedgerEntry).where(
            IncomeLedgerEntry.provider == provider,
            IncomeLedgerEntry.provider_event_id == event_id,
        )
    )
    if existing is not None:
        return {
            "entry_id": existing.id,
            "duplicate": True,
            "status": existing.status,
            "actual_income_verified": existing.actual_income_verified,
        }

    received = (
        event.get("actual_income_verified") is True
        and str(event.get("destination_status") or "").casefold() in {"credited", "settled"}
        and bool(str(event.get("destination_reference") or "").strip())
    )
    entry = IncomeLedgerEntry(
        provider=provider,
        provider_event_id=event_id,
        provider_transaction_id=transaction_id,
        event_type=event_type,
        amount=amount,
        currency=currency,
        status="received" if received else "pending",
        destination_reference=(
            str(event.get("destination_reference")).strip()[:200]
            if event.get("destination_reference") else None
        ),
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
        .where(IncomeLedgerEntry.status == "pending")
    )
    return {
        "received_by_currency": received_by_currency,
        "pending_events": int(pending_count or 0),
        "totals_are_not_converted": True,
    }
