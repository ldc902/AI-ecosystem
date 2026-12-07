import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app import main


def test_reveal_provider_api_key_decrypts_saved_credential(monkeypatch):
    provider = SimpleNamespace(api_key_encrypted="encrypted-token")
    session = SimpleNamespace(get=AsyncMock(return_value=provider))
    monkeypatch.setattr(main, "decrypt_secret", lambda ciphertext: "plain-token")

    result = asyncio.run(main.reveal_provider_api_key("provider-1", session))

    assert result == {"api_key": "plain-token"}
    session.get.assert_awaited_once_with(main.Provider, "provider-1")


def test_reveal_provider_api_key_returns_not_found_when_no_key():
    provider = SimpleNamespace(api_key_encrypted=None)
    session = SimpleNamespace(get=AsyncMock(return_value=provider))

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.reveal_provider_api_key("provider-1", session))

    assert error.value.status_code == 404
    assert error.value.detail == "No API key is saved for this provider."
