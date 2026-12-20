# Normalized income payout webhook

The API exposes a server-to-server relay contract at:

    POST /api/v1/webhooks/income/{provider}

This endpoint is disabled until a webhook secret is configured. Prefer INCOME_WEBHOOK_SECRETS, a JSON object mapping each provider slug to its own cryptographically random secret of at least 32 characters. When this map is configured, only listed provider slugs are accepted and each is checked against its own key. The legacy INCOME_WEBHOOK_SECRET remains a backward-compatible shared-key fallback only when the provider map is empty. Keep all secrets out of source control. The relay signs the exact raw request body, provider slug, and a fresh delivery timestamp.

## Signature

Send the header:

    X-Income-Signature: t=<unix-seconds>,v1=<hex HMAC-SHA256>

The HMAC key is the secret selected for the provider slug in the path. The signed bytes are the UTF-8 decimal timestamp, a period, the lowercase provider slug, a period, and the exact raw HTTP body. The provider slug must match the path. Sign each delivery attempt with a new current timestamp. Requests outside the five-minute freshness window are rejected.

The webhook is exempt from the application's bearer-key middleware only because this HMAC signature is mandatory. All other API routes retain their existing authentication behavior. Requests must be application/json and are limited to 64 KiB.

Example provider-secret configuration (use generated secrets, not these labels as key values):

    INCOME_WEBHOOK_SECRETS={"stripe":"<random-secret-1>","bank_feed":"<random-secret-2>"}

## Normalized event body

    {
      "event_id": "evt_123",
      "transaction_id": "payout_123",
      "event_type": "payout.settled",
      "amount": "125.50",
      "currency": "USD",
      "occurred_at": "2026-12-20T08:59:00Z",
      "destination_status": "settled",
      "destination_reference": "bank-transfer-456"
    }

Amounts must be positive with at most six decimal places. Currency is a three-letter ISO-style code. occurred_at must include a timezone. Credited or settled events require a destination_reference. event_id is the source event identifier; transaction_id must identify one individual payout transfer, not an invoice or a batch containing unrelated receipts.

Only destination_status values credited or settled, together with a destination reference, enter the cash-received total. The source destination_status is preserved for every event: pending and processing events are counted as pending; failed and reversed notifications are counted separately as payment exceptions. Older ledger rows without a stored source status remain included in the pending count for compatibility. An exact retry with the same provider event ID is idempotent. Distinct provider event IDs that refer to the same settled transaction also cannot add its amount to the cash total again; conflicting amounts, currencies, or destinations are rejected with a conflict response.

A reversal notification is currently retained as a non-received event for review; it does not automatically reverse an earlier receipt or undo an invoice reconciliation. Do not use this relay as a complete chargeback/reversal accounting system until an owner-reviewed reversal workflow has been added.

## Provider adapter boundary

This endpoint accepts a normalized relay payload; it is not a direct Stripe, PayPal, or bank webhook implementation. A provider adapter must first verify the provider's own signature using that provider's official verification method, confirm that the event represents funds actually credited or settled to the owner's destination, normalize the event, and then sign the forwarded request with INCOME_WEBHOOK_SECRET. Do not forward a merely authorized, captured, initiated, or expected payment as a settled payout.

The code does not automatically reconcile a provider event to an invoice. Invoice allocation remains an explicit owner-reviewed action in the application.
