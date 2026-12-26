"""Isolated, bounded local assembly for multi-scene workspace films."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import time
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import WorkspaceAsset


MAX_FILM_SCENES = 12
MAX_SCENE_ASSET_BYTES = 64_000_000
MAX_SCENE_TOTAL_BYTES = 256_000_000
MAX_SOUNDTRACK_BYTES = 64_000_000
MAX_FILM_OUTPUT_BYTES = 128_000_000
MAX_FILM_DURATION_SECONDS = 600
MAX_SUBTITLE_CUES = 200
MAX_SUBTITLE_TEXT_CHARS = 500
MAX_SUBTITLE_DOCUMENT_BYTES = 128_000
ALLOWED_RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080)}
ALLOWED_FPS = {24, 25, 30}
ALLOWED_SOUNDTRACK_TYPES = {
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/aac": ".aac",
    "audio/mp4": ".m4a",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
}


def is_media_assembly_task(task: str) -> bool:
    """Recognize requests for a multi-clip film/video assembly deliverable."""
    value = " ".join(str(task or "").casefold().split())
    media = re.search(r"\b(?:film|movie|video|clip|montage|trailer|documentary)\b", value)
    intent = re.search(
        r"\b(?:create|make|produce|assemble|edit|render|join|combine|stitch|"
        r"concatenate|compile|cut|put together|turn into|build)\b",
        value,
    )
    subtitle_intent = re.search(
        r"\b(?:add|burn|insert|include|generate|create|make|caption|subtitle)\b.{0,80}\b(?:subtitles?|captions?)\b|"
        r"\b(?:caption|subtitle)\b.{0,80}\b(?:film|movie|video|clip|trailer|documentary)\b",
        value,
    )
    return bool(media and (intent or subtitle_intent))


def normalize_scene_ranges(
    scene_ranges: list[dict | None] | None,
    scene_count: int,
) -> list[dict | None]:
    """Validate optional source-clip in/out points, preserving timeline order."""
    if scene_ranges is None:
        return [None] * scene_count
    if not isinstance(scene_ranges, list) or len(scene_ranges) != scene_count:
        raise ValueError("scene_ranges must contain exactly one entry per scene asset.")
    normalized: list[dict | None] = []
    for index, item in enumerate(scene_ranges):
        if item is None:
            normalized.append(None)
            continue
        if not isinstance(item, dict) or set(item) - {"start_seconds", "end_seconds"}:
            raise ValueError(f"Scene range {index + 1} must contain only start_seconds and end_seconds.")
        raw_start = item.get("start_seconds", 0)
        raw_end = item.get("end_seconds")
        if isinstance(raw_start, bool) or not isinstance(raw_start, (int, float)) or not math.isfinite(float(raw_start)):
            raise ValueError(f"Scene range {index + 1} start_seconds must be a finite number.")
        start = float(raw_start)
        if not 0 <= start < MAX_FILM_DURATION_SECONDS:
            raise ValueError(f"Scene range {index + 1} start_seconds must be between 0 and 600.")
        end = None
        if raw_end is not None:
            if isinstance(raw_end, bool) or not isinstance(raw_end, (int, float)) or not math.isfinite(float(raw_end)):
                raise ValueError(f"Scene range {index + 1} end_seconds must be a finite number or null.")
            end = float(raw_end)
            if not start < end <= MAX_FILM_DURATION_SECONDS:
                raise ValueError(f"Scene range {index + 1} end_seconds must be greater than start_seconds and at most 600.")
        normalized.append(
            None if start == 0 and end is None
            else {"start_seconds": start, "end_seconds": end}
        )
    return normalized


def normalize_subtitle_cues(subtitles: list[dict] | None) -> list[dict]:
    """Validate final-timeline subtitle cues and remove FFmpeg/ASS markup control characters."""
    if subtitles is None:
        return []
    if not isinstance(subtitles, list) or len(subtitles) > MAX_SUBTITLE_CUES:
        raise ValueError(f"Provide no more than {MAX_SUBTITLE_CUES} subtitle cues.")
    normalized: list[dict] = []
    previous_start = -1.0
    for index, cue in enumerate(subtitles):
        if not isinstance(cue, dict) or set(cue) != {"start_seconds", "end_seconds", "text"}:
            raise ValueError(f"Subtitle cue {index + 1} must contain start_seconds, end_seconds, and text only.")
        raw_start, raw_end, raw_text = (
            cue.get("start_seconds"), cue.get("end_seconds"), cue.get("text")
        )
        if (
            isinstance(raw_start, bool) or not isinstance(raw_start, (int, float))
            or not math.isfinite(float(raw_start))
            or isinstance(raw_end, bool) or not isinstance(raw_end, (int, float))
            or not math.isfinite(float(raw_end))
        ):
            raise ValueError(f"Subtitle cue {index + 1} timestamps must be finite numbers.")
        start, end = float(raw_start), float(raw_end)
        if not 0 <= start < end <= MAX_FILM_DURATION_SECONDS:
            raise ValueError(f"Subtitle cue {index + 1} must use a positive time range within 600 seconds.")
        if int(round(start * 1000)) >= int(round(end * 1000)):
            raise ValueError(f"Subtitle cue {index + 1} must retain a positive range at millisecond precision.")
        if start < previous_start:
            raise ValueError("Subtitle cues must be ordered by their start time.")
        previous_start = start
        if not isinstance(raw_text, str):
            raise ValueError(f"Subtitle cue {index + 1} text must be a string.")
        text = " ".join(raw_text.split())
        # SRT is handed to libass as a fixed local file. Remove override and
        # markup delimiters so model/user text cannot inject ASS styling.
        text = (
            text.replace("\\", "／")
            .replace("{", "(").replace("}", ")")
            .replace("<", "‹").replace(">", "›")
        )
        if not text or len(text) > MAX_SUBTITLE_TEXT_CHARS:
            raise ValueError(
                f"Subtitle cue {index + 1} text must contain 1 to {MAX_SUBTITLE_TEXT_CHARS} characters."
            )
        normalized.append({
            "start_seconds": start,
            "end_seconds": end,
            "text": text,
        })
    return normalized


def _srt_timestamp(seconds: float) -> str:
    milliseconds = int(round(float(seconds) * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def build_srt_document(subtitles: list[dict]) -> str:
    """Render already-validated timed cues as a UTF-8 SubRip document."""
    blocks = []
    for index, cue in enumerate(subtitles, start=1):
        blocks.append(
            f"{index}\n"
            f"{_srt_timestamp(cue['start_seconds'])} --> {_srt_timestamp(cue['end_seconds'])}\n"
            f"{cue['text']}"
        )
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def _safe_output_name(value: object) -> str:
    name = str(value or "assembled-film.mp4").strip().split("/")[-1].split("\\")[-1]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._") or "assembled-film"
    if not name.lower().endswith(".mp4"):
        name += ".mp4"
    return name[:160]


def _require_mp4_asset(asset: WorkspaceAsset, *, label: str) -> bytes:
    if str(asset.mime_type or "").split(";", 1)[0].strip().lower() != "video/mp4":
        raise ValueError(f"{label} must be a stored MP4 video asset.")
    data = asset.data
    if not isinstance(data, bytes) or not data:
        raise ValueError(f"{label} has no locally stored binary content.")
    if len(data) > MAX_SCENE_ASSET_BYTES:
        raise ValueError(f"{label} exceeds the 64 MB per-scene input limit.")
    if len(data) < 12 or data[4:8] != b"ftyp":
        raise ValueError(f"{label} does not contain a valid MP4 file header.")
    return data


async def assemble_workspace_film(
    session: AsyncSession,
    *,
    agent: object,
    run_id: str,
    scene_asset_ids: list[str],
    soundtrack_asset_id: str | None = None,
    scene_ranges: list[dict | None] | None = None,
    subtitles: list[dict] | None = None,
    preserve_source_audio: bool = False,
    title: str = "Assembled film",
    resolution: str = "1080p",
    fps: int = 24,
) -> dict:
    """Edit one stored MP4 or assemble ordered scenes in a network-isolated FFmpeg worker."""
    if not settings.media_editor_enabled:
        raise RuntimeError("The isolated media editor is disabled or unavailable.")
    if not isinstance(scene_asset_ids, list) or not 1 <= len(scene_asset_ids) <= MAX_FILM_SCENES:
        raise ValueError(f"Provide between 1 and {MAX_FILM_SCENES} scene asset IDs in the required order.")
    normalized_ids: list[str] = []
    for item in scene_asset_ids:
        try:
            normalized_ids.append(str(UUID(str(item))))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Every scene asset ID must be a valid UUID.") from exc
    if len(set(normalized_ids)) != len(normalized_ids):
        raise ValueError("A scene asset may appear only once in a film assembly.")
    if soundtrack_asset_id:
        try:
            soundtrack_asset_id = str(UUID(str(soundtrack_asset_id)))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("The soundtrack asset ID must be a valid UUID.") from exc
    if resolution not in ALLOWED_RESOLUTIONS:
        raise ValueError("Film resolution must be 720p or 1080p.")
    if type(fps) is not int or fps not in ALLOWED_FPS:
        raise ValueError("Film frame rate must be 24, 25, or 30 FPS.")
    if type(preserve_source_audio) is not bool:
        raise ValueError("preserve_source_audio must be a boolean.")
    normalized_scene_ranges = normalize_scene_ranges(scene_ranges, len(normalized_ids))
    normalized_subtitles = normalize_subtitle_cues(subtitles)
    subtitle_document = build_srt_document(normalized_subtitles)
    if len(subtitle_document.encode("utf-8")) > MAX_SUBTITLE_DOCUMENT_BYTES:
        raise ValueError("The generated subtitle document exceeds 128 KB.")

    requested_ids = list(normalized_ids)
    if soundtrack_asset_id:
        requested_ids.append(soundtrack_asset_id)
    records = list((await session.scalars(
        select(WorkspaceAsset).where(WorkspaceAsset.id.in_(requested_ids))
    )).all())
    by_id = {str(item.id): item for item in records}
    if any(item not in by_id for item in requested_ids):
        raise ValueError("One or more requested media assets could not be found in the shared workspace.")
    scenes = [by_id[item] for item in normalized_ids]
    scene_bytes = [_require_mp4_asset(item, label=f"Scene {index + 1}") for index, item in enumerate(scenes)]
    if sum(len(item) for item in scene_bytes) > MAX_SCENE_TOTAL_BYTES:
        raise ValueError("Combined scene inputs exceed the 256 MB film assembly limit.")

    soundtrack = None
    soundtrack_extension = None
    if soundtrack_asset_id:
        audio_asset = by_id[soundtrack_asset_id]
        audio_mime = str(audio_asset.mime_type or "").split(";", 1)[0].strip().lower()
        soundtrack_extension = ALLOWED_SOUNDTRACK_TYPES.get(audio_mime)
        if soundtrack_extension is None:
            raise ValueError("Soundtrack must be MP3, WAV, AAC, M4A, OGG, or FLAC audio.")
        soundtrack = audio_asset.data
        if not isinstance(soundtrack, bytes) or not soundtrack:
            raise ValueError("The selected soundtrack has no locally stored binary content.")
        if len(soundtrack) > MAX_SOUNDTRACK_BYTES:
            raise ValueError("The soundtrack exceeds the 64 MB input limit.")

    root = Path(settings.media_editor_jobs_path).resolve()
    inbox, processing, outbox, assets_root = (
        root / "inbox", root / "processing", root / "outbox", root / "assets"
    )
    if not all(path.is_dir() for path in (inbox, processing, outbox, assets_root)):
        raise RuntimeError("The isolated media editor worker is not mounted or available.")

    job_id = str(uuid4())
    job_dir = (assets_root / job_id).resolve()
    if job_dir.parent != assets_root:
        raise RuntimeError("Invalid media job staging path.")
    job_path = inbox / f"{job_id}.json"
    result_path = outbox / f"{job_id}.json"
    output_path = outbox / f"{job_id}.mp4"
    timeout = max(30, min(int(settings.media_editor_timeout_seconds or 240), 360))
    width, height = ALLOWED_RESOLUTIONS[resolution]
    payload = {
        "id": job_id,
        "action": "assemble_film",
        "scene_count": len(scene_bytes),
        "scene_ranges": normalized_scene_ranges,
        "subtitle_count": len(normalized_subtitles),
        "preserve_source_audio": preserve_source_audio,
        "soundtrack_extension": soundtrack_extension,
        "resolution": resolution,
        "fps": fps,
        "timeout_seconds": timeout,
    }
    try:
        job_dir.mkdir(mode=0o770)
        job_dir.chmod(0o770)
        for index, data in enumerate(scene_bytes):
            path = job_dir / f"scene-{index:03d}.mp4"
            path.write_bytes(data)
            path.chmod(0o660)
        if soundtrack is not None and soundtrack_extension:
            path = job_dir / f"soundtrack{soundtrack_extension}"
            path.write_bytes(soundtrack)
            path.chmod(0o660)
        if subtitle_document:
            path = job_dir / "captions.srt"
            path.write_text(subtitle_document, encoding="utf-8", newline="\n")
            path.chmod(0o660)

        temporary = inbox / f".{job_id}.tmp"
        temporary.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        temporary.chmod(0o660)
        temporary.replace(job_path)

        deadline = time.monotonic() + timeout + 15
        while time.monotonic() < deadline:
            if result_path.is_file():
                if result_path.stat().st_size > 16_000:
                    raise RuntimeError("The media editor returned an oversized job result.")
                try:
                    result = json.loads(result_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise RuntimeError("The media editor returned an invalid result document.") from exc
                if (
                    not isinstance(result, dict)
                    or result.get("job_id") != job_id
                    or result.get("action") != "assemble_film"
                ):
                    raise RuntimeError("Media editor result metadata did not match the submitted job.")
                if result.get("status") != "passed":
                    diagnostic = " ".join(str(result.get("error") or "Video assembly failed.").split())[:800]
                    raise RuntimeError(f"Isolated video assembly failed: {diagnostic}")
                if not output_path.is_file():
                    raise RuntimeError("The media editor did not create the requested MP4 output.")
                if result.get("subtitles_burned_in") is not bool(normalized_subtitles):
                    raise RuntimeError("The media editor subtitle verification did not match the submitted cues.")
                if type(result.get("source_audio_preserved")) is not bool:
                    raise RuntimeError("The media editor did not verify source-audio preservation.")
                if type(result.get("audio_stream_present")) is not bool:
                    raise RuntimeError("The media editor did not verify the output audio stream.")
                if type(result.get("source_audio_mixed_with_soundtrack")) is not bool:
                    raise RuntimeError("The media editor did not verify source-audio mix metadata.")
                if result["source_audio_mixed_with_soundtrack"] and (
                    not result["source_audio_preserved"] or soundtrack is None
                ):
                    raise RuntimeError("The media editor reported an invalid source-audio mix.")
                if (soundtrack is not None or result["source_audio_preserved"]) and not result["audio_stream_present"]:
                    raise RuntimeError("The completed MP4 is missing its requested audio stream.")
                if output_path.stat().st_size > MAX_FILM_OUTPUT_BYTES:
                    raise RuntimeError("The assembled MP4 exceeds the 128 MB output limit.")
                output_data = await asyncio.to_thread(output_path.read_bytes)
                if len(output_data) < 12 or output_data[4:8] != b"ftyp":
                    raise RuntimeError("The media editor output is not a valid MP4 file.")
                duration = float(result.get("duration_seconds") or 0)
                if not 0 < duration <= MAX_FILM_DURATION_SECONDS:
                    raise RuntimeError("The assembled film duration is outside the allowed range.")
                output_asset = WorkspaceAsset(
                    id=str(uuid4()),
                    name=_safe_output_name(title),
                    mime_type="video/mp4",
                    data=output_data,
                    size_bytes=len(output_data),
                    run_id=str(run_id) if run_id else None,
                    agent_id=str(getattr(agent, "id", "") or "") or None,
                    agent_name=str(getattr(agent, "name", "") or "Agent")[:120],
                    integration_name="Isolated FFmpeg media editor",
                )
                session.add(output_asset)
                await session.flush()
                return {
                    "status": "passed",
                    "asset": {
                        "id": output_asset.id,
                        "name": output_asset.name,
                        "mime_type": output_asset.mime_type,
                        "size_bytes": output_asset.size_bytes,
                        "content_endpoint": f"/api/v1/assets/{output_asset.id}/content",
                    },
                    "scene_count": len(scene_bytes),
                    "trimmed_scene_count": int(result.get("trimmed_scene_count") or 0),
                    "scene_ranges": result.get("scene_ranges") or [],
                    "subtitle_count": len(normalized_subtitles),
                    "subtitles_burned_in": bool(result.get("subtitles_burned_in")),
                    "soundtrack_included": soundtrack is not None,
                    "source_audio_preserved": bool(result.get("source_audio_preserved")),
                    "source_audio_mixed_with_soundtrack": bool(result.get("source_audio_mixed_with_soundtrack")),
                    "audio_stream_present": bool(result.get("audio_stream_present")),
                    "duration_seconds": duration,
                    "width": int(result.get("width") or width),
                    "height": int(result.get("height") or height),
                    "fps": fps,
                    "video_codec": str(result.get("video_codec") or "h264"),
                    "verification": {
                        "mp4_container": True,
                        "video_stream": True,
                        "audio_stream": bool(result.get("audio_stream_present")),
                        "source_audio_preserved": bool(result.get("source_audio_preserved")),
                        "source_audio_mixed_with_soundtrack": bool(result.get("source_audio_mixed_with_soundtrack")),
                        "output_size_bytes": len(output_data),
                        "duration_seconds": duration,
                    },
                }
            await asyncio.sleep(0.2)
        raise TimeoutError("The isolated media editor did not return before its job deadline.")
    finally:
        for path in (job_path, result_path, output_path, inbox / f".{job_id}.tmp"):
            try:
                path.unlink()
            except OSError:
                pass
        shutil.rmtree(job_dir, ignore_errors=True)
