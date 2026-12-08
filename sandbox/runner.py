import asyncio
import json
import os
import signal
import tempfile
import time
import uuid
import sys
from pathlib import Path, PurePosixPath

JOBS = Path("/jobs")
INBOX = JOBS / "inbox"
PROCESSING = JOBS / "processing"
OUTBOX = JOBS / "outbox"

MAX_JOB_BYTES = 4_000_000
MAX_FILES = 100
MAX_FILE_BYTES = 300_000
MAX_TOTAL_BYTES = 3_000_000
MAX_OUTPUT_BYTES = 48_000
DEFAULT_TIMEOUT = 35
ACTIONS = {
    "python_compile",
    "python_tests",
    "python_run",
    "node_check",
    "node_run",
    "npm_build",
}


def _safe_relative_path(raw: object) -> PurePosixPath:
    if not isinstance(raw, str) or not raw or len(raw) > 240:
        raise ValueError("Invalid source file path.")
    if "\x00" in raw or "\\" in raw or ":" in raw or raw.startswith(("/", "~")):
        raise ValueError("Source file path is not a safe relative POSIX path.")
    path = PurePosixPath(raw)
    if any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError("Source file path contains an unsafe path segment.")
    lowered = [part.lower() for part in path.parts]
    if any(
        part in {".git", "node_modules", "__pycache__", ".venv", "venv"}
        or part == ".env"
        or part.startswith(".env.")
        for part in lowered
    ):
        raise ValueError("Source file path references a blocked secret or cache directory.")
    basename = lowered[-1]
    if (
        basename in {
            "id_rsa", "id_ed25519", "credentials.json", "secrets.json",
            ".npmrc", ".pypirc", ".netrc", ".htpasswd", "auth.json",
        }
        or basename.endswith((".pem", ".key", ".p12", ".pfx", ".keystore"))
    ):
        raise ValueError("Private credential files cannot be executed in the sandbox.")
    return path


def _write_product_files(workdir: Path, files: object, uid: int, gid: int) -> None:
    if not isinstance(files, dict) or not files or len(files) > MAX_FILES:
        raise ValueError("The product source bundle must contain 1 to 100 files.")
    total = 0
    directories: set[Path] = {workdir}
    checked: list[tuple[Path, str]] = []
    for raw_path, content in files.items():
        relative = _safe_relative_path(raw_path)
        if not isinstance(content, str):
            raise ValueError("Product file contents must be UTF-8 text.")
        encoded_size = len(content.encode("utf-8"))
        if encoded_size > MAX_FILE_BYTES:
            raise ValueError(f"Product file '{raw_path}' exceeds the per-file size limit.")
        total += encoded_size
        if total > MAX_TOTAL_BYTES:
            raise ValueError("Product source bundle exceeds the total size limit.")
        target = workdir.joinpath(*relative.parts)
        if not target.resolve().is_relative_to(workdir):
            raise ValueError("Product file path escaped the temporary workspace.")
        checked.append((target, content))
        parent = target.parent
        while parent != workdir and parent not in directories:
            directories.add(parent)
            parent = parent.parent

    for directory in sorted(directories, key=lambda item: len(item.parts)):
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o700)
    for target, content in checked:
        target.write_text(content, encoding="utf-8")
        target.chmod(0o600)


def _command(job: dict, root: Path) -> list[str]:
    action = job.get("action")
    if action == "python_compile":
        return ["/usr/local/bin/python", "-m", "compileall", "-q", "."]
    if action == "python_tests":
        return ["/usr/local/bin/python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if action == "npm_build":
        package_file = root / "package.json"
        if not package_file.is_file():
            raise ValueError("npm_build requires a package.json file.")
        try:
            package = json.loads(package_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("npm_build requires a valid package.json file.") from exc
        if not isinstance(package, dict) or not isinstance(package.get("scripts"), dict):
            raise ValueError("npm_build requires a package.json with a build script.")
        if not isinstance(package["scripts"].get("build"), str):
            raise ValueError("npm_build requires a package.json with a build script.")
        return ["/usr/bin/npm", "run", "build", "--offline"]
    if action in {"python_run", "node_check", "node_run"}:
        raw_path = job.get("path")
        relative = _safe_relative_path(raw_path)
        target = root.joinpath(*relative.parts)
        if not target.is_file() or target.is_symlink():
            raise ValueError("The selected entry file does not exist in this product.")
        if action in {"python_run"}:
            if target.suffix.lower() != ".py":
                raise ValueError("python_run requires a .py entry file.")
            return ["/usr/local/bin/python", str(target)]
        if target.suffix.lower() not in {".js", ".mjs", ".cjs"}:
            raise ValueError("Node actions require a .js, .mjs, or .cjs entry file.")
        if action == "node_check":
            return ["/usr/bin/node", "--check", str(target)]
        return ["/usr/bin/node", str(target)]
    raise ValueError("Unsupported sandbox action.")


def _limits(uid: int, gid: int):
    def apply() -> None:
        import resource

        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
        resource.setrlimit(resource.RLIMIT_CPU, (25, 25))
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024 * 1024, 32 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        resource.setrlimit(resource.RLIMIT_NPROC, (48, 48))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.umask(0o077)
    return apply


async def _read_limited(stream: asyncio.StreamReader) -> bytes:
    collected = bytearray()
    while True:
        chunk = await stream.read(8192)
        if not chunk:
            return bytes(collected)
        collected.extend(chunk)
        if len(collected) > MAX_OUTPUT_BYTES:
            raise ValueError("Program output exceeded the 48 KB limit.")


async def _execute_job_as_current_user(job: dict) -> dict:
    """Run in a child already demoted to its per-job UID and GID."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="product-check-", dir="/tmp") as temporary:
        workdir = Path(temporary)
        workdir.chmod(0o700)
        _write_product_files(workdir, job.get("files"), os.getuid(), os.getgid())
        command = _command(job, workdir)
        environment = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(workdir),
            "TMPDIR": "/tmp",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PIP_NO_INDEX": "1",
            "PIP_CONFIG_FILE": "/dev/null",
            "npm_config_cache": str(workdir / ".npm-cache"),
            "npm_config_userconfig": "/dev/null",
            "npm_config_offline": "true",
            "npm_config_update_notifier": "false",
            "NODE_OPTIONS": "--max-old-space-size=384",
            "CI": "1",
        }
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(workdir),
            env=environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        stdout_task = asyncio.create_task(_read_limited(process.stdout))
        stderr_task = asyncio.create_task(_read_limited(process.stderr))
        try:
            stdout, stderr, exit_code = await asyncio.wait_for(
                asyncio.gather(stdout_task, stderr_task, process.wait()),
                timeout=max(1, min(int(job.get("timeout_seconds") or DEFAULT_TIMEOUT), 45)),
            )
            return {
                "exit_code": exit_code,
                "status": "passed" if exit_code == 0 else "failed",
                "stdout": stdout.decode("utf-8", errors="replace"),
                "stderr": stderr.decode("utf-8", errors="replace"),
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        except asyncio.TimeoutError:
            status = "timed_out"
            message = "Execution exceeded the sandbox time limit."
        except ValueError as exc:
            status = "output_limit"
            message = str(exc)
        finally:
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()
            for task in (stdout_task, stderr_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

        return {
            "exit_code": process.returncode,
            "status": status,
            "stdout": "",
            "stderr": message,
            "duration_ms": int((time.monotonic() - started) * 1000),
        }


async def _run_process(job: dict, uid: int, gid: int, timeout: int) -> dict:
    """Launch a separate Python helper that creates its workspace after UID demotion."""
    started = time.monotonic()
    environment = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/tmp",
        "TMPDIR": "/tmp",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PIP_NO_INDEX": "1",
        "PIP_CONFIG_FILE": "/dev/null",
        "npm_config_userconfig": "/dev/null",
        "npm_config_offline": "true",
        "npm_config_update_notifier": "false",
        "CI": "1",
    }
    process = await asyncio.create_subprocess_exec(
        "/usr/local/bin/python",
        "/runner.py",
        "--execute-job",
        cwd="/tmp",
        env=environment,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
        preexec_fn=_limits(uid, gid),
    )
    request = json.dumps(job, ensure_ascii=False).encode("utf-8")
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(request),
            timeout=max(1, min(timeout, 45)) + 5,
        )
        if len(stdout) > (MAX_OUTPUT_BYTES * 2) + 4_000 or len(stderr) > 2_000:
            return {
                "exit_code": process.returncode,
                "status": "output_limit",
                "stdout": "",
                "stderr": "Sandbox helper returned oversized output.",
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        if process.returncode != 0:
            return {
                "exit_code": process.returncode,
                "status": "failed",
                "stdout": "",
                "stderr": stderr.decode("utf-8", errors="replace")[:1_000]
                or "Sandbox helper exited unexpectedly.",
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        try:
            result = json.loads(stdout.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {
                "exit_code": process.returncode,
                "status": "failed",
                "stdout": "",
                "stderr": "Sandbox helper returned an invalid result.",
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        if not isinstance(result, dict):
            raise ValueError("Sandbox helper result must be a JSON object.")
        return result
    except asyncio.TimeoutError:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
        return {
            "exit_code": process.returncode,
            "status": "timed_out",
            "stdout": "",
            "stderr": "Execution exceeded the sandbox time limit.",
            "duration_ms": int((time.monotonic() - started) * 1000),
        }


def _write_result(job_id: str, result: dict) -> None:
    destination = OUTBOX / f"{job_id}.json"
    temporary = OUTBOX / f".{job_id}.{uuid.uuid4().hex}.tmp"
    temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    temporary.chmod(0o660)
    temporary.replace(destination)


async def _handle_job(job_path: Path) -> None:
    processing_path = PROCESSING / job_path.name
    try:
        job = json.loads(processing_path.read_text(encoding="utf-8"))
        job_id = str(job.get("id") or "")
        uuid.UUID(job_id)
        if len(processing_path.read_bytes()) > MAX_JOB_BYTES:
            raise ValueError("Sandbox job exceeded the request size limit.")
        if job.get("action") not in ACTIONS:
            raise ValueError("Unsupported sandbox action.")
        uid = 20_000 + (uuid.UUID(job_id).int % 40_000)
        gid = uid
        result = await _run_process(
            job,
            uid,
            gid,
            int(job.get("timeout_seconds") or DEFAULT_TIMEOUT),
        )
        result.update({
            "job_id": job_id,
            "action": job["action"],
        })
    except Exception as exc:
        result = {
            "job_id": str(job.get("id") or "") if "job" in locals() else "",
            "action": str(job.get("action") or "") if "job" in locals() else "",
            "status": "rejected",
            "exit_code": None,
            "stdout": "",
            "stderr": str(exc)[:1000],
            "duration_ms": 0,
        }
    job_id = str(job.get("id") or "") if "job" in locals() else ""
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
    for directory in (INBOX, PROCESSING, OUTBOX):
        directory.mkdir(parents=True, exist_ok=True)
    # A worker restart kills its child processes; requeue any claimed jobs so
    # the backend can receive a deterministic result instead of waiting forever.
    for interrupted in PROCESSING.glob("*.json"):
        try:
            interrupted.replace(INBOX / interrupted.name)
        except FileNotFoundError:
            continue
    heartbeat = JOBS / "runner.heartbeat"
    active_jobs: set[asyncio.Task] = set()
    while True:
        heartbeat.touch()
        for job_path in sorted(INBOX.glob("*.json")):
            if len(active_jobs) >= 2:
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


async def execute_job_cli() -> None:
    try:
        raw = sys.stdin.buffer.read(MAX_JOB_BYTES + 1)
        if len(raw) > MAX_JOB_BYTES:
            raise ValueError("Sandbox job exceeded the request size limit.")
        job = json.loads(raw.decode("utf-8"))
        if not isinstance(job, dict) or job.get("action") not in ACTIONS:
            raise ValueError("Unsupported sandbox job.")
        result = await _execute_job_as_current_user(job)
    except Exception as exc:
        result = {
            "exit_code": None,
            "status": "rejected",
            "stdout": "",
            "stderr": str(exc)[:1_000],
            "duration_ms": 0,
        }
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["--execute-job"]:
        asyncio.run(execute_job_cli())
    else:
        asyncio.run(main())
