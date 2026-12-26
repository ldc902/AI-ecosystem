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
INBOX = JOBS / "inbox"
PROCESSING = JOBS / "processing"
OUTBOX = JOBS / "outbox"
MAX_JOB_BYTES = 8_000
MAX_CHILD_OUTPUT_BYTES = 200_000
MAX_TIMEOUT_SECONDS = 25
BROWSER_UID = 20_000
BROWSER_GID = 20_000


def _write_result(job_id: str, result: dict) -> None:
    destination = OUTBOX / f"{job_id}.json"
    temporary = OUTBOX / f".{job_id}.{uuid.uuid4().hex}.tmp"
    temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    temporary.chmod(0o660)
    temporary.replace(destination)


def _drop_browser_privileges() -> None:
    os.setgroups([])
    os.setgid(BROWSER_GID)
    os.setuid(BROWSER_UID)


async def _execute_in_unprivileged_browser(job: dict) -> dict:
    timeout = max(5, min(int(job.get("timeout_seconds") or 20), MAX_TIMEOUT_SECONDS))
    child_payload = {
        "id": job["id"],
        "action": "open_public_page",
        "url": job["url"],
        "timeout_seconds": timeout,
        "max_text_chars": max(1_000, min(int(job.get("max_text_chars") or 30_000), 30_000)),
        "steps": job.get("steps") or [],
    }
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "/app/execute.py",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": "/tmp",
            "TMPDIR": "/tmp",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PLAYWRIGHT_BROWSERS_PATH": "/ms-playwright",
        },
        preexec_fn=_drop_browser_privileges,
        start_new_session=True,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(json.dumps(child_payload).encode("utf-8")),
            timeout=timeout + 5,
        )
    except asyncio.TimeoutError:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
        return {
            "status": "timed_out",
            "title": "",
            "final_url": "",
            "text": "",
            "links": [],
            "error": "Browser execution exceeded its time limit.",
        }
    if len(stdout) > MAX_CHILD_OUTPUT_BYTES or len(stderr) > 32_000:
        return {
            "status": "failed",
            "title": "",
            "final_url": "",
            "text": "",
            "links": [],
            "error": "Browser process returned oversized output.",
        }
    if process.returncode != 0:
        return {
            "status": "failed",
            "title": "",
            "final_url": "",
            "text": "",
            "links": [],
            "error": stderr.decode("utf-8", errors="replace")[:500]
            or "Browser process exited unexpectedly.",
        }
    try:
        result = json.loads(stdout.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {
            "status": "failed",
            "title": "",
            "final_url": "",
            "text": "",
            "links": [],
            "error": "Browser process returned invalid JSON.",
        }
    if not isinstance(result, dict):
        raise ValueError("Browser result must be an object.")
    return result


async def _handle_job(job_path: Path) -> None:
    processing_path = PROCESSING / job_path.name
    job = {}
    try:
        raw = processing_path.read_bytes()
        if len(raw) > MAX_JOB_BYTES:
            raise ValueError("Browser job exceeded the request size limit.")
        job = json.loads(raw.decode("utf-8"))
        if (
            not isinstance(job, dict)
            or not {"id", "action", "url", "timeout_seconds", "max_text_chars"}.issubset(job)
            or set(job) - {"id", "action", "url", "timeout_seconds", "max_text_chars", "steps"}
            or job.get("action") != "open_public_page"
        ):
            raise ValueError("Unsupported browser job.")
        job_id = str(job.get("id") or "")
        uuid.UUID(job_id)
        result = await _execute_in_unprivileged_browser(job)
        if result.get("job_id") not in (None, "", job_id):
            raise ValueError("Browser child returned a mismatched job id.")
        if result.get("action") not in (None, "", "open_public_page"):
            raise ValueError("Browser child returned a mismatched action.")
        result.update({"job_id": job_id, "action": "open_public_page"})
        if result.get("status") not in {"passed", "failed", "rejected", "timed_out"}:
            raise ValueError("Browser child returned an unsupported status.")
    except Exception as exc:
        result = {
            "job_id": str(job.get("id") or "") if isinstance(job, dict) else "",
            "action": "open_public_page",
            "status": "rejected",
            "title": "",
            "final_url": "",
            "text": "",
            "links": [],
            "steps": [],
            "controls": [],
            "error": str(exc)[:500],
        }
    job_id = str(job.get("id") or "") if isinstance(job, dict) else ""
    try:
        uuid.UUID(job_id)
        _write_result(job_id, result)
    except (ValueError, OSError):
        pass
    try:
        processing_path.unlink()
    except OSError:
        pass


async def main() -> None:
    # Backend runs as UID/GID 10001. Keep the queue writable by that
    # service group while protecting it from the unprivileged Chromium child.
    os.chown(JOBS, 0, 10001)
    JOBS.chmod(0o770)
    for directory in (INBOX, PROCESSING, OUTBOX):
        directory.mkdir(parents=True, exist_ok=True, mode=0o770)
        os.chown(directory, 0, 10001)
        directory.chmod(0o770)
    (JOBS / "browser.heartbeat").touch()
    # Recover jobs claimed by a worker that stopped unexpectedly.
    for interrupted in PROCESSING.glob("*.json"):
        try:
            interrupted.replace(INBOX / interrupted.name)
        except FileNotFoundError:
            continue
    active_jobs: set[asyncio.Task] = set()
    heartbeat = JOBS / "browser.heartbeat"
    while True:
        heartbeat.touch()
        for job_path in sorted(INBOX.glob("*.json")):
            if len(active_jobs) >= 1:
                break
            try:
                claimed = PROCESSING / job_path.name
                job_path.replace(claimed)
            except FileNotFoundError:
                continue
            task = asyncio.create_task(_handle_job(job_path))
            active_jobs.add(task)
            task.add_done_callback(active_jobs.discard)
        await asyncio.sleep(0.2)


if __name__ == "__main__":
    asyncio.run(main())
