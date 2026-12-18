from __future__ import annotations

import asyncio
import json
import re
import uuid
from typing import Any
from urllib.parse import urlsplit

import httpx


FAL_QUEUE_BASE_URL = "https://queue.fal.run"
FAL_VIDEO_MODEL_PATH = "kling/v4/text-to-video"
MAX_VIDEO_PROMPT_LENGTH = 16_000
MAX_VIDEO_DURATION_SECONDS = 15
MAX_VIDEO_WAIT_SECONDS = 210
MAX_VIDEO_RESPONSE_BYTES = 1_500_000
ALLOWED_VIDEO_RESOLUTIONS = {"720p", "1080p"}
ALLOWED_VIDEO_ASPECT_RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4", "21:9"}


class FalVideoSubmissionRejected(RuntimeError):
    """The provider explicitly rejected the initial submission before queue acceptance."""

    def __init__(self, status_code: int, message: str):
        self.status_code = int(status_code)
        self.provider_message = str(message or "fal.ai rejected the video submission.")
        super().__init__(self.provider_message)


def supports_fal_video_generation(provider: Any | None) -> bool:
    """Only send an existing fal.ai credential to fal's official queue host."""
    if provider is None or not provider.enabled or not provider.api_key:
        return False
    if str(provider.provider_type).lower() not in {"fal", "fal_ai", "falai"}:
        return False
    base = str(provider.api_base or FAL_QUEUE_BASE_URL).strip()
    parsed = urlsplit(base)
    return (
        parsed.scheme == "https"
        and parsed.hostname == "queue.fal.run"
        and parsed.port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and parsed.path.rstrip("/") == ""
        and not parsed.query
        and not parsed.fragment
    )


def _safe_error(value: Any, api_key: str) -> str:
    message = str(value or "fal.ai video generation failed.")
    if api_key:
        message = message.replace(api_key, "[REDACTED]")
    message = re.sub(
        r"(?i)(sk|rk|pk)-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}",
        "[REDACTED]",
        message,
    )
    message = re.sub(
        r"(?i)(api[_-]?key|authorization|access[_-]?token|secret|password)(\s*[:=]\s*)(?:Key\s+|Bearer\s+)?[^\s,;]+",
        r"\1\2[REDACTED]",
        message,
    )
    return message[:800]


async def _request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    api_key: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        async with client.stream(
            method,
            url,
            headers={
                "Authorization": f"Key {api_key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            json=payload,
        ) as response:
            collected = bytearray()
            async for chunk in response.aiter_bytes():
                collected.extend(chunk)
                if len(collected) > MAX_VIDEO_RESPONSE_BYTES:
                    raise RuntimeError("fal.ai returned a response larger than the bounded JSON limit.")
            if response.status_code < 200 or response.status_code >= 300:
                try:
                    error_payload = json.loads(bytes(collected).decode("utf-8"))
                    detail = error_payload.get("detail") or error_payload.get("error") or error_payload.get("message")
                except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                    detail = None
                safe_detail = _safe_error(
                    detail or f"fal.ai returned HTTP {response.status_code}.",
                    api_key,
                )
                if method.upper() == "POST" and 400 <= response.status_code < 500:
                    raise FalVideoSubmissionRejected(response.status_code, safe_detail)
                raise RuntimeError(safe_detail)
            content_type = response.headers.get("content-type", "").lower()
            if "json" not in content_type:
                raise RuntimeError("fal.ai returned an unexpected response type.")
    except httpx.TimeoutException as exc:
        raise RuntimeError("fal.ai video generation timed out while contacting the queue service.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("fal.ai video generation could not reach the official queue service.") from exc

    try:
        result = json.loads(bytes(collected).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("fal.ai returned invalid JSON.") from exc
    if not isinstance(result, dict):
        raise RuntimeError("fal.ai returned an unexpected JSON document.")
    return result


def _validate_video_result(result: dict[str, Any]) -> dict[str, Any]:
    video = result.get("video")
    if not isinstance(video, dict):
        raise RuntimeError("fal.ai completed the request but returned no video file.")
    url = str(video.get("url") or "").strip()
    parsed = urlsplit(url)
    hostname = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError as exc:
        raise RuntimeError("fal.ai returned a video URL with an invalid port.") from exc
    if (
        parsed.scheme != "https"
        or not hostname
        or not (hostname == "fal.media" or hostname.endswith(".fal.media"))
        or port not in (None, 443)
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise RuntimeError("fal.ai returned a video URL outside its official media domain.")
    content_type = str(video.get("content_type") or "video/mp4").split(";", 1)[0].strip().lower()
    if content_type != "video/mp4":
        raise RuntimeError("fal.ai did not return an MP4 video.")
    filename = str(video.get("file_name") or "generated-video.mp4")
    if not filename.lower().endswith(".mp4"):
        filename = filename.rsplit(".", 1)[0] + ".mp4"
    file_size = video.get("file_size")
    if file_size is not None:
        try:
            size = int(file_size)
        except (TypeError, ValueError) as exc:
            raise RuntimeError("fal.ai returned an invalid video file size.") from exc
        if size < 1 or size > 64_000_000:
            raise RuntimeError("Generated video exceeds the 64 MB asset limit.")
    return {
        "url": url,
        "content_type": content_type,
        "file_name": filename[:180],
        "file_size": int(file_size) if file_size is not None else None,
    }


async def generate_fal_video(
    api_key: str,
    prompt: str,
    *,
    duration: int = 5,
    resolution: str = "1080p",
    aspect_ratio: str = "16:9",
    max_wait_seconds: int = MAX_VIDEO_WAIT_SECONDS,
) -> dict[str, Any]:
    """Submit a Kling 4.0 text-to-video job, poll its queue, and return verified MP4 metadata."""
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise ValueError("A video prompt is required.")
    if len(clean_prompt) > MAX_VIDEO_PROMPT_LENGTH:
        raise ValueError(f"Video prompts must be no longer than {MAX_VIDEO_PROMPT_LENGTH} characters.")
    if not api_key:
        raise ValueError("The fal.ai provider has no API key configured.")
    if not isinstance(duration, int) or isinstance(duration, bool) or not 3 <= duration <= MAX_VIDEO_DURATION_SECONDS:
        raise ValueError(f"Video duration must be between 3 and {MAX_VIDEO_DURATION_SECONDS} seconds.")
    if resolution not in ALLOWED_VIDEO_RESOLUTIONS:
        raise ValueError("Choose 720p or 1080p video resolution.")
    if aspect_ratio not in ALLOWED_VIDEO_ASPECT_RATIOS:
        raise ValueError("Choose a supported video aspect ratio.")
    if not isinstance(max_wait_seconds, int) or not 10 <= max_wait_seconds <= MAX_VIDEO_WAIT_SECONDS:
        raise ValueError("Video generation wait time is outside the bounded limit.")

    payload = {
        "prompt": clean_prompt,
        "duration": duration,
        "resolution": resolution,
        "aspect_ratio": aspect_ratio,
        "hdr": False,
    }
    timeout = httpx.Timeout(25.0, connect=8.0)
    status_interval = 4.0
    max_polls = max(1, int(max_wait_seconds // status_interval))
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            submission = await _request_json(
                client,
                "POST",
                f"{FAL_QUEUE_BASE_URL}/{FAL_VIDEO_MODEL_PATH}",
                api_key=api_key,
                payload=payload,
            )
            request_id = str(submission.get("request_id") or "").strip()
            try:
                request_id = str(uuid.UUID(request_id))
            except (ValueError, AttributeError) as exc:
                raise RuntimeError("fal.ai did not return a valid queue request ID.") from exc

            # Queue status and result URLs preserve the complete model path.
            # Never use returned URLs because they are untrusted remote data
            # and must not be sent an API-key authorization header.
            status_url = f"{FAL_QUEUE_BASE_URL}/{FAL_VIDEO_MODEL_PATH}/requests/{request_id}/status"
            result_url = f"{FAL_QUEUE_BASE_URL}/{FAL_VIDEO_MODEL_PATH}/requests/{request_id}"
            status = str(submission.get("status") or "IN_QUEUE").upper()

            for attempt in range(max_polls):
                if status == "COMPLETED":
                    break
                if status in {"FAILED", "CANCELLED", "CANCELED"}:
                    raise RuntimeError(_safe_error(
                        submission.get("error") or submission.get("detail") or "The video generation job failed.",
                        api_key,
                    ))
                if status not in {"IN_QUEUE", "IN_PROGRESS"}:
                    raise RuntimeError("fal.ai returned an unknown video queue state.")
                if attempt:
                    await asyncio.sleep(status_interval)
                submission = await _request_json(
                    client,
                    "GET",
                    status_url,
                    api_key=api_key,
                )
                status = str(submission.get("status") or "").upper()

            if status != "COMPLETED":
                raise RuntimeError(
                    f"fal.ai video generation did not finish within {max_wait_seconds} seconds; "
                    "the remote job may still be running."
                )
            if submission.get("error") or submission.get("error_type"):
                raise RuntimeError(_safe_error(
                    submission.get("error") or submission.get("error_type"),
                    api_key,
                ))

            result = await _request_json(
                client,
                "GET",
                result_url,
                api_key=api_key,
            )
    except (httpx.TimeoutException, httpx.HTTPError):
        raise
    except RuntimeError:
        raise
    return {
        "model": FAL_VIDEO_MODEL_PATH,
        "duration": duration,
        "resolution": resolution,
        "video": _validate_video_result(result),
    }
