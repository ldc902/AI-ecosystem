import base64
import binascii
import mimetypes
import re
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

from app.tooling import _assert_safe_destination


MAX_MEDIA_ASSETS_PER_CALL = 4
MAX_MEDIA_ASSET_BYTES = 24_000_000
MAX_MEDIA_VIDEO_BYTES = 64_000_000
MAX_MEDIA_TOTAL_BYTES = 64_000_000
ALLOWED_MEDIA_PREFIXES = ("image/", "video/", "audio/")


def _safe_filename(value: Any, mime_type: str, index: int) -> str:
    name = str(value or "").strip().split("/")[-1].split("\\")[-1]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._")
    if not name:
        extension = mimetypes.guess_extension(mime_type) or ".bin"
        name = f"generated-media-{index}{extension}"
    return name[:180]


def _decode_media(data: Any) -> bytes | None:
    if not isinstance(data, str) or not data or len(data) > ((MAX_MEDIA_ASSET_BYTES + 2) // 3) * 4 + 16:
        return None
    try:
        decoded = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error):
        return None
    if not decoded or len(decoded) > MAX_MEDIA_ASSET_BYTES:
        return None
    return decoded


def extract_mcp_media_assets(
    result: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Move bounded MCP image/video/audio bytes out of the LLM context for durable storage."""
    safe_result = dict(result)
    content = result.get("content")
    if not isinstance(content, list):
        return safe_result, []

    rewritten: list[dict[str, Any]] = []
    assets: list[dict[str, Any]] = []
    total_bytes = 0

    for item in content:
        if not isinstance(item, dict):
            rewritten.append(item)
            continue

        block_type = str(item.get("type") or "")
        resource = item.get("resource") if isinstance(item.get("resource"), dict) else None
        if resource is not None:
            mime_type = str(resource.get("mimeType") or resource.get("mime_type") or "")
            data = resource.get("blob") or resource.get("data")
            filename = resource.get("name") or resource.get("filename") or item.get("name")
        else:
            mime_type = str(item.get("mimeType") or item.get("mime_type") or "")
            data = item.get("data")
            filename = item.get("name") or item.get("filename") or item.get("title")

        mime_type = mime_type.split(";", 1)[0].strip().lower()
        if (
            block_type not in {"image", "video", "audio", "resource", "embeddedResource"}
            or not mime_type.startswith(ALLOWED_MEDIA_PREFIXES)
            or not re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", mime_type)
            or not isinstance(data, str)
        ):
            rewritten.append(item)
            continue

        binary = _decode_media(data)
        if binary is None:
            rewritten.append({
                "type": "text",
                "text": f"An external media result with MIME type {mime_type} was omitted because its binary data was invalid or exceeded the asset size limit.",
            })
            continue
        if len(assets) >= MAX_MEDIA_ASSETS_PER_CALL or total_bytes + len(binary) > MAX_MEDIA_TOTAL_BYTES:
            rewritten.append({
                "type": "text",
                "text": f"An external media result with MIME type {mime_type} was omitted because this tool call exceeded its workspace media asset budget.",
            })
            continue

        asset_index = len(assets) + 1
        safe_name = _safe_filename(filename, mime_type, asset_index)
        assets.append({
            "name": safe_name,
            "mime_type": mime_type,
            "data": binary,
            "size_bytes": len(binary),
        })
        total_bytes += len(binary)
        rewritten.append({
            "type": "text",
            "text": (
                f"Generated {mime_type} asset '{safe_name}' ({len(binary)} bytes). "
                "It has been saved to the shared workspace Assets collection."
            ),
        })

    safe_result["content"] = rewritten
    return safe_result, assets



MEDIA_URL_KEYS = {
    "url", "uri", "downloadurl", "asseturl", "mediaurl",
    "imageurl", "videourl", "audiourl",
}
MAX_MEDIA_URL_CANDIDATES = 12


def _url_media_type(url: str) -> str | None:
    path = urlsplit(url).path.lower()
    guessed, _ = mimetypes.guess_type(path)
    return guessed if guessed and guessed.startswith(ALLOWED_MEDIA_PREFIXES) else None


def _extract_media_url_candidates(result: dict[str, Any]) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(raw_url: str, mime_hint: str = "", filename: str = "") -> None:
        url = raw_url.strip().rstrip(".,);]}\\\"'")
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
            or len(url) > 8000
            or url in seen
        ):
            return
        normalized_hint = mime_hint.split(";", 1)[0].strip().lower()
        guessed = _url_media_type(url)
        if not normalized_hint.startswith(ALLOWED_MEDIA_PREFIXES):
            normalized_hint = guessed or ""
        if not normalized_hint.startswith(ALLOWED_MEDIA_PREFIXES):
            return
        seen.add(url)
        candidates.append({
            "url": url,
            "mime_type": normalized_hint,
            "name": filename[:180],
        })

    url_pattern = re.compile(r"https://[^\s<>\"']{8,8000}", re.IGNORECASE)

    def walk(value: Any, key_hint: str = "", inherited_mime: str = "", inherited_name: str = "") -> None:
        if isinstance(value, dict):
            local_mime = str(
                value.get("mimeType")
                or value.get("mime_type")
                or value.get("contentType")
                or value.get("content_type")
                or inherited_mime
            )
            local_name = str(
                value.get("filename")
                or value.get("fileName")
                or value.get("file_name")
                or value.get("name")
                or value.get("title")
                or inherited_name
            )
            for key, child in value.items():
                normalized_key = re.sub(r"[^a-z]", "", str(key).lower())
                if isinstance(child, str) and (
                    normalized_key in MEDIA_URL_KEYS
                    or normalized_key.endswith("url") and normalized_key in MEDIA_URL_KEYS
                ):
                    media_hint = local_mime
                    if not media_hint.startswith(ALLOWED_MEDIA_PREFIXES):
                        if normalized_key.startswith("image"):
                            media_hint = "image/png"
                        elif normalized_key.startswith("video"):
                            media_hint = "video/mp4"
                        elif normalized_key.startswith("audio"):
                            media_hint = "audio/mpeg"
                    add(child, media_hint, local_name)
                elif isinstance(child, str) and normalized_key in {"text", "description", "markdown"}:
                    for match in url_pattern.findall(child):
                        add(match, "", "")
                else:
                    walk(child, str(key), local_mime, local_name)
        elif isinstance(value, list):
            for child in value[:100]:
                walk(child, key_hint, inherited_mime, inherited_name)
        elif isinstance(value, str) and key_hint.lower() in {"text", "description", "markdown"}:
            for match in url_pattern.findall(value):
                add(match, inherited_mime, inherited_name)

    walk(result)
    return candidates[:MAX_MEDIA_URL_CANDIDATES]


def _replace_saved_media_urls(value: Any, saved_names: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {
            key: _replace_saved_media_urls(item, saved_names)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_replace_saved_media_urls(item, saved_names) for item in value]
    if isinstance(value, str):
        updated = value
        for url, replacement_text in saved_names.items():
            # Callers store either a final saved-asset label or a final
            # omitted-URL notice. Do not wrap those values a second time.
            updated = updated.replace(url, replacement_text)
        return updated
    return value


async def download_mcp_media_assets(
    result: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Download media-only HTTPS links from MCP tool results without forwarding credentials."""
    candidates = _extract_media_url_candidates(result)
    if not candidates:
        return result, []

    assets: list[dict[str, Any]] = []
    replacements: dict[str, str] = {
        item["url"]: "[external media URL omitted after bounded import attempt]"
        for item in candidates
    }
    total_bytes = 0
    timeout = httpx.Timeout(30.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for candidate in candidates:
            if len(assets) >= MAX_MEDIA_ASSETS_PER_CALL or total_bytes >= MAX_MEDIA_TOTAL_BYTES:
                break
            url = candidate["url"]
            try:
                await _assert_safe_destination(url, False, allow_query=True)
                asset_limit = (
                    MAX_MEDIA_VIDEO_BYTES
                    if candidate["mime_type"].startswith("video/")
                    else MAX_MEDIA_ASSET_BYTES
                )
                async with client.stream(
                    "GET",
                    url,
                    headers={"Accept": "image/*, video/*, audio/*"},
                ) as response:
                    if response.status_code != 200:
                        continue
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type.startswith(ALLOWED_MEDIA_PREFIXES):
                        mime_type = content_type
                    elif content_type in {"", "application/octet-stream", "binary/octet-stream"}:
                        mime_type = candidate["mime_type"]
                    else:
                        # Never relabel an HTML or JSON response as media just
                        # because the provider used a .png/.mp4-looking URL.
                        continue
                    if not mime_type.startswith(ALLOWED_MEDIA_PREFIXES):
                        continue
                    declared_length = response.headers.get("content-length")
                    if declared_length:
                        try:
                            if int(declared_length) > asset_limit:
                                continue
                        except ValueError:
                            continue
                    buffer = bytearray()
                    async for chunk in response.aiter_bytes():
                        buffer.extend(chunk)
                        if (
                            len(buffer) > asset_limit
                            or total_bytes + len(buffer) > MAX_MEDIA_TOTAL_BYTES
                        ):
                            buffer.clear()
                            break
                    if not buffer:
                        continue

                    disposition = response.headers.get("content-disposition", "")
                    match = re.search(
                        r"""filename\*?=(?:UTF-8''|")?([^";]+)""",
                        disposition,
                        re.IGNORECASE,
                    )
                    filename = unquote(match.group(1).strip().strip('"')) if match else candidate["name"]
                    if not filename:
                        filename = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
                    safe_name = _safe_filename(filename, mime_type, len(assets) + 1)
                    binary = bytes(buffer)
                    assets.append({
                        "name": safe_name,
                        "mime_type": mime_type,
                        "data": binary,
                        "size_bytes": len(binary),
                    })
                    total_bytes += len(binary)
                    replacements[url] = f"[saved media asset: {safe_name}]"
            except (httpx.HTTPError, ValueError, OSError):
                # A remote file that fails the public-address, transport, or size
                # checks remains an ordinary tool result; it is never trusted.
                continue

    return _replace_saved_media_urls(result, replacements), assets
