import asyncio
import json
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.fal_video import (
    FAL_VIDEO_MODEL_PATH,
    FalVideoSubmissionRejected,
    generate_fal_video,
    supports_fal_video_generation,
)


def _provider(**overrides):
    values = {
        "provider_type": "fal",
        "enabled": True,
        "api_key": "fal-secret",
        "api_base": "https://queue.fal.run",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_supports_only_an_existing_official_fal_provider_key():
    assert supports_fal_video_generation(_provider())
    assert supports_fal_video_generation(_provider(provider_type="fal_ai", api_base=None))
    assert supports_fal_video_generation(_provider(provider_type="falai", api_base=None))
    assert not supports_fal_video_generation(None)
    assert not supports_fal_video_generation(_provider(api_key=None))
    assert not supports_fal_video_generation(_provider(enabled=False))
    assert not supports_fal_video_generation(_provider(provider_type="replicate"))
    assert not supports_fal_video_generation(_provider(api_base="https://queue.example.com"))
    assert not supports_fal_video_generation(_provider(api_base="http://queue.fal.run"))
    assert not supports_fal_video_generation(_provider(api_base="https://queue.fal.run.evil.com"))


def test_generate_fal_video_submits_polls_and_returns_verified_mp4(monkeypatch):
    request_id = "764cabcf-b745-4b3e-ae38-1200304cf45b"
    calls = []

    class FakeResponse:
        def __init__(self, status_code, body):
            self.status_code = status_code
            self.headers = {"content-type": "application/json"}
            self.body = json.dumps(body).encode("utf-8")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield self.body

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None, json=None):
            calls.append({
                "method": method,
                "url": url,
                "headers": headers,
                "json": json,
            })
            if method == "POST":
                return FakeResponse(200, {"request_id": request_id, "status": "IN_QUEUE"})
            if url.endswith("/status"):
                return FakeResponse(200, {"status": "COMPLETED"})
            return FakeResponse(200, {
                "video": {
                    "url": "https://v3b.fal.media/files/sample/clip.mp4",
                    "content_type": "video/mp4",
                    "file_name": "created-video.mp4",
                    "file_size": 3_400_000,
                }
            })

    async def no_sleep(seconds):
        assert seconds == 4.0

    monkeypatch.setattr("app.fal_video.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.fal_video.asyncio.sleep", no_sleep)
    result = asyncio.run(generate_fal_video(
        "fal-secret",
        "A cinematic drone shot across green mountains at sunrise.",
        duration=7,
        resolution="1080p",
        aspect_ratio="16:9",
        max_wait_seconds=20,
    ))

    assert result["model"] == FAL_VIDEO_MODEL_PATH
    assert result["duration"] == 7
    assert result["resolution"] == "1080p"
    assert result["video"]["content_type"] == "video/mp4"
    assert result["video"]["file_name"] == "created-video.mp4"
    assert len(calls) == 3
    assert calls[0]["url"] == "https://queue.fal.run/kling/v4/text-to-video"
    assert calls[0]["json"]["duration"] == 7
    assert calls[0]["json"]["resolution"] == "1080p"
    assert calls[1]["url"] == f"https://queue.fal.run/kling/v4/text-to-video/requests/{request_id}/status"
    assert calls[2]["url"] == f"https://queue.fal.run/kling/v4/text-to-video/requests/{request_id}"
    assert all(call["headers"]["Authorization"] == "Key fal-secret" for call in calls)
    assert all("fal-secret" not in call["url"] for call in calls)


@pytest.mark.parametrize("kwargs", [
    {"prompt": ""},
    {"prompt": "valid", "duration": 2},
    {"prompt": "valid", "duration": 16},
    {"prompt": "valid", "resolution": "4k"},
    {"prompt": "valid", "aspect_ratio": "2:1"},
    {"prompt": "valid", "max_wait_seconds": 5},
])
def test_invalid_fal_video_arguments_are_rejected_before_network(kwargs, monkeypatch):
    def network_must_not_run(*args, **options):
        raise AssertionError("The API must not be called for invalid arguments.")

    monkeypatch.setattr("app.fal_video.httpx.AsyncClient", network_must_not_run)
    prompt = kwargs.pop("prompt")
    with pytest.raises(ValueError):
        asyncio.run(generate_fal_video("fal-secret", prompt, **kwargs))


@pytest.mark.parametrize("video", [
    {"url": "http://v3b.fal.media/clip.mp4", "content_type": "video/mp4"},
    {"url": "https://files.example.com/clip.mp4", "content_type": "video/mp4"},
    {"url": "https://v3b.fal.media/clip.mp4", "content_type": "text/html"},
    {"url": "https://v3b.fal.media/clip.mp4", "content_type": "video/mp4", "file_size": 80_000_000},
    {"url": "https://v3b.fal.media:8443/clip.mp4", "content_type": "video/mp4"},
])
def test_external_video_result_must_be_an_official_bounded_mp4(monkeypatch, video):
    import app.fal_video as module

    with pytest.raises(RuntimeError):
        module._validate_video_result({"video": video})

def test_fal_video_error_redacts_authorization_headers():
    from app.fal_video import _safe_error

    error = _safe_error("Authorization: Key another-service-secret", "different-key")
    assert "another-service-secret" not in error
    assert "[REDACTED]" in error

def test_fal_video_initial_submission_rejection_is_definitive_and_redacted(monkeypatch):
    import app.fal_video as module

    class FakeResponse:
        status_code = 403
        headers = {"content-type": "application/json"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps({
                "detail": "User is locked. Reason: Exhausted balance. Top up your balance."
            }).encode("utf-8")

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, **kwargs):
            assert method == "POST"
            assert url == "https://queue.fal.run/kling/v4/text-to-video"
            return FakeResponse()

    monkeypatch.setattr("app.fal_video.httpx.AsyncClient", FakeClient)

    with pytest.raises(FalVideoSubmissionRejected) as raised:
        asyncio.run(module.generate_fal_video(
            "fal-secret",
            "A cinematic mountain sunrise.",
            duration=5,
        ))

    assert raised.value.status_code == 403
    assert "exhausted balance" in raised.value.provider_message.lower()
    assert "fal-secret" not in str(raised.value)
