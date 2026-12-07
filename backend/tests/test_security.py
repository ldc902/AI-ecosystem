from cryptography.fernet import Fernet
from app import security

def test_secret_encryption_round_trip(monkeypatch):
    monkeypatch.setattr(security.settings, "encryption_key", Fernet.generate_key().decode("utf-8"))
    encrypted = security.encrypt_secret("test-provider-token")
    assert encrypted != "test-provider-token"
    assert security.decrypt_secret(encrypted) == "test-provider-token"

def test_constant_time_token_comparison():
    assert security.constant_time_equal("same-token", "same-token")
    assert not security.constant_time_equal("same-token", "different-token")
