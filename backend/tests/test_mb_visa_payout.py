import pytest

from app.mb_visa_payout import (
    build_mb_visa_debit_destination,
    build_mb_visa_debit_destinations,
    evaluate_mb_visa_payout_route,
)


@pytest.mark.parametrize("form_factor", ["physical", "virtual"])
def test_builds_mb_visa_debit_destination_without_sensitive_card_data(form_factor):
    result = build_mb_visa_debit_destination(card_form_factor=form_factor, last_four="1234")
    assert result["bank_code"] == "MB"
    assert result["issuer_country"] == "VN"
    assert result["network"] == "VISA"
    assert result["funding_type"] == "debit"
    assert result["card_form_factor"] == form_factor
    assert result["last_four"] == "1234"
    assert result["payout_enabled"] is False
    assert result["requires_issuer_confirmation"] is True
    assert result["stores_primary_account_number"] is False
    assert result["stores_security_code"] is False
    assert result["initiates_transfers"] is False


def test_route_requires_provider_and_issuer_eligibility():
    destination = build_mb_visa_debit_destination(
        card_form_factor="physical",
        provider_token_reference="vault-token-ref",
        issuer_eligibility="eligible",
    )
    result = evaluate_mb_visa_payout_route(
        destination,
        provider_supports_visa_direct_card=True,
        provider_supports_vietnam=True,
        provider_supports_form_factor=True,
    )
    assert result["eligible"] is True
    assert result["transfer_authorized"] is False


def test_route_fails_closed_when_provider_does_not_support_virtual_cards():
    destination = build_mb_visa_debit_destination(
        card_form_factor="virtual",
        provider_token_reference="vault-token-ref",
        issuer_eligibility="eligible",
    )
    result = evaluate_mb_visa_payout_route(
        destination,
        provider_supports_visa_direct_card=True,
        provider_supports_vietnam=True,
        provider_supports_form_factor=False,
    )
    assert result["eligible"] is False
    assert "provider_card_form_factor_support_unconfirmed" in result["reasons"]


def test_route_fails_closed_until_issuer_eligibility_is_confirmed():
    destination = build_mb_visa_debit_destination(
        card_form_factor="physical",
        provider_token_reference="vault-token-ref",
    )
    result = evaluate_mb_visa_payout_route(
        destination,
        provider_supports_visa_direct_card=True,
        provider_supports_vietnam=True,
        provider_supports_form_factor=True,
    )
    assert result["eligible"] is False
    assert "issuer_eligibility_not_confirmed" in result["reasons"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"card_form_factor": "unknown"},
        {"card_form_factor": "physical", "network": "MASTERCARD"},
        {"card_form_factor": "physical", "funding_type": "credit"},
        {"card_form_factor": "physical", "issuer_country": "US"},
        {"card_form_factor": "physical", "last_four": "12AB"},
        {"card_form_factor": "physical", "issuer_eligibility": "maybe"},
    ],
)
def test_rejects_invalid_destination_profiles(kwargs):
    with pytest.raises(ValueError):
        build_mb_visa_debit_destination(**kwargs)



def test_builds_both_mb_visa_debit_card_destinations():
    destinations = build_mb_visa_debit_destinations()
    assert [item["card_form_factor"] for item in destinations] == ["physical", "virtual"]
    assert all(item["issuer_eligibility"] == "unverified" for item in destinations)
    assert all(item["payout_enabled"] is False for item in destinations)
