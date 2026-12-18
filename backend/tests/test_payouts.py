import hashlib
import hmac
import json

import pytest

from app.payouts import (
    normalize_signed_payout_webhook,
    verify_hmac_sha256_signature,
)


def _signed_payload(**overrides):
    payload = {
        "event_id": "evt_12345",
        "event_type": "payout.paid",
        "transaction_id": "txn_98765",
        "amount": "125.50",
        "currency": "USD",
        "occurred_at": "2026-12-18T12:30:00Z",
        "destination_reference": "acct_ref_123",
    }
    payload.update(overrides)
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    secret = "test-webhook-secret"
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return body, signature, secret


def test_signed_payout_webhook_verifies_and_normalizes_receipt():
    body, signature, secret = _signed_payload()
    assert verify_hmac_sha256_signature(body, signature, secret) is True

    result = normalize_signed_payout_webhook(
        body, signature, secret, provider_name="Example Payments"
    )
    assert result["provider"] == "Example Payments"
    assert result["event_id"] == "evt_12345"
    assert result["transaction_id"] == "txn_98765"
    assert result["amount"] == "125.50"
    assert result["currency"] == "USD"
    assert result["signature_verified"] is True
    assert result["cash_received"] is True
    assert result["idempotency_key"] == "example payments:evt_12345"
    assert result["external_transfer_authorized"] is False


def test_signed_payout_webhook_rejects_tampering_and_wrong_secret():
    body, signature, secret = _signed_payload()
    with pytest.raises(ValueError, match="signature verification failed"):
        normalize_signed_payout_webhook(
            body + b" ", signature, secret, provider_name="Example Payments"
        )
    with pytest.raises(ValueError, match="signature verification failed"):
        normalize_signed_payout_webhook(
            body, signature, "wrong-secret", provider_name="Example Payments"
        )


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"event_type": "payout.pending"}, "not a completed payment or payout"),
        ({"amount": "0"}, "positive"),
        ({"amount": "NaN"}, "positive"),
        ({"currency": "US"}, "three-letter currency"),
        ({"event_id": ""}, "event_id is required"),
        ({"transaction_id": ""}, "transaction_id is required"),
        ({"occurred_at": "2026-12-18T12:30:00"}, "include a timezone"),
    ],
)
def test_signed_payout_webhook_rejects_incomplete_or_unsettled_events(overrides, message):
    body, signature, secret = _signed_payload(**overrides)
    with pytest.raises(ValueError, match=message):
        normalize_signed_payout_webhook(
            body, signature, secret, provider_name="Example Payments"
        )


def test_signed_payout_webhook_rejects_invalid_signature_format_and_oversized_body():
    assert verify_hmac_sha256_signature(b"{}", "invalid", "secret") is False
    assert verify_hmac_sha256_signature(b"x" * 1_000_001, "sha256=" + "0" * 64, "secret") is False
