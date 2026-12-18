"""Signed inbound payout event validation and normalization.

Provider adapters must verify each provider's documented webhook signature before
an event can enter the income ledger. This module provides a small HMAC-SHA256
verification contract for adapters that can expose the raw request body and secret.
It never initiates transfers or stores bank credentials.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping


_ALLOWED_EVENT_TYPES = {"payment.received", "payout.paid", "transfer.completed"}
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")
_EVENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_:.\\-]{1,200}$")


def verify_hmac_sha256_signature(
    raw_body: bytes,
    signature: str,
    secret: str,
) -> bool:
    """Verify a raw-body HMAC-SHA256 signature in 'sha256=<hex>' format."""
    if not isinstance(raw_body, bytes) or len(raw_body) > 1_000_000:
        return False
    if not isinstance(signature, str) or not isinstance(secret, str) or not secret:
        return False
    scheme, separator, supplied = signature.partition("=")
    if separator != "=" or scheme.casefold() != "sha256" or not re.fullmatch(r"[0-9a-fA-F]{64}", supplied):
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied.lower())


def normalize_signed_payout_webhook(
    raw_body: bytes,
    signature: str,
    secret: str,
    *,
    provider_name: str,
) -> dict[str, Any]:
    """Verify and normalize a completed inbound payment or payout event.

    Provider-specific adapters must map only authenticated provider payloads to
    this contract. Event and transaction IDs are retained for durable idempotency.
    """
    if not verify_hmac_sha256_signature(raw_body, signature, secret):
        raise ValueError("Payout webhook signature verification failed.")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Payout webhook body must contain valid JSON.") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("Payout webhook payload must be an object.")

    event_id = str(payload.get("event_id") or "").strip()
    transaction_id = str(payload.get("transaction_id") or "").strip()
    event_type = str(payload.get("event_type") or "").strip().casefold()
    currency = str(payload.get("currency") or "").strip().upper()
    provider = str(provider_name or "").strip()[:100]
    if not _EVENT_ID_PATTERN.fullmatch(event_id):
        raise ValueError("A valid provider event_id is required for idempotency.")
    if not _EVENT_ID_PATTERN.fullmatch(transaction_id):
        raise ValueError("A valid provider transaction_id is required.")
    if event_type not in _ALLOWED_EVENT_TYPES:
        raise ValueError("Webhook event is not a completed payment or payout.")
    if not _CURRENCY_PATTERN.fullmatch(currency):
        raise ValueError("A valid ISO-style three-letter currency code is required.")
    if not provider:
        raise ValueError("A provider name is required.")

    try:
        amount = Decimal(str(payload.get("amount")))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Payout amount must be a positive decimal value.") from exc
    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -6:
        raise ValueError("Payout amount must be positive, finite, and have at most six decimals.")

    occurred_at_raw = str(payload.get("occurred_at") or "").strip()
    try:
        occurred_at = datetime.fromisoformat(occurred_at_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("occurred_at must be an ISO-8601 timestamp.") from exc
    if occurred_at.tzinfo is None:
        raise ValueError("occurred_at must include a timezone.")

    destination_reference = str(payload.get("destination_reference") or "").strip()
    if len(destination_reference) > 200:
        raise ValueError("destination_reference is too long.")
    destination_status = str(payload.get("destination_status") or "").strip().casefold()
    cash_received = destination_status in {"credited", "settled"} and bool(destination_reference)

    return {
        "provider": provider,
        "event_id": event_id,
        "event_type": event_type,
        "transaction_id": transaction_id,
        "amount": format(amount, "f"),
        "currency": currency,
        "occurred_at": occurred_at.isoformat(),
        "destination_reference": destination_reference or None,
        "destination_status": destination_status or "unknown",
        "signature_verified": True,
        "provider_reported_paid": True,
        "cash_received": cash_received,
        "actual_income_verified": cash_received,
        "requires_destination_reconciliation": not cash_received,
        "idempotency_key": f"{provider.casefold()}:{event_id}",
        "external_transfer_authorized": False,
    }
