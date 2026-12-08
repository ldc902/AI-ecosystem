import asyncio
import json
import os
import time
from pathlib import Path
from uuid import uuid4

from app.config import settings
from app.products import validate_product_files


MAX_JOB_FILE_BYTES = 4_000_000
MAX_RESULT_FILE_BYTES = 120_000
SUPPORTED_ACTIONS = {
    "python_compile",
    "python_tests",
    "python_run",
    "node_check",
    "node_run",
    "npm_build",
}


async def run_product_sandbox(
    files: dict[str, str],
    action: str,
    path: str | None = None,
) -> dict:
    """Submit a constrained project check to the network-disabled worker container."""
    if not settings.sandbox_enabled:
        raise RuntimeError("The isolated product sandbox is disabled.")
    if action not in SUPPORTED_ACTIONS:
        raise ValueError("Unsupported product check action.")

    safe_files = validate_product_files(files)
    root = Path(settings.sandbox_jobs_path).resolve()
    inbox = root / "inbox"
    outbox = root / "outbox"
    if not inbox.is_dir() or not outbox.is_dir():
        raise RuntimeError("The isolated sandbox worker is not mounted or available.")

    job_id = str(uuid4())
    payload = {
        "id": job_id,
        "action": action,
        "path": path,
        "files": safe_files,
        "timeout_seconds": max(5, min(settings.sandbox_timeout_seconds, 45)),
    }
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_JOB_FILE_BYTES:
        raise ValueError("Product check request exceeds the sandbox job size limit.")

    request_path = inbox / f"{job_id}.json"
    temporary = inbox / f".{job_id}.tmp"
    try:
        temporary.write_bytes(encoded)
        temporary.chmod(0o660)
        temporary.replace(request_path)
    except OSError as exc:
        for candidate in (temporary, request_path):
            try:
                candidate.unlink()
            except OSError:
                pass
        raise RuntimeError("Could not submit the project to the isolated sandbox worker.") from exc

    result_path = outbox / f"{job_id}.json"
    deadline = time.monotonic() + payload["timeout_seconds"] + 12
    try:
        while time.monotonic() < deadline:
            if result_path.is_file():
                if result_path.stat().st_size > MAX_RESULT_FILE_BYTES:
                    raise RuntimeError("Sandbox worker returned an oversized result.")
                try:
                    result = json.loads(result_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise RuntimeError("Sandbox worker returned an invalid result.") from exc
                if (
                    not isinstance(result, dict)
                    or result.get("job_id") != job_id
                    or result.get("action") != action
                ):
                    raise RuntimeError("Sandbox worker result did not match the submitted job.")
                allowed_statuses = {"passed", "failed", "rejected", "timed_out", "output_limit"}
                if result.get("status") not in allowed_statuses:
                    raise RuntimeError("Sandbox worker returned an unsupported execution status.")
                for field in ("stdout", "stderr"):
                    value = result.get(field, "")
                    if not isinstance(value, str) or len(value.encode("utf-8")) > 48_000:
                        raise RuntimeError("Sandbox worker returned an invalid execution log.")
                return result
            await asyncio.sleep(0.2)
        raise TimeoutError("The isolated sandbox worker did not return before the job deadline.")
    finally:
        for candidate in (request_path, result_path, temporary):
            try:
                candidate.unlink()
            except OSError:
                pass
