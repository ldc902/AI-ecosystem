"""Canonical ISO 4217 currency-code validation for budget inputs."""
from __future__ import annotations

import pycountry


def normalize_currency_code(value: str) -> str:
    """Return an uppercase ISO 4217 code or reject unknown/non-ASCII values."""
    normalized = str(value or "").strip().upper()
    if len(normalized) != 3 or any(char < "A" or char > "Z" for char in normalized):
        raise ValueError("Currency must be a three-letter ASCII ISO 4217 currency code.")
    if pycountry.currencies.get(alpha_3=normalized) is None:
        raise ValueError(f"{normalized} is not a recognized ISO 4217 currency code.")
    return normalized
