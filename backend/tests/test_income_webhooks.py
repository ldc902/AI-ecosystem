import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import hmac
import json

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import main
from app.income_webhooks import verify_income_webhook_signature
from app.schemas import IncomeWebhookEventIn
from app.config import Settings


SECRET = "test-income-webhook-secret-with-at-least-32-characters"
NOW = datetime(2026, 12, 20, 9, 0, 0, tzinfo=timezone.utc)


def _signature(provider: str, body: bytes, timestamp: int) -> str:
    message = str(timestamp).encode("ascii") + b"." + provider.encode("ascii") + b"." + body
    digest = hmac.new(SECRET.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def _request(body: bytes, signature: str) -> Request:
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"x-income-signature", signature.encode("ascii")),
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/v1/webhooks/income/stripe",
        "raw_path": b"/api/v1/webhooks/income/stripe",
        "query_string": b"",
        "headers": headers,
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


def _event(**changes):
    payload = {
        "event_id": "evt_123",
        "transaction_id": "payout_123",
        "event_type": "payout.settled",
        "amount": "125.50",
        "currency": "usd",
        "occurred_at": "2026-12-20T08:59:00Z",
        "destination_status": "settled",
        "destination_reference": "bank-transfer-456",
    }
    payload.update(changes)
    return payload


def test_income_webhook_signature_is_provider_bound_and_time_limited():
    body = b'{"event_id":"evt_123"}'
    timestamp = int(NOW.timestamp())
    signature = _signature("stripe", body, timestamp)

    assert verify_income_webhook_signature(
        "stripe", body, signature, SECRET, now=NOW
    )
    assert not verify_income_webhook_signature(
        "paypal", body, signature, SECRET, now=NOW
    )
    assert not verify_income_webhook_signature(
        "stripe", body + b" ", signature, SECRET, now=NOW
    )
    assert not verify_income_webhook_signature(
        "stripe", body, signature, SECRET,
        now=datetime.fromtimestamp(timestamp + 301, timezone.utc),
    )


def test_income_webhook_schema_normalizes_currency_and_rejects_unverified_settlement():
    parsed = IncomeWebhookEventIn.model_validate(_event())
    assert parsed.currency == "USD"
    assert parsed.amount == Decimal("125.50")

    with pytest.raises(ValueError):
        IncomeWebhookEventIn.model_validate(_event(destination_reference=None))


def test_ingest_income_webhook_records_only_signed_normalized_events(monkeypatch):
    payload = _event()
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    timestamp = int(NOW.timestamp())
    request = _request(body, _signature("stripe", body, timestamp))
    captured = {}

    class FakeSession:
        committed = False

        async def commit(self):
            self.committed = True

    async def record_event(session, event):
        captured.update(event)
        return {
            "entry_id": "ledger-entry-1",
            "duplicate": False,
            "status": "received",
            "actual_income_verified": True,
        }

    session = FakeSession()
    monkeypatch.setattr(main.settings, "income_webhook_secret", SECRET)
    monkeypatch.setattr(main, "record_verified_payout_event", record_event)
    monkeypatch.setattr(
        main,
        "verify_income_webhook_signature",
        lambda provider, raw_body, signature, secret: verify_income_webhook_signature(
            provider, raw_body, signature, secret, now=NOW
        ),
    )

    result = asyncio.run(main.ingest_income_webhook("stripe", request, session))

    assert result["accepted"] is True
    assert result["ledger_entry_id"] == "ledger-entry-1"
    assert result["actual_income_verified"] is True
    assert captured["provider"] == "stripe"
    assert captured["signature_verified"] is True
    assert captured["actual_income_verified"] is True
    assert captured["currency"] == "USD"
    assert session.committed is True


def test_ingest_income_webhook_rejects_invalid_signature_without_recording(monkeypatch):
    body = json.dumps(_event(), separators=(",", ":")).encode("utf-8")
    request = _request(body, "t=1797757200,v1=" + ("0" * 64))

    class FakeSession:
        committed = False

        async def commit(self):
            self.committed = True

    session = FakeSession()
    monkeypatch.setattr(main.settings, "income_webhook_secret", SECRET)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.ingest_income_webhook("stripe", request, session))

    assert error.value.status_code == 401
    assert session.committed is False


def test_ingest_income_webhook_is_disabled_without_secret(monkeypatch):
    request = _request(b"{}", "t=1,v1=" + ("0" * 64))

    class FakeSession:
        async def commit(self):
            raise AssertionError("A disabled webhook must not commit.")

    monkeypatch.setattr(main.settings, "income_webhook_secret", None)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.ingest_income_webhook("stripe", request, FakeSession()))
    assert error.value.status_code == 503



def test_provider_specific_webhook_secrets_are_isolated():
    settings = Settings(
        _env_file=None,
        income_webhook_secret="legacy-shared-secret-that-is-at-least-32-characters",
        income_webhook_secrets={
            "stripe": SECRET,
            "bank_feed": "bank-feed-secret-that-is-also-at-least-32-characters",
        },
    )
    assert settings.income_webhook_secret_for("stripe") == SECRET
    assert settings.income_webhook_secret_for("bank_feed") == (
        "bank-feed-secret-that-is-also-at-least-32-characters"
    )
    assert settings.income_webhook_secret_for("paypal") is None


def test_legacy_shared_webhook_secret_remains_a_fallback():
    settings = Settings(
        _env_file=None,
        income_webhook_secret=SECRET,
        income_webhook_secrets={},
    )
    assert settings.income_webhook_secret_for("stripe") == SECRET


@pytest.mark.parametrize(
    "provider_map",
    [
        {"Stripe": SECRET},
        {"bad/provider": SECRET},
        {"stripe": "too-short"},
    ],
)
def test_provider_specific_webhook_secrets_reject_invalid_configuration(provider_map):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(_env_file=None, income_webhook_secrets=provider_map)


def test_configured_provider_map_blocks_unlisted_webhook_provider(monkeypatch):
    request = _request(b"{}", "t=1,v1=" + ("0" * 64))

    class FakeSession:
        async def commit(self):
            raise AssertionError("An unconfigured provider must not commit.")

    monkeypatch.setattr(main.settings, "income_webhook_secret", SECRET)
    monkeypatch.setattr(main.settings, "income_webhook_secrets", {"stripe": SECRET})
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.ingest_income_webhook("paypal", request, FakeSession()))
    assert error.value.status_code == 404



def test_ingest_reversal_webhook_is_not_reported_as_current_received_income(monkeypatch):
    payload = _event(
        event_id="evt_reversal_123",
        event_type="payout.reversed",
        destination_status="reversed",
    )
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    timestamp = int(NOW.timestamp())
    request = _request(body, _signature("stripe", body, timestamp))
    captured = {}

    class FakeSession:
        committed = False

        async def commit(self):
            self.committed = True

    async def record_event(session, event):
        captured.update(event)
        return {
            "entry_id": "ledger-reversal-1",
            "duplicate": False,
            "status": "reversed",
            "actual_income_verified": False,
            "transaction_reversed": True,
        }

    session = FakeSession()
    monkeypatch.setattr(main.settings, "income_webhook_secret", SECRET)
    monkeypatch.setattr(main, "record_verified_payout_event", record_event)
    monkeypatch.setattr(
        main,
        "verify_income_webhook_signature",
        lambda provider, raw_body, signature, secret: verify_income_webhook_signature(
            provider, raw_body, signature, secret, now=NOW
        ),
    )

    result = asyncio.run(main.ingest_income_webhook("stripe", request, session))

    assert result["accepted"] is True
    assert result["ledger_status"] == "reversed"
    assert result["actual_income_verified"] is False
    assert captured["destination_status"] == "reversed"
    assert captured["actual_income_verified"] is False
    assert session.committed is True
