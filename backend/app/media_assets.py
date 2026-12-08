import base64
import binascii
import mimetypes
import re
from typing import Any


MAX_MEDIA_ASSETS_PER_CALL = 4
MAX_MEDIA_ASSET_BYTES = 24_000_000
MAX_MEDIA_TOTAL_BYTES = 24_000_000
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
