"""Queue runner for the network-isolated FFmpeg media editor."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import time
import uuid
from pathlib import Path


JOBS = Path("/jobs")
MAX_JOB_BYTES = 4_000
MAX_RESULT_BYTES = 16_000
MAX_OUTPUT_BYTES = 128_000_000
POLL_SECONDS = 0.25


def _prepare_directories() -> None:
    for name in ("inbox", "processing", "outbox", "assets"):
        path = JOBS / name
        path.mkdir(parents=True, exist_ok=True)
        os.chown(path, 0, 10001)
        path.chmod(0o770)


def _drop_media_privileges() -> None:
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10002)


async def _execute_unprivileged(job: dict) -> dict:
    timeout = max(30, min(int(job.get("timeout_seconds") or 240), 360))
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "/app/execute.py",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": "/tmp",
            "TMPDIR": "/tmp",
            "PYTHONDONTWRITEBYTECODE": "1",
            "AV_LOG_FORCE_NOCOLOR": "1",
        },
        preexec_fn=_drop_media_privileges,
        start_new_session=True,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(json.dumps(job, separators=(",", ":")).encode("utf-8")),
            timeout=timeout + 10,
        )
    except asyncio.TimeoutError:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
        return {
            "status": "failed",
            "job_id": str(job.get("id") or ""),
            "action": "assemble_film",
            "error": "Media editing exceeded its execution time limit.",
        }
    if len(stdout) > MAX_RESULT_BYTES or len(stderr) > 32_000:
        return {
            "status": "failed",
            "job_id": str(job.get("id") or ""),
            "action": "assemble_film",
            "error": "Media editor process returned oversized diagnostics.",
        }
    if process.returncode != 0:
        return {
            "status": "failed",
            "job_id": str(job.get("id") or ""),
            "action": "assemble_film",
            "error": stderr.decode("utf-8", errors="replace")[:800] or "Media editor process exited unexpectedly.",
        }
    try:
        result = json.loads(stdout.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {
            "status": "failed",
            "job_id": str(job.get("id") or ""),
            "action": "assemble_film",
            "error": "Media editor returned invalid result JSON.",
        }
    if not isinstance(result, dict):
        raise ValueError("Media editor result must be an object.")
    return result


def _write_result(job_id: str, result: dict) -> None:
    payload = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_RESULT_BYTES:
        payload = json.dumps({
            "status": "failed",
            "job_id": job_id,
            "action": "assemble_film",
            "error": "Media editor result exceeded the output size limit.",
        }).encode("utf-8")
    target = JOBS / "outbox" / f"{job_id}.json"
    temporary = JOBS / "outbox" / f".{job_id}.tmp"
    temporary.write_bytes(payload)
    temporary.chmod(0o660)
    temporary.replace(target)


async def _handle_job(job_path: Path) -> None:
    processing_path = JOBS / "processing" / job_path.name
    job: dict = {}
    job_id = ""
    try:
        processing_path.write_bytes(job_path.read_bytes())
        processing_path.chmod(0o660)
        job_path.unlink()
        raw = processing_path.read_bytes()
        if len(raw) > MAX_JOB_BYTES:
            raise ValueError("Media assembly request exceeded its size limit.")
        job = json.loads(raw.decode("utf-8"))
        required_fields = {
            "id", "action", "scene_count", "scene_ranges",
            "soundtrack_extension", "resolution", "fps", "timeout_seconds",
        }
        allowed_fields = (
            required_fields,
            required_fields | {"subtitle_count"},
            required_fields | {"preserve_source_audio"},
            required_fields | {"subtitle_count", "preserve_source_audio"},
        )
        if (
            not isinstance(job, dict)
            or set(job) not in allowed_fields
            or job.get("action") != "assemble_film"
        ):
            raise ValueError("Unsupported media editor job.")
        job.setdefault("subtitle_count", 0)
        job.setdefault("preserve_source_audio", False)
        job_id = str(job.get("id") or "")
        uuid.UUID(job_id)
        result = await _execute_unprivileged(job)
        if result.get("job_id") != job_id or result.get("action") != "assemble_film":
            raise ValueError("Media editor child returned mismatched job metadata.")
        if result.get("status") not in {"passed", "failed"}:
            raise ValueError("Media editor child returned an unsupported status.")
        output_path = JOBS / "outbox" / f"{job_id}.mp4"
        if result.get("status") == "passed":
            if not output_path.is_file() or output_path.stat().st_size > MAX_OUTPUT_BYTES:
                raise ValueError("Media editor output file is missing or oversized.")
    except Exception as exc:
        if not job_id and isinstance(job, dict):
            job_id = str(job.get("id") or "")
            try:
                uuid.UUID(job_id)
            except (TypeError, ValueError):
                job_id = ""
        result = {
            "status": "failed",
            "job_id": job_id,
            "action": "assemble_film",
            "error": " ".join(str(exc).split())[:800],
        }
    if job_id:
        try:
            _write_result(job_id, result)
        except OSError:
            pass
    try:
        processing_path.unlink()
    except OSError:
        pass


async def main() -> None:
    _prepare_directories()
    while True:
        heartbeat = JOBS / "media.heartbeat"
        heartbeat.write_text(str(time.time()), encoding="ascii")
        heartbeat.chmod(0o660)
        jobs = sorted((JOBS / "inbox").glob("*.json"))[:2]
        for path in jobs:
            await _handle_job(path)
        await asyncio.sleep(POLL_SECONDS)


if __name__ == "__main__":
    asyncio.run(main())
