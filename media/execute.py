"""Unprivileged FFmpeg worker: fixed local inputs, no network or arbitrary commands."""

from __future__ import annotations

import json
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


def _validate_job(job: object) -> dict[str, Any]:
    required = {
        "id", "action", "scene_count", "soundtrack_extension",
        "resolution", "fps", "timeout_seconds",
    }
    if not isinstance(job, dict) or set(job) != required or job.get("action") != "assemble_film":
        raise ValueError("Unsupported media assembly job.")
    job_id = str(job.get("id") or "")
    uuid.UUID(job_id)
    scene_count = job.get("scene_count")
    if type(scene_count) is not int or not 2 <= scene_count <= MAX_SCENE_COUNT:
        raise ValueError("Film assembly requires 2 to 12 scene assets.")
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
    scene_durations: list[float] = []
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
        scene_durations.append(_duration(probe))
        scene_paths.append(path)

    total_duration = sum(scene_durations)
    if not 0 < total_duration <= MAX_DURATION_SECONDS:
        raise ValueError("Combined film duration exceeds 600 seconds.")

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
    for index in range(job["scene_count"]):
        filters.append(
            f"[{index}:v:0]"
            f"fps={job['fps']},"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v{index}]"
        )
    labels = "".join(f"[v{index}]" for index in range(job["scene_count"]))
    filters.append(f"{labels}concat=n={job['scene_count']}:v=1:a=0[outv]")
    output_map = ["-map", "[outv]"]
    if soundtrack_path is not None:
        filters.append(f"[{job['scene_count']}:a:0]aresample=48000,apad[aout]")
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
    if soundtrack_path is not None:
        command.extend(["-c:a", "aac", "-b:a", "192k", "-shortest"])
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
    if not video or video.get("codec_name") != "h264":
        raise RuntimeError("The final film does not contain the required H.264 video stream.")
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
