"""Unprivileged FFmpeg worker: fixed local inputs, no network or arbitrary commands."""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any


JOBS = Path("/jobs")
MAX_JOB_BYTES = 4_000
MAX_SCENE_COUNT = 12
MAX_SCENE_BYTES = 64_000_000
MAX_TOTAL_SCENE_BYTES = 256_000_000
MAX_SOUNDTRACK_BYTES = 64_000_000
MAX_OUTPUT_BYTES = 128_000_000
MAX_DURATION_SECONDS = 600
MAX_SUBTITLE_CUES = 200
MAX_SUBTITLE_DOCUMENT_BYTES = 128_000
RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080)}
SOUNDTRACK_SUFFIXES = {".mp3", ".wav", ".aac", ".m4a", ".ogg", ".flac"}


def _run(command: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": "/tmp",
            "TMPDIR": "/tmp",
            "AV_LOG_FORCE_NOCOLOR": "1",
        },
        start_new_session=True,
    )


def _probe(path: Path) -> dict[str, Any]:
    result = _run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height",
        "-of", "json", str(path),
    ], 20)
    if result.returncode != 0 or len(result.stdout) > 64_000:
        raise ValueError("A source media file could not be inspected.")
    try:
        payload = json.loads(result.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("A source media file returned invalid probe metadata.") from exc
    return payload if isinstance(payload, dict) else {}


def _duration(payload: dict[str, Any]) -> float:
    try:
        value = float((payload.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError, AttributeError):
        value = 0
    if not 0 < value <= MAX_DURATION_SECONDS:
        raise ValueError("Source media duration is invalid or exceeds the 600-second limit.")
    return value


def _validate_scene_ranges(value: object, scene_count: int) -> list[dict[str, float | None] | None]:
    if not isinstance(value, list) or len(value) != scene_count:
        raise ValueError("Scene ranges must contain exactly one entry per scene.")
    ranges: list[dict[str, float | None] | None] = []
    for index, item in enumerate(value):
        if item is None:
            ranges.append(None)
            continue
        if not isinstance(item, dict) or set(item) - {"start_seconds", "end_seconds"}:
            raise ValueError(f"Scene range {index + 1} has unsupported fields.")
        raw_start = item.get("start_seconds", 0)
        raw_end = item.get("end_seconds")
        if isinstance(raw_start, bool) or not isinstance(raw_start, (int, float)) or not math.isfinite(float(raw_start)):
            raise ValueError(f"Scene range {index + 1} has an invalid start time.")
        start = float(raw_start)
        if not 0 <= start < MAX_DURATION_SECONDS:
            raise ValueError(f"Scene range {index + 1} start time must be between 0 and 600 seconds.")
        end = None
        if raw_end is not None:
            if isinstance(raw_end, bool) or not isinstance(raw_end, (int, float)) or not math.isfinite(float(raw_end)):
                raise ValueError(f"Scene range {index + 1} has an invalid end time.")
            end = float(raw_end)
            if not start < end <= MAX_DURATION_SECONDS:
                raise ValueError(f"Scene range {index + 1} end time must follow its start and not exceed 600 seconds.")
        ranges.append(
            None if start == 0 and end is None
            else {"start_seconds": start, "end_seconds": end}
        )
    return ranges


def _clip_range(
    scene_range: dict[str, float | None] | None,
    source_duration: float,
) -> tuple[float, float]:
    if not math.isfinite(source_duration) or source_duration <= 0:
        raise ValueError("Source scene duration is invalid.")
    start = float((scene_range or {}).get("start_seconds") or 0)
    raw_end = (scene_range or {}).get("end_seconds")
    end = source_duration if raw_end is None else float(raw_end)
    if start >= source_duration:
        raise ValueError("A scene trim starts at or after the end of its source clip.")
    if end > source_duration + 0.05:
        raise ValueError("A scene trim ends beyond the duration of its source clip.")
    end = min(end, source_duration)
    if end <= start:
        raise ValueError("A scene trim must retain a positive duration.")
    return start, end


def _scene_video_filter(
    index: int,
    selected_range: tuple[float, float],
    *,
    fps: int,
    width: int,
    height: int,
) -> str:
    start, end = selected_range
    return (
        f"[{index}:v:0]"
        f"trim=start={start:.6f}:end={end:.6f},"
        f"fps={fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        "setsar=1,format=yuv420p,setpts=PTS-STARTPTS"
    )


def _source_audio_filter(selected_range: tuple[float, float]) -> str:
    """Trim the original audio for a single-clip edit, preserving its timing."""
    start, end = selected_range
    return (
        f"[0:a:0]atrim=start={start:.6f}:end={end:.6f},"
        "aresample=48000,asetpts=PTS-STARTPTS[aout]"
    )


def _should_preserve_source_audio(
    scene_has_audio: list[bool],
    *,
    requested: bool,
    soundtrack_attached: bool,
) -> bool:
    """Keep source audio when explicitly requested, or by default for a silent-music-free single clip."""
    if not scene_has_audio or not any(scene_has_audio):
        return False
    return bool(requested or (len(scene_has_audio) == 1 and scene_has_audio[0] and not soundtrack_attached))


def _scene_audio_filter(
    index: int,
    selected_range: tuple[float, float],
    *,
    duration: float,
    has_audio: bool,
) -> str:
    """Build a time-aligned stereo segment, filling silent clips with silence."""
    duration = max(0.001, float(duration))
    if not has_audio:
        return (
            "anullsrc=r=48000:cl=stereo,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=duration={duration:.6f}[a{index}]"
        )
    start, end = selected_range
    return (
        f"[{index}:a:0]atrim=start={start:.6f}:end={end:.6f},"
        "asetpts=PTS-STARTPTS,aresample=48000,"
        "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"apad,atrim=duration={duration:.6f}[a{index}]"
    )


def _soundtrack_mix_filter(index: int, duration: float) -> str:
    """Mix a low-level background soundtrack with the concatenated scene audio."""
    return (
        f"[{index}:a:0]aresample=48000,"
        "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"volume=0.1584893192,apad,atrim=duration={duration:.6f}[bgm];"
        "[aorig][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
        "alimiter=limit=0.95[aout]"
    )


def _srt_time_seconds(value: str) -> float:
    match = re.fullmatch(r"(\d{2,}):(\d{2}):(\d{2}),(\d{3})", value)
    if match is None:
        raise ValueError("A subtitle document contains an invalid SubRip timestamp.")
    hours, minutes, seconds, milliseconds = (int(item) for item in match.groups())
    if minutes > 59 or seconds > 59:
        raise ValueError("A subtitle document contains an invalid timestamp component.")
    return hours * 3600 + minutes * 60 + seconds + milliseconds / 1000


def _validate_srt_document(
    content: str,
    *,
    expected_count: int,
    film_duration: float,
) -> None:
    if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_SUBTITLE_DOCUMENT_BYTES:
        raise ValueError("The staged subtitle document is missing or exceeds 128 KB.")
    blocks = [item for item in re.split(r"\n\s*\n", content.replace("\r\n", "\n").strip()) if item]
    if len(blocks) != expected_count or not 1 <= expected_count <= MAX_SUBTITLE_CUES:
        raise ValueError("The staged subtitle cue count does not match the job request.")
    previous_start = -1.0
    for index, block in enumerate(blocks, start=1):
        lines = block.splitlines()
        if len(lines) != 3 or lines[0].strip() != str(index):
            raise ValueError("The staged subtitle document has an invalid cue structure.")
        times = re.fullmatch(r"(.+) --> (.+)", lines[1].strip())
        if times is None:
            raise ValueError("The staged subtitle document has an invalid cue time range.")
        start = _srt_time_seconds(times.group(1))
        end = _srt_time_seconds(times.group(2))
        caption = lines[2]
        if (
            start < previous_start
            or not 0 <= start < end
            or end > film_duration + 0.02
            or not caption
            or len(caption) > 500
            or any(char in caption for char in ("{", "}", "<", ">", chr(92)))
            or any(ord(char) < 32 for char in caption)
        ):
            raise ValueError("A staged subtitle cue is out of order, out of range, or contains unsafe markup.")
        previous_start = start


def _subtitle_filter(job_id: str) -> str:
    safe_id = str(uuid.UUID(str(job_id)))
    return (
        f"subtitles=filename=/jobs/assets/{safe_id}/captions.srt:"
        "fontsdir=/usr/share/fonts/truetype/dejavu:charenc=UTF-8"
    )


def _validate_job(job: object) -> dict[str, Any]:
    required = {
        "id", "action", "scene_count", "scene_ranges",
        "soundtrack_extension", "resolution", "fps", "timeout_seconds",
    }
    subtitle_aware = required | {"subtitle_count"}
    audio_aware = required | {"preserve_source_audio"}
    subtitle_audio_aware = required | {"subtitle_count", "preserve_source_audio"}
    if (
        not isinstance(job, dict)
        or set(job) not in (required, subtitle_aware, audio_aware, subtitle_audio_aware)
        or job.get("action") != "assemble_film"
    ):
        raise ValueError("Unsupported media assembly job.")
    job_id = str(job.get("id") or "")
    uuid.UUID(job_id)
    scene_count = job.get("scene_count")
    if type(scene_count) is not int or not 1 <= scene_count <= MAX_SCENE_COUNT:
        raise ValueError("Media editing requires 1 to 12 MP4 scene assets.")
    scene_ranges = _validate_scene_ranges(job.get("scene_ranges"), scene_count)
    subtitle_count = job.get("subtitle_count", 0)
    if type(subtitle_count) is not int or not 0 <= subtitle_count <= MAX_SUBTITLE_CUES:
        raise ValueError("Subtitle count must be between 0 and 200.")
    preserve_source_audio = job.get("preserve_source_audio", False)
    if type(preserve_source_audio) is not bool:
        raise ValueError("preserve_source_audio must be a boolean.")
    resolution = str(job.get("resolution") or "")
    if resolution not in RESOLUTIONS:
        raise ValueError("Unsupported output resolution.")
    fps = job.get("fps")
    if type(fps) is not int or fps not in {24, 25, 30}:
        raise ValueError("Unsupported output frame rate.")
    timeout = job.get("timeout_seconds")
    if type(timeout) is not int or not 30 <= timeout <= 360:
        raise ValueError("Invalid media assembly timeout.")
    extension = job.get("soundtrack_extension")
    if extension is not None and extension not in SOUNDTRACK_SUFFIXES:
        raise ValueError("Unsupported soundtrack file type.")
    return {
        "id": job_id,
        "scene_count": scene_count,
        "scene_ranges": scene_ranges,
        "subtitle_count": subtitle_count,
        "preserve_source_audio": preserve_source_audio,
        "resolution": resolution,
        "fps": fps,
        "timeout_seconds": timeout,
        "soundtrack_extension": extension,
    }


def assemble(job: dict[str, Any]) -> dict[str, Any]:
    job_id = job["id"]
    width, height = RESOLUTIONS[job["resolution"]]
    assets_root = (JOBS / "assets").resolve()
    asset_dir = (assets_root / job_id).resolve()
    if asset_dir.parent != assets_root or not asset_dir.is_dir():
        raise ValueError("The staged media input directory is unavailable.")

    scene_paths: list[Path] = []
    scene_ranges: list[tuple[float, float]] = []
    scene_source_durations: list[float] = []
    scene_durations: list[float] = []
    scene_has_audio: list[bool] = []
    total_scene_bytes = 0
    for index in range(job["scene_count"]):
        path = asset_dir / f"scene-{index:03d}.mp4"
        if not path.is_file():
            raise ValueError(f"Scene input {index + 1} is missing.")
        size = path.stat().st_size
        if size <= 0 or size > MAX_SCENE_BYTES:
            raise ValueError(f"Scene input {index + 1} exceeds its size limit.")
        total_scene_bytes += size
        if total_scene_bytes > MAX_TOTAL_SCENE_BYTES:
            raise ValueError("Combined scene inputs exceed 256 MB.")
        probe = _probe(path)
        streams = probe.get("streams") if isinstance(probe.get("streams"), list) else []
        if not any(isinstance(stream, dict) and stream.get("codec_type") == "video" for stream in streams):
            raise ValueError(f"Scene input {index + 1} has no video stream.")
        scene_has_audio.append(any(
            isinstance(stream, dict) and stream.get("codec_type") == "audio"
            for stream in streams
        ))
        source_duration = _duration(probe)
        selected_range = _clip_range(job["scene_ranges"][index], source_duration)
        scene_ranges.append(selected_range)
        scene_source_durations.append(source_duration)
        scene_durations.append(selected_range[1] - selected_range[0])
        scene_paths.append(path)

    total_duration = sum(scene_durations)
    if not 0 < total_duration <= MAX_DURATION_SECONDS:
        raise ValueError("Combined film duration exceeds 600 seconds.")

    subtitle_path = None
    if job["subtitle_count"]:
        subtitle_path = asset_dir / "captions.srt"
        if not subtitle_path.is_file() or subtitle_path.stat().st_size > MAX_SUBTITLE_DOCUMENT_BYTES:
            raise ValueError("The staged subtitle file is missing or oversized.")
        subtitle_content = subtitle_path.read_text(encoding="utf-8")
        _validate_srt_document(
            subtitle_content,
            expected_count=job["subtitle_count"],
            film_duration=total_duration,
        )

    inputs: list[str] = []
    for path in scene_paths:
        inputs.extend(["-i", str(path)])
    soundtrack_path = None
    extension = job["soundtrack_extension"]
    if extension:
        soundtrack_path = asset_dir / f"soundtrack{extension}"
        if not soundtrack_path.is_file() or soundtrack_path.stat().st_size > MAX_SOUNDTRACK_BYTES:
            raise ValueError("The staged soundtrack is missing or exceeds 64 MB.")
        audio_probe = _probe(soundtrack_path)
        streams = audio_probe.get("streams") if isinstance(audio_probe.get("streams"), list) else []
        if not any(isinstance(stream, dict) and stream.get("codec_type") == "audio" for stream in streams):
            raise ValueError("The selected soundtrack has no audio stream.")
        inputs.extend(["-i", str(soundtrack_path)])

    filters = []
    for index, selected_range in enumerate(scene_ranges):
        filters.append(
            _scene_video_filter(
                index,
                selected_range,
                fps=job["fps"],
                width=width,
                height=height,
            )
            + f"[v{index}]"
        )
    if job["scene_count"] == 1:
        filters.append("[v0]null[outv]")
    else:
        labels = "".join(f"[v{index}]" for index in range(job["scene_count"]))
        filters.append(f"{labels}concat=n={job['scene_count']}:v=1:a=0[outv]")
    video_output_label = "[outv]"
    if subtitle_path is not None:
        filters.append(f"[outv]{_subtitle_filter(job_id)}[captionedv]")
        video_output_label = "[captionedv]"
    output_map = ["-map", video_output_label]
    source_audio_preserved = _should_preserve_source_audio(
        scene_has_audio,
        requested=job["preserve_source_audio"],
        soundtrack_attached=soundtrack_path is not None,
    )
    if source_audio_preserved:
        audio_labels = []
        for index, selected_range in enumerate(scene_ranges):
            label = f"[a{index}]"
            filters.append(
                _scene_audio_filter(
                    index,
                    selected_range,
                    duration=scene_durations[index],
                    has_audio=scene_has_audio[index],
                )
            )
            audio_labels.append(label)
        filters.append(
            "".join(audio_labels)
            + f"concat=n={job['scene_count']}:v=0:a=1[aorig]"
        )
        if soundtrack_path is not None:
            soundtrack_index = job["scene_count"]
            filters.append(_soundtrack_mix_filter(soundtrack_index, total_duration))
        else:
            filters.append("[aorig]anull[aout]")
        output_map.extend(["-map", "[aout]"])
    elif soundtrack_path is not None:
        soundtrack_index = job["scene_count"]
        filters.append(
            f"[{soundtrack_index}:a:0]aresample=48000,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad,atrim=duration={total_duration:.6f}[aout]"
        )
        output_map.extend(["-map", "[aout]"])
    else:
        output_map.extend(["-an"])

    output_path = JOBS / "outbox" / f"{job_id}.mp4"
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-protocol_whitelist", "file,pipe",
        *inputs,
        "-filter_complex", ";".join(filters),
        *output_map,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", str(job["fps"]),
        "-movflags", "+faststart", "-threads", "2",
    ]
    if soundtrack_path is not None or source_audio_preserved:
        command.extend(["-c:a", "aac", "-b:a", "192k"])
    if soundtrack_path is not None:
        command.append("-shortest")
    command.append(str(output_path))
    result = _run(command, job["timeout_seconds"])
    if result.returncode != 0:
        diagnostic = " ".join(result.stderr.decode("utf-8", errors="replace").split())[:600]
        raise RuntimeError("FFmpeg could not assemble the film: " + (diagnostic or "unknown codec error"))
    if not output_path.is_file() or not 12 <= output_path.stat().st_size <= MAX_OUTPUT_BYTES:
        raise RuntimeError("The final MP4 is missing or exceeds the 128 MB output limit.")
    with output_path.open("rb") as stream:
        if stream.read(8)[4:8] != b"ftyp":
            raise RuntimeError("The final output does not have an MP4 container signature.")
    final_probe = _probe(output_path)
    final_streams = final_probe.get("streams") if isinstance(final_probe.get("streams"), list) else []
    video = next((
        stream for stream in final_streams
        if isinstance(stream, dict) and stream.get("codec_type") == "video"
    ), None)
    audio_present = any(
        isinstance(stream, dict) and stream.get("codec_type") == "audio"
        for stream in final_streams
    )
    if not video or video.get("codec_name") != "h264":
        raise RuntimeError("The final film does not contain the required H.264 video stream.")
    if (source_audio_preserved or soundtrack_path is not None) and not audio_present:
        raise RuntimeError("The final MP4 is missing the requested audio stream.")
    duration = _duration(final_probe)
    if duration > total_duration + 2:
        raise RuntimeError("The final film duration does not match its scene inputs.")
    return {
        "status": "passed",
        "job_id": job_id,
        "action": "assemble_film",
        "duration_seconds": round(duration, 3),
        "width": int(video.get("width") or width),
        "height": int(video.get("height") or height),
        "fps": job["fps"],
        "video_codec": "h264",
        "size_bytes": output_path.stat().st_size,
        "scene_count": job["scene_count"],
        "subtitles_burned_in": subtitle_path is not None,
        "subtitle_count": job["subtitle_count"],
        "source_audio_preserved": source_audio_preserved,
        "source_audio_mixed_with_soundtrack": bool(source_audio_preserved and soundtrack_path is not None),
        "audio_stream_present": audio_present,
        "trimmed_scene_count": sum(
            start > 0 or end < source_duration
            for (start, end), source_duration in zip(scene_ranges, scene_source_durations)
        ),
        "scene_ranges": [
            {"start_seconds": start, "end_seconds": end}
            for start, end in scene_ranges
        ],
        "soundtrack_included": soundtrack_path is not None,
    }


def main() -> None:
    raw = sys.stdin.buffer.read(MAX_JOB_BYTES + 1)
    job_id = ""
    try:
        if len(raw) > MAX_JOB_BYTES:
            raise ValueError("Media assembly request exceeded the size limit.")
        job = _validate_job(json.loads(raw.decode("utf-8")))
        job_id = job["id"]
        result = assemble(job)
    except Exception as exc:
        result = {
            "status": "failed",
            "job_id": job_id,
            "action": "assemble_film",
            "error": " ".join(str(exc).split())[:800],
        }
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
