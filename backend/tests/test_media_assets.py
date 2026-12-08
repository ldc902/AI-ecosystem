import asyncio
import base64
import io

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main, mcp_registry
from app.media_assets import (
    MAX_MEDIA_ASSET_BYTES,
    MAX_MEDIA_ASSETS_PER_CALL,
    extract_mcp_media_assets,
    download_mcp_media_assets,
)
from app.models import Base, WorkspaceAsset


def _encoded(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def test_extracts_image_video_and_audio_content_blocks():
    result, assets = extract_mcp_media_assets({
        "content": [
            {
                "type": "image",
                "mimeType": "image/png",
                "data": _encoded(b"png-bytes"),
                "name": "../generated image.png",
            },
            {
                "type": "video",
                "mimeType": "video/mp4",
                "data": _encoded(b"video-bytes"),
                "filename": "preview.mp4",
            },
            {
                "type": "audio",
                "mimeType": "audio/mpeg",
                "data": _encoded(b"audio-bytes"),
            },
            {"type": "text", "text": "The assets were generated."},
        ],
        "isError": False,
    })

    assert [asset["mime_type"] for asset in assets] == [
        "image/png",
        "video/mp4",
        "audio/mpeg",
    ]
    assert [asset["data"] for asset in assets] == [
        b"png-bytes",
        b"video-bytes",
        b"audio-bytes",
    ]
    assert assets[0]["name"] == "generated-image.png"
    assert all("data" not in block for block in result["content"][:3])
    assert result["content"][3]["text"] == "The assets were generated."


def test_extracts_embedded_resource_binary_content():
    result, assets = extract_mcp_media_assets({
        "content": [{
            "type": "resource",
            "resource": {
                "mimeType": "image/webp",
                "blob": _encoded(b"webp-data"),
                "name": "poster.webp",
            },
        }]
    })

    assert len(assets) == 1
    assert assets[0]["mime_type"] == "image/webp"
    assert assets[0]["name"] == "poster.webp"
    assert assets[0]["data"] == b"webp-data"
    assert "saved to the shared workspace" in result["content"][0]["text"]


def test_rejects_invalid_base64_and_non_media_payloads():
    result, assets = extract_mcp_media_assets({
        "content": [
            {"type": "image", "mimeType": "image/png", "data": "not base64!"},
            {"type": "text", "text": "hello"},
            {"type": "image", "mimeType": "text/plain", "data": _encoded(b"no")},
            {"type": "image", "mimeType": "image/png", "data": "data:image/png;base64,AAAA"},
        ]
    })

    assert assets == []
    assert "invalid" in result["content"][0]["text"]
    assert result["content"][1]["text"] == "hello"
    assert result["content"][2]["mimeType"] == "text/plain"
    assert "invalid" in result["content"][3]["text"]


def test_media_asset_size_and_count_budgets_are_enforced(monkeypatch):
    from app import media_assets

    monkeypatch.setattr(media_assets, "MAX_MEDIA_ASSET_BYTES", 6)
    monkeypatch.setattr(media_assets, "MAX_MEDIA_TOTAL_BYTES", 12)
    monkeypatch.setattr(media_assets, "MAX_MEDIA_ASSETS_PER_CALL", 2)

    result, assets = extract_mcp_media_assets({
        "content": [
            {"type": "image", "mimeType": "image/png", "data": _encoded(b"1234567")},
            {"type": "image", "mimeType": "image/png", "data": _encoded(b"123456")},
            {"type": "video", "mimeType": "video/mp4", "data": _encoded(b"abcdef")},
            {"type": "audio", "mimeType": "audio/mpeg", "data": _encoded(b"g")},
        ]
    })

    assert len(assets) == 2
    assert "size limit" in result["content"][0]["text"]
    assert "asset budget" in result["content"][3]["text"]


def test_mcp_redactor_preserves_media_bytes_and_redacts_other_secrets():
    binary = _encoded(b"small image")
    result = mcp_registry._redact_mcp_result({
        "content": [
            {"type": "image", "mimeType": "image/png", "data": binary},
            {
                "type": "resource",
                "resource": {
                    "mimeType": "video/mp4",
                    "blob": _encoded(b"movie"),
                    "access_token": "super-secret",
                },
            },
            {"type": "text", "text": "Authorization: Bearer abc.def.ghi"},
        ],
        "access_token": "top-secret",
    })

    assert result["content"][0]["data"] == binary
    assert result["content"][1]["resource"]["blob"] == _encoded(b"movie")
    assert result["content"][1]["resource"]["access_token"] != "super-secret"
    assert result["access_token"] != "top-secret"


def test_workspace_asset_api_lists_and_streams_persisted_media():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        media = b"\x89PNG\r\n\x1a\nasset-bytes"
        async with sessions() as session:
            session.add(WorkspaceAsset(
                id="asset-test-1",
                name="generated.png",
                mime_type="image/png",
                data=media,
                size_bytes=len(media),
                run_id=None,
                agent_id="agent-test",
                agent_name="Image agent",
                integration_name="Image generator",
            ))
            await session.commit()

            listed = await main.list_workspace_assets(session=session)
            assert len(listed) == 1
            assert listed[0].id == "asset-test-1"
            assert listed[0].has_binary is True
            assert listed[0].mime_type == "image/png"

            response = await main.download_workspace_asset("asset-test-1", session=session)
            chunks = bytearray()
            async for chunk in response.body_iterator:
                chunks.extend(chunk.encode() if isinstance(chunk, str) else chunk)

            assert bytes(chunks) == media
            assert response.media_type == "image/png"
            assert response.headers["X-Content-Type-Options"] == "nosniff"

        await engine.dispose()

    asyncio.run(scenario())



def test_downloads_signed_media_urls_without_forwarding_credentials(monkeypatch):
    requested = []
    guarded = []

    class FakeResponse:
        status_code = 200
        headers = {
            "content-type": "image/jpeg",
            "content-length": "9",
            "content-disposition": 'inline; filename="hero image.jpg"',
        }

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield b"image-"
            yield b"bytes"

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None):
            requested.append((method, url, headers))
            return FakeResponse()

    async def allow_public_url(url, allow_private, allow_query=False):
        guarded.append((url, allow_private, allow_query))

    monkeypatch.setattr("app.media_assets.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.media_assets._assert_safe_destination", allow_public_url)

    signed_url = "https://cdn.example.com/generated?signature=private-token"
    original = {
        "content": [{
            "type": "text",
            "text": "Image ready: " + signed_url,
        }],
        "image_url": signed_url,
        "access_token": "must-not-be-forwarded",
    }

    sanitized, assets = asyncio.run(download_mcp_media_assets(original))

    assert len(assets) == 1
    assert assets[0]["name"] == "hero-image.jpg"
    assert assets[0]["mime_type"] == "image/jpeg"
    assert assets[0]["data"] == b"image-bytes"
    assert assets[0]["size_bytes"] == 11
    assert signed_url not in sanitized["content"][0]["text"]
    assert signed_url not in sanitized["image_url"]
    assert sanitized["access_token"] == "must-not-be-forwarded"
    assert requested[0][0] == "GET"
    assert requested[0][2] == {"Accept": "image/*, video/*, audio/*"}
    assert guarded == [(signed_url, False, True)]


def test_media_url_import_rejects_http_and_non_media_urls():
    from app.media_assets import _extract_media_url_candidates

    candidates = _extract_media_url_candidates({
        "image_url": "http://cdn.example.com/image.png",
        "url": "https://example.com/account",
        "text": "Read this page https://example.com/article",
    })

    assert candidates == []


def test_media_url_import_accepts_signed_urls_in_markdown_text():
    from app.media_assets import _extract_media_url_candidates

    url = "https://cdn.example.com/render.png?token=abc123"
    candidates = _extract_media_url_candidates({
        "content": [{
            "type": "text",
            "text": f"![Generated image]({url})",
        }]
    })

    assert len(candidates) == 1
    assert candidates[0]["url"] == url
    assert candidates[0]["mime_type"] == "image/png"


def test_media_url_import_ignores_redirects_and_oversized_downloads(monkeypatch):
    calls = []

    class FakeResponse:
        def __init__(self, status_code, headers, chunks):
            self.status_code = status_code
            self.headers = headers
            self.chunks = chunks

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            for chunk in self.chunks:
                yield chunk

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None):
            calls.append(url)
            if "redirect" in url:
                return FakeResponse(302, {"location": "https://cdn.example.com/real.png"}, [])
            if "html" in url:
                return FakeResponse(
                    200,
                    {"content-type": "text/html", "content-length": "20"},
                    [b"<html>not media</html>"],
                )
            return FakeResponse(
                200,
                {"content-type": "video/mp4", "content-length": "100"},
                [b"x" * 20],
            )

    async def allow_public_url(*args, **kwargs):
        return None

    monkeypatch.setattr("app.media_assets.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.media_assets._assert_safe_destination", allow_public_url)
    monkeypatch.setattr("app.media_assets.MAX_MEDIA_ASSET_BYTES", 10)
    monkeypatch.setattr("app.media_assets.MAX_MEDIA_VIDEO_BYTES", 10)

    result, assets = asyncio.run(download_mcp_media_assets({
        "image_url": "https://cdn.example.com/redirect.png",
        "video_url": "https://cdn.example.com/too-large.mp4",
        "audio_url": "https://cdn.example.com/html-disguised.png",
    }))

    assert assets == []
    assert calls == [
        "https://cdn.example.com/redirect.png",
        "https://cdn.example.com/too-large.mp4",
        "https://cdn.example.com/html-disguised.png",
    ]
    assert "https://cdn.example.com/redirect.png" not in result["image_url"]
    assert "https://cdn.example.com/html-disguised.png" not in result["audio_url"]
    assert "omitted after bounded import attempt" in result["audio_url"]

def test_media_video_import_has_a_separate_64mb_limit(monkeypatch):
    from app import media_assets

    calls = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "video/mp4", "content-length": "12"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield b"video-bytes!"

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None):
            calls.append((method, url, headers))
            return FakeResponse()

    async def allow_public_url(*args, **kwargs):
        return None

    monkeypatch.setattr("app.media_assets.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.media_assets._assert_safe_destination", allow_public_url)
    monkeypatch.setattr(media_assets, "MAX_MEDIA_VIDEO_BYTES", 64)
    monkeypatch.setattr(media_assets, "MAX_MEDIA_ASSET_BYTES", 4)

    result, assets = asyncio.run(download_mcp_media_assets({
        "video": {
            "url": "https://v3b.fal.media/files/generated.mp4",
            "content_type": "video/mp4",
            "file_name": "kling-output.mp4",
            "file_size": 12,
        }
    }))

    assert len(assets) == 1
    assert assets[0]["mime_type"] == "video/mp4"
    assert assets[0]["name"] == "kling-output.mp4"
    assert assets[0]["data"] == b"video-bytes!"
    assert result["video"]["url"] == "[saved media asset: kling-output.mp4]"
    assert calls[0][0] == "GET"
    assert calls[0][2] == {"Accept": "image/*, video/*, audio/*"}

