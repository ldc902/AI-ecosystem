"""Timestamped HMAC verification for normalized payout webhook relays."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import re

MAX_INCOME_WEBHOOK_BODY_BYTES = 64 * 1024
SIGNATURE_PATTERN = re.compile(r"^t=(\d{1,12}),v1=([0-9a-fA-F]{64})$")
PROVIDER_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,49}$")


def verify_income_webhook_signature(
    provider: str,
    raw_body: bytes,
    signature: str,
    secret: str | None,
    *,
    now: datetime | None = None,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify a provider-bound HMAC-SHA256 signature and its freshness window.

    The signed message is: timestamp + "." + provider slug + "." + raw body.
    The header format is: t=<unix-seconds>,v1=<lowercase-hex-digest>.
    """
    if not secret or len(secret) < 32 or not PROVIDER_PATTERN.fullmatch(provider):
        return False
    match = SIGNATURE_PATTERN.fullmatch((signature or "").strip())
    if match is None or tolerance_seconds < 0:
        return False

    try:
        timestamp = int(match.group(1))
    except ValueError:
        return False
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        return False
    if timestamp <= 0 or abs(current.timestamp() - timestamp) > tolerance_seconds:
        return False

    signed_message = str(timestamp).encode("ascii") + b"." + provider.encode("ascii") + b"." + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed_message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, match.group(2).lower())
