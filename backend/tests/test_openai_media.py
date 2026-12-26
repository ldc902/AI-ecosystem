import asyncio
import base64
import json
from types import SimpleNamespace

import pytest

from app.openai_media import (
    DEFAULT_IMAGE_MODEL,
    edit_openai_image,
    generate_openai_images,
    supports_openai_image_generation,
)


PNG_BYTES = b"\x89PNG\r\n\x1a\nsmall-test-image"


def test_supports_only_a_configured_official_openai_provider():
    assert supports_openai_image_generation(SimpleNamespace(
        provider_type="openai",
        enabled=True,
        api_key="configured-key",
        api_base="https://api.openai.com/v1",
    ))
    assert supports_openai_image_generation(SimpleNamespace(
        provider_type="openai",
        enabled=True,
        api_key="configured-key",
        api_base=None,
    ))
    assert not supports_openai_image_generation(None)
    assert not supports_openai_image_generation(SimpleNamespace(
        provider_type="openai", enabled=True, api_key=None, api_base="https://api.openai.com/v1"
    ))
    assert not supports_openai_image_generation(SimpleNamespace(
        provider_type="openai", enabled=False, api_key="configured-key", api_base="https://api.openai.com/v1"
    ))
    assert not supports_openai_image_generation(SimpleNamespace(
        provider_type="openai", enabled=True, api_key="configured-key", api_base="https://images.example.com/v1"
    ))
    assert not supports_openai_image_generation(SimpleNamespace(
        provider_type="openai", enabled=True, api_key="configured-key", api_base="http://api.openai.com/v1"
    ))


def test_generate_openai_image_returns_validated_asset_and_uses_official_endpoint(monkeypatch):
    captured = {}
    payload = {"data": [{"b64_json": base64.b64encode(PNG_BYTES).decode("ascii"), "revised_prompt": "Refined scene"}]}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps(payload).encode("utf-8")

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None, json=None):
            captured.update({"method": method, "url": url, "headers": headers, "json": json})
            return FakeResponse()

    monkeypatch.setattr("app.openai_media.httpx.AsyncClient", FakeClient)
    assets = asyncio.run(generate_openai_images(
        "test-secret",
        "A clean geometric logo for a sustainable battery company.",
        size="1024x1024",
        quality="high",
        output_format="png",
        count=1,
        safety_identifier="a" * 64,
    ))

    assert captured["method"] == "POST"
    assert captured["url"] == "https://api.openai.com/v1/images/generations"
    assert captured["headers"]["Authorization"] == "Bearer test-secret"
    assert captured["json"]["model"] == DEFAULT_IMAGE_MODEL
    assert captured["json"]["prompt"].startswith("A clean geometric logo")
    assert captured["json"]["safety_identifier"] == "a" * 64
    assert len(assets) == 1
    assert assets[0]["data"] == PNG_BYTES
    assert assets[0]["mime_type"] == "image/png"
    assert assets[0]["size_bytes"] == len(PNG_BYTES)
    assert assets[0]["revised_prompt"] == "Refined scene"


@pytest.mark.parametrize("kwargs", [
    {"prompt": ""},
    {"prompt": "valid", "model": "gpt-image-1"},
    {"prompt": "valid", "size": "99999x99999"},
    {"prompt": "valid", "output_format": "svg"},
    {"prompt": "valid", "count": 3},
    {"prompt": "valid", "quality": "ultra"},
])
def test_invalid_generation_arguments_are_rejected_before_network(kwargs, monkeypatch):
    def network_must_not_run(*args, **options):
        raise AssertionError("The API must not be called for invalid arguments.")

    monkeypatch.setattr("app.openai_media.httpx.AsyncClient", network_must_not_run)
    prompt = kwargs.pop("prompt")
    with pytest.raises(ValueError):
        asyncio.run(generate_openai_images("key", prompt, **kwargs))


def test_api_error_redacts_credentials(monkeypatch):
    error_payload = {"error": {"message": "Invalid API key sk-abcdefghijklmnopqrstuvwxyz"}}

    class FakeResponse:
        status_code = 401
        headers = {"content-type": "application/json"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps(error_payload).encode("utf-8")

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr("app.openai_media.httpx.AsyncClient", FakeClient)
    with pytest.raises(RuntimeError) as error:
        asyncio.run(generate_openai_images("test-secret", "Create a simple image."))
    assert "sk-abcdefghijklmnopqrstuvwxyz" not in str(error.value)
    assert "[REDACTED]" in str(error.value)

def test_generate_animated_gif_uses_frame_parameters_and_stores_gif_binary(monkeypatch):
    captured = {}
    gif_bytes = b"GIF89a" + b"small-test-gif"
    payload = {"data": [{"b64_json": base64.b64encode(gif_bytes).decode("ascii")}]}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps(payload).encode("utf-8")

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None, json=None):
            captured.update({"method": method, "url": url, "json": json})
            return FakeResponse()

    monkeypatch.setattr("app.openai_media.httpx.AsyncClient", FakeClient)
    assets = asyncio.run(generate_openai_images(
        "test-secret",
        "A seamless six-step animated loop of a friendly robot waving.",
        model="gpt-image-2.6-flare",
        output_format="gif",
        frame_count=8,
        frame_duration_ms=120,
    ))

    assert captured["json"]["output_format"] == "gif"
    assert captured["json"]["frame_count"] == 8
    assert captured["json"]["frame_duration_ms"] == 120
    assert len(assets) == 1
    assert assets[0]["mime_type"] == "image/gif"
    assert assets[0]["name"].endswith(".gif")
    assert assets[0]["data"] == gif_bytes


def test_animated_gif_requires_supported_model_and_frame_bounds(monkeypatch):
    def network_must_not_run(*args, **options):
        raise AssertionError("The API must not be called for invalid GIF requests.")

    monkeypatch.setattr("app.openai_media.httpx.AsyncClient", network_must_not_run)
    with pytest.raises(ValueError, match="GPT Image 2.6"):
        asyncio.run(generate_openai_images(
            "key", "Create animation", model="gpt-image-2", output_format="gif"
        ))
    with pytest.raises(ValueError, match="2 and 16 frames"):
        asyncio.run(generate_openai_images(
            "key", "Create animation", model="gpt-image-2.6-flare",
            output_format="gif", frame_count=1,
        ))



def test_edit_openai_image_uses_official_multipart_endpoint_and_returns_a_derivative(monkeypatch):
    captured = {}
    payload = {
        "data": [{
            "b64_json": base64.b64encode(PNG_BYTES).decode("ascii"),
            "revised_prompt": "Keep the product shape; use a neutral background.",
        }]
    }

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps(payload).encode("utf-8")

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None, data=None, files=None):
            captured.update({"method": method, "url": url, "headers": headers, "data": data, "files": files})
            return FakeResponse()

    monkeypatch.setattr("app.openai_media.httpx.AsyncClient", FakeClient)
    assets = asyncio.run(edit_openai_image(
        "test-secret",
        "Replace the background with a clean studio backdrop; preserve the product.",
        PNG_BYTES,
        "../../original product.png",
        "image/png",
        size="1024x1024",
        quality="high",
        output_format="png",
        safety_identifier="b" * 64,
    ))
    assert captured["method"] == "POST"
    assert captured["url"] == "https://api.openai.com/v1/images/edits"
    assert captured["headers"]["Authorization"] == "Bearer test-secret"
    assert captured["data"]["model"] == DEFAULT_IMAGE_MODEL
    assert captured["data"]["n"] == 1
    filename, image_bytes, mime_type = captured["files"]["image"]
    assert filename == "original-product.png"
    assert image_bytes == PNG_BYTES
    assert mime_type == "image/png"
    assert len(assets) == 1
    assert assets[0]["data"] == PNG_BYTES
    assert assets[0]["mime_type"] == "image/png"
    assert assets[0]["revised_prompt"].startswith("Keep the product shape")


@pytest.mark.parametrize(("image", "mime_type", "output_format"), [
    (b"not-an-image", "image/png", "png"),
    (PNG_BYTES, "image/svg+xml", "png"),
    (PNG_BYTES, "image/png", "gif"),
    (PNG_BYTES, "image/png", "bmp"),
])
def test_edit_openai_image_rejects_unsupported_inputs_before_network(image, mime_type, output_format, monkeypatch):
    def network_must_not_run(*args, **kwargs):
        raise AssertionError("The API must not be called for invalid image-edit inputs.")
    monkeypatch.setattr("app.openai_media.httpx.AsyncClient", network_must_not_run)
    with pytest.raises(ValueError):
        asyncio.run(edit_openai_image("key", "Make the background white.", image, "source.png", mime_type, output_format=output_format))


def test_edit_openai_image_rejects_oversized_source_before_network(monkeypatch):
    def network_must_not_run(*args, **kwargs):
        raise AssertionError("The API must not be called for oversized source images.")
    monkeypatch.setattr("app.openai_media.httpx.AsyncClient", network_must_not_run)
    with pytest.raises(ValueError, match="24 MB"):
        asyncio.run(edit_openai_image("key", "Retouch this photo.", b"x" * (24_000_001), "source.png", "image/png"))
