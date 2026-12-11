"""Bounded outbound data screening and per-run provider-sharing policy.

This scanner is a conservative signal, not comprehensive DLP. It reports
categories and counts only; it never returns matched values, excerpts, offsets,
or value-derived identifiers.
"""
from __future__ import annotations

import ipaddress
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from urllib.parse import urlsplit


MAX_SCAN_CHARACTERS = 2_000_000
MAX_SCAN_DEPTH = 16

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email_address", re.compile(
        r"(?i)(?<![A-Z0-9._%+-])[A-Z0-9._%+-]{1,64}@[A-Z0-9.-]+\.[A-Z]{2,24}(?![A-Z0-9-])"
    )),
    ("government_id_us_ssn", re.compile(
        r"(?<!\d)(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?!\d)"
    )),
    ("payment_card", re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")),
    ("phone_number", re.compile(
        r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.-]\d{3,4}[\s.-]\d{3,4}(?!\w)"
    )),
    ("private_key", re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
    )),
    ("api_credential", re.compile(
        r"(?i)\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|"
        r"xox[baprs]-[A-Za-z0-9-]{16,}|AKIA[0-9A-Z]{16})\b"
    )),
    ("bearer_token", re.compile(
        r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{20,}={0,2}"
    )),
    ("credential_assignment", re.compile(
        r"(?i)\b(?:password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token|"
        r"client[_-]?secret|private[_-]?key)\s*[:=]\s*['\"]?[^\s,'\";]{8,}"
    )),
)


def _luhn_valid(candidate: str) -> bool:
    digits = [int(char) for char in candidate if char.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    parity = len(digits) % 2
    for index, digit in enumerate(digits):
        if index % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _text_fragments(values: object):
    """Yield bounded text leaves without stringifying arbitrary objects."""
    stack: list[tuple[object, int]] = [(values, 0)]
    seen: set[int] = set()
    while stack:
        value, depth = stack.pop()
        if depth > MAX_SCAN_DEPTH or value is None:
            continue
        if isinstance(value, str):
            yield value
            continue
        if isinstance(value, (bytes, bytearray, memoryview)):
            # Binary data is not decoded or persisted; the scanner cannot
            # establish that binary attachments are safe to transmit.
            yield "\0" * (MAX_SCAN_CHARACTERS + 1)
            continue
        if isinstance(value, Mapping):
            identity = id(value)
            if identity in seen:
                continue
            seen.add(identity)
            stack.extend((item, depth + 1) for item in value.values())
            continue
        if isinstance(value, (list, tuple, set, frozenset)):
            identity = id(value)
            if identity in seen:
                continue
            seen.add(identity)
            stack.extend((item, depth + 1) for item in value)
            continue
        if is_dataclass(value) and not isinstance(value, type):
            stack.extend(
                (getattr(value, item.name), depth + 1)
                for item in fields(value)
            )


def scan_outbound_values(values: object) -> dict:
    """Return a redacted category/count report for a bounded scan."""
    counts: Counter[str] = Counter()
    scanned_characters = 0
    scanned_fields = 0
    complete = True

    for fragment in _text_fragments(values):
        remaining = MAX_SCAN_CHARACTERS - scanned_characters
        if remaining <= 0:
            complete = False
            break
        text = fragment[:remaining]
        if len(text) < len(fragment):
            complete = False
        scanned_fields += 1
        scanned_characters += len(text)

        for category, pattern in _PATTERNS:
            matches = pattern.findall(text)
            if category == "payment_card":
                counts[category] += sum(1 for item in matches if _luhn_valid(item))
            elif category == "phone_number":
                counts[category] += sum(
                    1 for item in matches
                    if 7 <= sum(char.isdigit() for char in item) <= 12
                )
            else:
                counts[category] += len(matches)

    findings = [
        {"category": category, "count": count}
        for category, count in sorted(counts.items())
        if count
    ]
    return {
        "version": 1,
        "complete": complete,
        "scanned_fields": scanned_fields,
        "scanned_characters": scanned_characters,
        "finding_count": sum(item["count"] for item in findings),
        "detected_categories": [item["category"] for item in findings],
        "findings": findings,
    }


def is_loopback_provider(provider: object) -> bool:
    """Return true only for an explicit HTTP(S) loopback endpoint."""
    api_base = getattr(provider, "api_base", None)
    if not isinstance(api_base, str) or not api_base.strip():
        return False
    try:
        parsed = urlsplit(api_base.strip())
        hostname = (parsed.hostname or "").rstrip(".").lower()
        if parsed.scheme not in {"http", "https"} or not hostname:
            return False
        if hostname == "localhost" or hostname.endswith(".localhost"):
            return True
        return ipaddress.ip_address(hostname).is_loopback
    except (ValueError, TypeError):
        return False


def assess_provider_dispatch(
    data_policy: Mapping[str, object] | object,
    provider: object | None,
    outbound_values: object,
    *,
    destination: str,
) -> dict:
    """Evaluate one provider dispatch without exposing detected source values."""
    if provider is None:
        return {
            "version": 1,
            "destination": destination,
            "provider_type": None,
            "local_provider": False,
            "classification": getattr(data_policy, "classification", "public"),
            "external_sharing_consent": bool(
                getattr(data_policy, "allow_external_provider_sharing", False)
            ),
            "decision": "not_checked",
            "reason_code": "provider_not_configured",
            "screening": scan_outbound_values(outbound_values),
        }

    if isinstance(data_policy, Mapping):
        classification = str(data_policy.get("classification") or "sensitive").lower()
        consent = data_policy.get("allow_external_provider_sharing") is True
    else:
        classification = str(getattr(data_policy, "classification", "sensitive")).lower()
        consent = getattr(data_policy, "allow_external_provider_sharing", False) is True

    if classification not in {"public", "confidential", "sensitive"}:
        classification = "sensitive"
    screening = scan_outbound_values(outbound_values)
    local = is_loopback_provider(provider)
    provider_type = str(getattr(provider, "provider_type", "") or "")[:80] or None

    reason_code = "external_sharing_allowed"
    decision = "allowed"
    if local:
        reason_code = "loopback_provider"
    elif classification == "sensitive":
        decision, reason_code = "blocked", "sensitive_classification"
    elif not consent:
        decision, reason_code = "blocked", "external_sharing_consent_missing"
    elif not screening["complete"]:
        decision, reason_code = "blocked", "screening_incomplete"
    elif screening["finding_count"]:
        decision, reason_code = "blocked", "sensitive_data_detected"

    return {
        "version": 1,
        "destination": destination,
        "provider_type": provider_type,
        "local_provider": local,
        "classification": classification,
        "external_sharing_consent": consent,
        "decision": decision,
        "reason_code": reason_code,
        "screening": screening,
    }


class ProviderDataPolicyBlocked(ValueError):
    """Raised before dispatch when a provider-sharing policy denies the payload."""

    MESSAGES = {
        "sensitive_classification": (
            "External provider dispatch is blocked for sensitive runs. "
            "Use a model provider configured on a loopback address."
        ),
        "external_sharing_consent_missing": (
            "External provider dispatch is blocked because per-run provider-sharing consent was not granted."
        ),
        "screening_incomplete": (
            "External provider dispatch is blocked because the outbound privacy scan was incomplete."
        ),
        "sensitive_data_detected": (
            "External provider dispatch is blocked because the outbound payload contains data flagged by the privacy scanner."
        ),
    }

    def __init__(self, report: dict):
        self.report = report
        reason = str(report.get("reason_code") or "external_dispatch_blocked")
        super().__init__(self.MESSAGES.get(
            reason,
            "External provider dispatch is blocked by the run's data-sharing policy.",
        ))
