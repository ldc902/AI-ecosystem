from types import SimpleNamespace
import json

from app.data_policy import (
    MAX_SCAN_CHARACTERS,
    assess_provider_dispatch,
    is_loopback_provider,
    scan_outbound_values,
)


def provider(api_base="https://models.example/v1", provider_type="test"):
    return SimpleNamespace(provider_type=provider_type, api_base=api_base)


def test_scanner_detects_common_sensitive_patterns_without_returning_values():
    sensitive_values = (
        "Contact Alice at alice@example.com. "
        "SSN 078-05-1120; card 4111 1111 1111 1111; "
        "token sk-ABCDEFGHIJKLMNOPQRST."
    )
    report = scan_outbound_values([sensitive_values])
    assert report["complete"] is True
    assert report["finding_count"] >= 4
    assert {
        "email_address",
        "government_id_us_ssn",
        "payment_card",
        "api_credential",
    }.issubset(set(report["detected_categories"]))
    serialized = json.dumps(report)
    for raw_value in (
        "alice@example.com",
        "078-05-1120",
        "4111 1111 1111 1111",
        "sk-ABCDEFGHIJKLMNOPQRST",
    ):
        assert raw_value not in serialized


def test_scanner_does_not_flag_an_ordinary_date_as_a_phone_or_card():
    report = scan_outbound_values("The report was published on 2026-12-11.")
    assert report["finding_count"] == 0
    assert report["complete"] is True


def test_external_provider_requires_explicit_consent():
    report = assess_provider_dispatch(
        {
            "classification": "public",
            "allow_external_provider_sharing": False,
        },
        provider(),
        ["A routine public research question."],
        destination="model_provider",
    )
    assert report["decision"] == "blocked"
    assert report["reason_code"] == "external_sharing_consent_missing"


def test_confidential_data_can_be_shared_only_with_consent_and_clean_screen():
    report = assess_provider_dispatch(
        {
            "classification": "confidential",
            "allow_external_provider_sharing": True,
        },
        provider(),
        ["A routine confidential business question."],
        destination="model_provider",
    )
    assert report["decision"] == "allowed"
    assert report["reason_code"] == "external_sharing_allowed"
    assert report["screening"]["finding_count"] == 0


def test_sensitive_classification_blocks_external_dispatch_even_with_consent():
    report = assess_provider_dispatch(
        {
            "classification": "sensitive",
            "allow_external_provider_sharing": True,
        },
        provider(),
        ["No obvious pattern."],
        destination="model_provider",
    )
    assert report["decision"] == "blocked"
    assert report["reason_code"] == "sensitive_classification"


def test_detected_values_block_external_dispatch_even_with_consent_and_are_redacted():
    raw = "Customer email alice@example.com"
    report = assess_provider_dispatch(
        {
            "classification": "confidential",
            "allow_external_provider_sharing": True,
        },
        provider(),
        [raw],
        destination="model_provider",
    )
    assert report["decision"] == "blocked"
    assert report["reason_code"] == "sensitive_data_detected"
    assert "alice@example.com" not in json.dumps(report)


def test_loopback_endpoint_is_local_even_for_sensitive_content():
    local = provider("http://127.0.0.1:11434/v1", "custom_local")
    assert is_loopback_provider(local)
    report = assess_provider_dispatch(
        {
            "classification": "sensitive",
            "allow_external_provider_sharing": False,
        },
        local,
        ["alice@example.com"],
        destination="model_provider",
    )
    assert report["decision"] == "allowed"
    assert report["reason_code"] == "loopback_provider"
    assert report["screening"]["detected_categories"] == ["email_address"]


def test_ollama_name_does_not_make_a_remote_endpoint_local():
    remote_ollama = provider("https://ollama.company.example/v1", "ollama")
    assert not is_loopback_provider(remote_ollama)
    report = assess_provider_dispatch(
        {
            "classification": "public",
            "allow_external_provider_sharing": False,
        },
        remote_ollama,
        ["A public question."],
        destination="model_provider",
    )
    assert report["decision"] == "blocked"
    assert report["reason_code"] == "external_sharing_consent_missing"


def test_incomplete_scan_fails_closed_for_external_dispatch():
    oversized = "x" * (MAX_SCAN_CHARACTERS + 1)
    report = assess_provider_dispatch(
        {
            "classification": "public",
            "allow_external_provider_sharing": True,
        },
        provider(),
        [oversized],
        destination="model_provider",
    )
    assert report["decision"] == "blocked"
    assert report["reason_code"] == "screening_incomplete"
    assert report["screening"]["complete"] is False
