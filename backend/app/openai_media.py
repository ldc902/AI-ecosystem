import base64
import binascii
import hashlib
import json
import re
from typing import Any
from urllib.parse import urlsplit

import httpx


OPENAI_IMAGE_ENDPOINT = "https://api.openai.com/v1/images/generations"
DEFAULT_IMAGE_MODEL = "gpt-image-2.6-flare"
IMAGE_MODELS = (
    "gpt-image-2.6-flare",
    "gpt-image-2.6-sunburst",
    "gpt-image-2.5-flare",
    "gpt-image-2.5-sunburst",
    "gpt-image-2",
    "gpt-image-1.5",
)
IMAGE_SIZES = {"auto", "1024x1024", "1536x1024", "1024x1536"}
IMAGE_QUALITIES = {"low", "medium", "high", "xhigh", "max"}
IMAGE_FORMATS = {"png", "webp", "jpeg", "gif"}
MAX_IMAGE_PROMPT_LENGTH = 32_000
MAX_IMAGE_RESPONSE_BYTES = 52_000_000
MAX_GENERATED_IMAGE_BYTES = 24_000_000
MAX_IMAGE_BATCH_BYTES = 48_000_000


def supports_openai_image_generation(provider: Any | None) -> bool:
    """Only use a configured OpenAI key against OpenAI's official Images API."""
    if provider is None or not provider.enabled or not provider.api_key:
        return False
    if str(provider.provider_type).lower() != "openai":
        return False
    base = str(provider.api_base or "https://api.openai.com/v1").strip()
    parsed = urlsplit(base)
    return (
        parsed.scheme == "https"
        and parsed.hostname == "api.openai.com"
        and parsed.port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and parsed.path.rstrip("/") in {"", "/v1"}
        and not parsed.query
        and not parsed.fragment
    )


def _validate_png(data: bytes) -> bool:
    return data.startswith(b"\x89PNG\r\n\x1a\n")


def _validate_jpeg(data: bytes) -> bool:
    return data.startswith(b"\xff\xd8\xff")


def _validate_webp(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def _validate_gif(data: bytes) -> bool:
    return data.startswith((b"GIF87a", b"GIF89a"))


def _decode_image(value: Any, output_format: str) -> bytes:
    if not isinstance(value, str):
        raise ValueError("OpenAI returned an image without base64 image data.")
    max_encoded = ((MAX_GENERATED_IMAGE_BYTES + 2) // 3) * 4 + 8
    if not value or len(value) > max_encoded:
        raise ValueError("Generated image exceeded the 24 MB per-image limit.")
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("OpenAI returned invalid base64 image data.") from exc
    if not data or len(data) > MAX_GENERATED_IMAGE_BYTES:
        raise ValueError("Generated image exceeded the 24 MB per-image limit.")
    signature_ok = {
        "png": _validate_png,
        "jpeg": _validate_jpeg,
        "webp": _validate_webp,
        "gif": _validate_gif,
    }[output_format](data)
    if not signature_ok:
        raise ValueError("Generated image bytes did not match the requested output format.")
    return data


def _safe_error(value: Any) -> str:
    message = str(value or "OpenAI image generation failed.")
    message = re.sub(
        r"(?i)(sk|rk|pk)-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}",
        "[REDACTED]",
        message,
    )
    message = re.sub(
        r"(?i)(api[_-]?key|authorization|access[_-]?token|secret|password)(\s*[:=]\s*)[^\s,;]+",
        r"\1\2[REDACTED]",
        message,
    )
    return message[:600]


async def generate_openai_images(
    api_key: str,
    prompt: str,
    *,
    model: str = DEFAULT_IMAGE_MODEL,
    size: str = "auto",
    quality: str = "high",
    output_format: str = "png",
    count: int = 1,
    safety_identifier: str | None = None,
    frame_count: int | None = None,
    frame_duration_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Generate images through the official OpenAI API and return validated binary assets."""
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise ValueError("An image prompt is required.")
    if len(clean_prompt) > MAX_IMAGE_PROMPT_LENGTH:
        raise ValueError(f"Image prompts must be no longer than {MAX_IMAGE_PROMPT_LENGTH} characters.")
    if not api_key:
        raise ValueError("The OpenAI provider has no API key configured.")
    if model not in IMAGE_MODELS:
        raise ValueError("Choose a currently supported GPT Image model.")
    if size not in IMAGE_SIZES:
        raise ValueError("Choose auto, 1024x1024, 1536x1024, or 1024x1536 for the image size.")
    if quality not in IMAGE_QUALITIES:
        raise ValueError("Choose low, medium, high, xhigh, or max image quality.")
    if output_format not in IMAGE_FORMATS:
        raise ValueError("Choose PNG, WebP, JPEG, or GIF image output.")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > 2:
        raise ValueError("Generate between one and two images per tool call.")
    if output_format == "gif":
        if model not in {"gpt-image-2.6-flare", "gpt-image-2.6-sunburst"}:
            raise ValueError("Animated GIF output requires a GPT Image 2.6 model.")
        if count != 1:
            raise ValueError("Generate one animated GIF per tool call.")
        frame_count = 9 if frame_count is None else frame_count
        frame_duration_ms = 200 if frame_duration_ms is None else frame_duration_ms
        if not isinstance(frame_count, int) or isinstance(frame_count, bool) or not 2 <= frame_count <= 16:
            raise ValueError("Animated GIFs must contain between 2 and 16 frames.")
        if not isinstance(frame_duration_ms, int) or isinstance(frame_duration_ms, bool) or not 20 <= frame_duration_ms <= 5000:
            raise ValueError("GIF frame duration must be between 20 and 5000 milliseconds.")
    elif frame_count is not None or frame_duration_ms is not None:
        raise ValueError("Frame count and frame duration are only valid for GIF output.")

    payload: dict[str, Any] = {
        "model": model,
        "prompt": clean_prompt,
        "n": count,
        "size": size,
        "quality": quality,
        "output_format": output_format,
    }
    if safety_identifier:
        # Caller supplies a one-way hash, never an agent name or user identity.
        payload["safety_identifier"] = safety_identifier[:128]
    if output_format == "gif":
        payload["frame_count"] = frame_count
        payload["frame_duration_ms"] = frame_duration_ms

    timeout = httpx.Timeout(180.0, connect=10.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            async with client.stream(
                "POST",
                OPENAI_IMAGE_ENDPOINT,
                headers={
                    "Authorization": "Bearer " + api_key,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json=payload,
            ) as response:
                content_type = response.headers.get("content-type", "").lower()
                collected = bytearray()
                async for chunk in response.aiter_bytes():
                    collected.extend(chunk)
                    if len(collected) > MAX_IMAGE_RESPONSE_BYTES:
                        raise ValueError("OpenAI image response exceeded the 52 MB response limit.")
                if response.status_code < 200 or response.status_code >= 300:
                    try:
                        error_payload = json.loads(bytes(collected).decode("utf-8"))
                        detail = (error_payload.get("error") or {}).get("message") or error_payload.get("message")
                    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                        detail = None
                    raise RuntimeError(_safe_error(detail or f"OpenAI returned HTTP {response.status_code}."))
                if "json" not in content_type:
                    raise RuntimeError("OpenAI image generation returned an unexpected response type.")
    except httpx.TimeoutException as exc:
        raise RuntimeError("OpenAI image generation timed out. Retry with a simpler prompt or a smaller image.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("OpenAI image generation could not reach the official API.") from exc

    try:
        document = json.loads(bytes(collected).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("OpenAI image generation returned invalid JSON.") from exc

    rows = document.get("data") if isinstance(document, dict) else None
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("OpenAI returned no generated image data.")
    if len(rows) > count:
        raise RuntimeError("OpenAI returned more images than requested.")

    mime_type = {"png": "image/png", "webp": "image/webp", "jpeg": "image/jpeg", "gif": "image/gif"}[output_format]
    assets: list[dict[str, Any]] = []
    total_bytes = 0
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            continue
        binary = _decode_image(row.get("b64_json"), output_format)
        total_bytes += len(binary)
        if total_bytes > MAX_IMAGE_BATCH_BYTES:
            raise ValueError("Generated images exceeded the 48 MB per-call asset budget.")
        digest = hashlib.sha256(binary).hexdigest()[:12]
        extension = {"png": "png", "webp": "webp", "jpeg": "jpg", "gif": "gif"}[output_format]
        assets.append({
            "name": f"generated-image-{index}-{digest}.{extension}",
            "mime_type": mime_type,
            "data": binary,
            "size_bytes": len(binary),
            "revised_prompt": str(row.get("revised_prompt") or "")[:2000],
            "model": model,
        })
    if not assets:
        raise RuntimeError("OpenAI returned no valid image assets.")
    return assets


async def edit_openai_image(
    api_key: str,
    prompt: str,
    source_image: bytes,
    source_filename: str,
    source_mime_type: str,
    *,
    model: str = DEFAULT_IMAGE_MODEL,
    size: str = "auto",
    quality: str = "high",
    output_format: str = "png",
    safety_identifier: str | None = None,
) -> list[dict[str, Any]]:
    """Edit one saved workspace image through OpenAI's official multipart Images API."""
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise ValueError("An image-edit prompt is required.")
    if len(clean_prompt) > MAX_IMAGE_PROMPT_LENGTH:
        raise ValueError(f"Image prompts must be no longer than {MAX_IMAGE_PROMPT_LENGTH} characters.")
    if not api_key:
        raise ValueError("The OpenAI provider has no API key configured.")
    if model not in IMAGE_MODELS:
        raise ValueError("Choose a currently supported GPT Image model.")
    if size not in IMAGE_SIZES:
        raise ValueError("Choose auto, 1024x1024, 1536x1024, or 1024x1536 for the image size.")
    if quality not in IMAGE_QUALITIES:
        raise ValueError("Choose low, medium, high, xhigh, or max image quality.")
    if output_format not in {"png", "webp", "jpeg"}:
        raise ValueError("Image edits must use PNG, WebP, or JPEG output.")

    if not isinstance(source_image, (bytes, bytearray)):
        raise ValueError("The selected source asset does not contain binary image data.")
    image_bytes = bytes(source_image)
    if not image_bytes or len(image_bytes) > MAX_GENERATED_IMAGE_BYTES:
        raise ValueError("The source image must contain between 1 byte and 24 MB.")
    normalized_mime = str(source_mime_type or "").split(";", 1)[0].strip().lower()
    input_formats = {
        "image/png": (".png", _validate_png),
        "image/jpeg": (".jpg", _validate_jpeg),
        "image/webp": (".webp", _validate_webp),
    }
    input_format = input_formats.get(normalized_mime)
    if input_format is None or not input_format[1](image_bytes):
        raise ValueError("The source asset must be a valid PNG, JPEG, or WebP image.")

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", str(source_filename or "source-image")).strip("-._")
    extension = input_format[0]
    if not safe_name:
        safe_name = "source-image"
    if not safe_name.lower().endswith(extension):
        safe_name = re.sub(r"\.[^.]+$", "", safe_name) + extension
    safe_name = safe_name[:160]

    payload: dict[str, Any] = {
        "model": model,
        "prompt": clean_prompt,
        "n": 1,
        "size": size,
        "quality": quality,
        "output_format": output_format,
    }
    if safety_identifier:
        payload["safety_identifier"] = safety_identifier[:128]

    timeout = httpx.Timeout(180.0, connect=10.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            async with client.stream(
                "POST",
                "https://api.openai.com/v1/images/edits",
                headers={
                    "Authorization": "Bearer " + api_key,
                    "Accept": "application/json",
                },
                data=payload,
                files={"image": (safe_name, image_bytes, normalized_mime)},
            ) as response:
                content_type = response.headers.get("content-type", "").lower()
                collected = bytearray()
                async for chunk in response.aiter_bytes():
                    collected.extend(chunk)
                    if len(collected) > MAX_IMAGE_RESPONSE_BYTES:
                        raise ValueError("OpenAI image-edit response exceeded the 52 MB response limit.")
                if response.status_code < 200 or response.status_code >= 300:
                    try:
                        error_payload = json.loads(bytes(collected).decode("utf-8"))
                        detail = (error_payload.get("error") or {}).get("message") or error_payload.get("message")
                    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                        detail = None
                    raise RuntimeError(_safe_error(detail or f"OpenAI returned HTTP {response.status_code}."))
                if "json" not in content_type:
                    raise RuntimeError("OpenAI image editing returned an unexpected response type.")
    except httpx.TimeoutException as exc:
        raise RuntimeError("OpenAI image editing timed out. Retry with a simpler prompt or a smaller source image.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("OpenAI image editing could not reach the official API.") from exc

    try:
        document = json.loads(bytes(collected).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("OpenAI image editing returned invalid JSON.") from exc
    rows = document.get("data") if isinstance(document, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise RuntimeError("OpenAI image editing must return exactly one generated image.")
    binary = _decode_image(rows[0].get("b64_json"), output_format)
    mime_type = {"png": "image/png", "webp": "image/webp", "jpeg": "image/jpeg"}[output_format]
    extension = {"png": "png", "webp": "webp", "jpeg": "jpg"}[output_format]
    digest = hashlib.sha256(binary).hexdigest()[:12]
    return [{
        "name": f"edited-image-{digest}.{extension}",
        "mime_type": mime_type,
        "data": binary,
        "size_bytes": len(binary),
        "revised_prompt": str(rows[0].get("revised_prompt") or "")[:2000],
        "model": model,
        "source_filename": safe_name,
    }]
