"""MB Visa Debit payout destination profile and eligibility checks.

This module describes a recipient destination only. It does not collect PAN/CVV,
initiate Visa Direct transactions, or assert issuer/provider eligibility.
"""
from __future__ import annotations

import re
from typing import Any, Mapping


_ALLOWED_FORM_FACTORS = {"physical", "virtual"}
_ALLOWED_ELIGIBILITY = {"unverified", "eligible", "ineligible"}
_LAST_FOUR = re.compile(r"^\d{4}$")


def build_mb_visa_debit_destination(
    *,
    card_form_factor: str,
    issuer_country: str = "VN",
    bank_code: str = "MB",
    network: str = "VISA",
    funding_type: str = "debit",
    last_four: str | None = None,
    provider_token_reference: str | None = None,
    issuer_eligibility: str = "unverified",
) -> dict[str, Any]:
    """Build a safe destination profile without retaining sensitive card data."""
    form_factor = str(card_form_factor).strip().casefold()
    country = str(issuer_country).strip().upper()
    bank = str(bank_code).strip().upper()
    card_network = str(network).strip().upper()
    card_funding = str(funding_type).strip().casefold()
    eligibility = str(issuer_eligibility).strip().casefold()

    if form_factor not in _ALLOWED_FORM_FACTORS:
        raise ValueError("card_form_factor must be physical or virtual.")
    if country != "VN" or bank != "MB":
        raise ValueError("This destination profile is reserved for MB-issued cards in Vietnam.")
    if card_network != "VISA" or card_funding != "debit":
        raise ValueError("The destination must be an MB Visa Debit card.")
    if eligibility not in _ALLOWED_ELIGIBILITY:
        raise ValueError("issuer_eligibility must be unverified, eligible, or ineligible.")
    if last_four is not None and not _LAST_FOUR.fullmatch(str(last_four)):
        raise ValueError("last_four must contain exactly four digits.")
    if provider_token_reference is not None:
        token = str(provider_token_reference).strip()
        if not token or len(token) > 200 or any(ord(char) < 32 for char in token):
            raise ValueError("provider_token_reference must be a non-empty opaque reference.")
    else:
        token = None

    return {
        "destination_id": f"mb_visa_debit_{form_factor}",
        "bank_code": "MB",
        "issuer_country": "VN",
        "network": "VISA",
        "funding_type": "debit",
        "card_form_factor": form_factor,
        "last_four": str(last_four) if last_four is not None else None,
        "provider_token_reference": token,
        "issuer_eligibility": eligibility,
        "payout_rail": "visa_direct_card",
        "payout_enabled": eligibility == "eligible" and token is not None,
        "requires_provider_eligibility_check": True,
        "requires_issuer_confirmation": eligibility == "unverified",
        "stores_primary_account_number": False,
        "stores_security_code": False,
        "initiates_transfers": False,
    }


def build_mb_visa_debit_destinations(**shared: Any) -> list[dict[str, Any]]:
    """Build profiles for both the physical and virtual cards without card secrets."""
    return [
        build_mb_visa_debit_destination(card_form_factor=form_factor, **shared)
        for form_factor in ("physical", "virtual")
    ]


def evaluate_mb_visa_payout_route(
    destination: Mapping[str, Any],
    *,
    provider_supports_visa_direct_card: bool,
    provider_supports_vietnam: bool,
    provider_supports_form_factor: bool,
) -> dict[str, Any]:
    """Fail closed unless provider, country, card form factor, and issuer are eligible."""
    reasons: list[str] = []
    if destination.get("bank_code") != "MB" or destination.get("issuer_country") != "VN":
        reasons.append("destination_is_not_mb_vietnam")
    if destination.get("network") != "VISA" or destination.get("funding_type") != "debit":
        reasons.append("destination_is_not_visa_debit")
    if destination.get("issuer_eligibility") != "eligible":
        reasons.append("issuer_eligibility_not_confirmed")
    if not destination.get("provider_token_reference"):
        reasons.append("provider_token_reference_missing")
    if not provider_supports_visa_direct_card:
        reasons.append("provider_visa_direct_card_support_unconfirmed")
    if not provider_supports_vietnam:
        reasons.append("provider_vietnam_payout_support_unconfirmed")
    if not provider_supports_form_factor:
        reasons.append("provider_card_form_factor_support_unconfirmed")

    return {
        "route": "visa_direct_card",
        "eligible": not reasons,
        "reasons": reasons,
        "transfer_authorized": False,
        "requires_user_approval_for_external_actions": True,
    }
