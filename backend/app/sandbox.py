import asyncio
import json
import os
import time
from pathlib import Path
import re
import uuid
from uuid import uuid4

from app.config import settings
from app.products import validate_product_files


MAX_JOB_FILE_BYTES = 4_000_000
MAX_RESULT_FILE_BYTES = 120_000
MAX_GIT_RESULT_FILE_BYTES = 4_000_000
MAX_POWERSHELL_RESULT_FILE_BYTES = 8_000_000
MAX_POWERSHELL_SCRIPT_BYTES = 32_000
SUPPORTED_GIT_ACTIONS = {
    "git_init", "git_status", "git_branches", "git_branch_create",
    "git_branch_switch", "git_add", "git_unstage", "git_commit",
    "git_log", "git_diff", "git_show", "git_merge", "git_merge_abort",
    "git_rebase", "git_rebase_continue", "git_rebase_abort",
    "git_cherry_pick", "git_cherry_pick_continue", "git_cherry_pick_abort",
    "git_revert", "git_revert_continue", "git_revert_abort", "git_stash_push", "git_stash_list", "git_stash_apply",
    "git_tags", "git_tag_create",
}
SUPPORTED_ACTIONS = {
    "python_compile",
    "python_tests",
    "python_run",
    "node_check",
    "node_run",
    "npm_build",
    "powershell_run",
    "html_check",
    "node_dependency_check",
    "openapi_check",
    "document_check",
    "api_smoke_test",
}


async def run_product_sandbox(
    files: dict[str, str],
    action: str,
    path: str | None = None,
    *,
    script: str | None = None,
    timeout_seconds: int | None = None,
) -> dict:
    """Submit a constrained project check to the network-disabled worker container."""
    if not settings.sandbox_enabled:
        raise RuntimeError("The isolated product sandbox is disabled.")
    if action not in SUPPORTED_ACTIONS:
        raise ValueError("Unsupported product check action.")
    if action == "powershell_run":
        if not isinstance(script, str) or not script.strip():
            raise ValueError("A non-empty PowerShell script is required.")
        if len(script.encode("utf-8")) > MAX_POWERSHELL_SCRIPT_BYTES:
            raise ValueError("PowerShell scripts are limited to 32 KB.")
    elif script is not None:
        raise ValueError("Scripts are accepted only for the PowerShell sandbox action.")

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
        "timeout_seconds": max(
            5,
            min(
                int(timeout_seconds or settings.sandbox_timeout_seconds),
                int(settings.sandbox_timeout_seconds or 45),
                45,
            ),
        ),
    }
    if action == "powershell_run":
        payload["script"] = script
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
                result_limit = (
                    MAX_POWERSHELL_RESULT_FILE_BYTES
                    if action == "powershell_run"
                    else MAX_RESULT_FILE_BYTES
                )
                if result_path.stat().st_size > result_limit:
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
                if action == "powershell_run":
                    returned_files = result.get("files")
                    if not isinstance(returned_files, dict):
                        raise RuntimeError("PowerShell sandbox did not return its updated workspace.")
                    try:
                        result["files"] = validate_product_files(returned_files)
                    except ValueError as exc:
                        raise RuntimeError("PowerShell sandbox returned an unsafe workspace.") from exc
                    if sum(len(value.encode("utf-8")) for value in result["files"].values()) > 3_000_000:
                        raise RuntimeError("PowerShell sandbox returned an oversized workspace.")
                return result
            await asyncio.sleep(0.2)
        raise TimeoutError("The isolated sandbox worker did not return before the job deadline.")
    finally:
        for candidate in (request_path, result_path, temporary):
            try:
                candidate.unlink()
            except OSError:
                pass



def git_stage_all_matches_task(query: str) -> bool:
    """Stage every product file only when the user explicitly asks for that scope."""
    task = " ".join(str(query or "").lower().split())
    return bool(re.search(
        r"\b(?:stage|add)\s+all\b|\ball\s+(?:changed\s+)?files\b|\ball\s+product\s+files\b",
        task,
    ))


def git_operation_matches_task(query: str, operation: str) -> bool:
    """Allow safe local Git lifecycle automation for coding tasks; gate advanced history changes."""
    task = " ".join(str(query or "").lower().split())
    if not task:
        return False

    read_only = {
        "git_status", "git_branches", "git_log", "git_diff",
        "git_show", "git_tags", "git_stash_list",
    }
    if operation in read_only:
        return True

    patterns = {
        "git_init": r"(?:git\s+init\b|initiali[sz]e\s+(?:a\s+)?git(?:\s+repository)?\b|start\s+(?:a\s+)?git\s+(?:repo|repository)\b)",
        "git_branch_create": r"(?:create|make|start)\b.{0,50}\bbranch\b",
        "git_branch_switch": r"(?:switch|checkout)\b.{0,50}\bbranch\b|change\s+branch\b",
        "git_add": r"(?:git\s+add\b|stage\s+all\s+(?:files|changes|paths)\b|add\s+all\s+(?:files|changes)\b|stage\s+(?:the\s+)?(?:changed\s+)?(?:files|changes|paths)\b|add\s+(?:the\s+)?(?:files|changes)\s+to\s+(?:the\s+)?staging\b)",
        "git_unstage": r"(?:git\s+restore\s+--staged\b|unstage\b)",
        "git_commit": r"(?:git\s+commit\b|commit\s+(?:the\s+)?(?:staged\s+)?(?:changes|files|work|updates)\b)",
        "git_merge": r"(?:git\s+merge\b|merge\b.{0,50}\b(?:branch|branches|changes)\b)",
        "git_merge_abort": r"(?:git\s+merge\s+--abort\b|abort\s+(?:the\s+)?merge\b)",
        "git_rebase": r"(?:git\s+rebase\b|rebase\b.{0,50}\b(?:branch|onto)\b)",
        "git_rebase_continue": r"(?:git\s+rebase\s+--continue\b|continue\s+(?:the\s+)?rebase\b)",
        "git_rebase_abort": r"(?:git\s+rebase\s+--abort\b|abort\s+(?:the\s+)?rebase\b)",
        "git_cherry_pick": r"(?:git\s+cherry-pick\b|cherry-pick\b.{0,50}\b[0-9a-f]{7,40}\b)",
        "git_cherry_pick_continue": r"(?:git\s+cherry-pick\s+--continue\b|continue\s+(?:the\s+)?cherry-pick\b)",
        "git_cherry_pick_abort": r"(?:git\s+cherry-pick\s+--abort\b|abort\s+(?:the\s+)?cherry-pick\b)",
        "git_revert": r"(?:git\s+revert\b|revert\b.{0,50}\bcommit\b)",
        "git_revert_continue": r"(?:git\s+revert\s+--continue\b|continue\s+(?:the\s+)?revert\b)",
        "git_revert_abort": r"(?:git\s+revert\s+--abort\b|abort\s+(?:the\s+)?revert\b)",
        "git_stash_push": r"(?:git\s+stash(?:\s+push)?\b|stash\s+(?:the\s+)?(?:current\s+)?changes\b)",
        "git_stash_apply": r"(?:git\s+stash\s+apply\b|apply\s+(?:the\s+)?stash\b)",
        "git_tag_create": r"(?:git\s+tag\s+-a\b|create|make)\b.{0,50}\btag\b",
    }
    pattern = patterns.get(operation)
    direct_match = None
    if pattern is not None:
        for prefix in (
            r"^(?:please\s+)?",
            r"^(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|(?:i want|i need)\s+(?:you to|to)\s+|(?:i would like|i'd like)\s+(?:you to|to)\s+|(?:help me|go ahead and)\s+)",
            r"\b(?:and|then|also|next|after that)\s+(?:please\s+)?",
            r"[.!?;]\s*(?:please\s+)?",
        ):
            direct_match = re.search(prefix + pattern, task)
            if direct_match:
                break
    if direct_match:
        before = task[max(0, direct_match.start() - 100):direct_match.start()]
        if re.search(r"\b(?:don't|do not|never|avoid|without|must not|should not)\b[^.!?;]{0,90}$", before):
            return False
        after = task[direct_match.end():direct_match.end() + 60]
        if operation == "git_merge" and re.match(r"\s*(?:--abort|abort)\b", after):
            return False
        return True

    # Continuing a conflict-resolution sequence is covered by the user's explicit
    # request for its parent operation. Aborting still needs a separate direct request.
    continuation_parent = {
        "git_rebase_continue": "git_rebase",
        "git_cherry_pick_continue": "git_cherry_pick",
        "git_revert_continue": "git_revert",
    }
    if operation in continuation_parent:
        return git_operation_matches_task(task, continuation_parent[operation])

    # Explanatory requests describe Git; they are not requests to modify a repository.
    if re.match(
        r"^(?:please\s+)?(?:explain|describe|teach(?:\s+me)?|show\s+me\s+how|how\s+(?:do\s+i|to)|what\s+(?:is|are))\b",
        task,
    ):
        return False

    # Automatic local Git is limited to the application's saved product repository.
    routine = {"git_init", "git_branch_create", "git_branch_switch", "git_add", "git_commit"}
    if operation not in routine:
        return False

    coding_intent = (
        re.search(r"\b(?:build|create|implement|write|develop|modify|update|fix|refactor|extend|improve)\b", task)
        and re.search(
            r"\b(?:code|codebase|website|web app|application|app|script|program|feature|bug|api|backend|frontend|module|function|library|service|software project|repository|repo|product source)\b",
            task,
        )
    )
    if not coding_intent:
        return False

    routine_denials = {
        "git_init": r"\b(?:don't|do not|never|avoid)\s+(?:initialize|initialise|init)\b",
        "git_branch_create": (
            r"\b(?:don't|do not|never|avoid)\s+(?:create|make|start)\s+(?:a\s+)?(?:new\s+)?branch\b"
            r"|\b(?:don't|do not|never|avoid)\s+branch\b|\bno\s+(?:new\s+)?branch\b"
            r"|\b(?:stay|work)\s+on\s+(?:the\s+)?current\s+branch\b|\buse\s+the\s+current\s+branch\b"
        ),
        "git_branch_switch": r"\b(?:don't|do not|never|avoid)\s+(?:switch|checkout)\b|\bstay\s+on\s+(?:the\s+)?current\s+branch\b",
        "git_add": r"\b(?:don't|do not|never|avoid)\s+(?:stage|git\s+add)\b|\bleave\s+(?:the\s+)?(?:files|changes)\s+unstaged\b",
        "git_commit": r"\b(?:don't|do not|never|avoid)\s+(?:commit|create\s+a\s+commit)\b|\bleave\s+(?:(?:the|all|these|those)\s+)?(?:changes|work)\s+uncommitted\b|\bwithout\s+committing\b|\bno\s+commits?\b",
    }
    denial = routine_denials.get(operation)
    return not (denial and re.search(denial, task))


async def _run_product_git_operation_unlocked(
    files: dict[str, str],
    repository_id: str,
    action: str,
    arguments: dict | None = None,
) -> dict:
    """Run a fixed Git operation against a persistent, per-product isolated repository."""
    if not settings.sandbox_enabled:
        raise RuntimeError("The isolated Git sandbox is disabled.")
    if action not in SUPPORTED_GIT_ACTIONS:
        raise ValueError("Unsupported Git workspace operation.")
    try:
        canonical_id = str(uuid.UUID(str(repository_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid workspace product identifier for Git.") from exc
    if canonical_id != str(repository_id).lower():
        raise ValueError("Workspace product identifier must be a canonical UUID.")

    safe_files = validate_product_files(files)
    operation_arguments = arguments if isinstance(arguments, dict) else {}
    if len(json.dumps(operation_arguments, ensure_ascii=False).encode("utf-8")) > 24_000:
        raise ValueError("Git operation arguments exceed the supported size limit.")

    root = Path(settings.sandbox_jobs_path).resolve()
    inbox = root / "inbox"
    outbox = root / "outbox"
    repositories = root / "repositories"
    if not inbox.is_dir() or not outbox.is_dir() or not repositories.is_dir():
        raise RuntimeError("Persistent isolated Git workspace storage is unavailable.")

    job_id = str(uuid4())
    payload = {
        "id": job_id,
        "action": action,
        "repository_id": canonical_id,
        "arguments": operation_arguments,
        "files": safe_files,
        "timeout_seconds": max(10, min(settings.sandbox_timeout_seconds, 45)),
    }
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_JOB_FILE_BYTES:
        raise ValueError("Git workspace request exceeds the sandbox job size limit.")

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
        raise RuntimeError("Could not submit the Git operation to the isolated sandbox.") from exc

    result_path = outbox / f"{job_id}.json"
    deadline = time.monotonic() + payload["timeout_seconds"] + 12
    try:
        while time.monotonic() < deadline:
            if result_path.is_file():
                if result_path.stat().st_size > MAX_GIT_RESULT_FILE_BYTES:
                    raise RuntimeError("Git sandbox returned an oversized workspace snapshot.")
                try:
                    result = json.loads(result_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise RuntimeError("Git sandbox returned an invalid result.") from exc
                if (
                    not isinstance(result, dict)
                    or result.get("job_id") != job_id
                    or result.get("action") != action
                ):
                    raise RuntimeError("Git sandbox result did not match the submitted operation.")
                allowed_statuses = {
                    "passed", "failed", "conflict", "rejected", "timed_out", "output_limit"
                }
                if result.get("status") not in allowed_statuses:
                    raise RuntimeError("Git sandbox returned an unsupported execution status.")
                for field in ("stdout", "stderr"):
                    value = result.get(field, "")
                    if not isinstance(value, str) or len(value.encode("utf-8")) > 48_000:
                        raise RuntimeError("Git sandbox returned an invalid operation log.")
                returned_files = result.get("files")
                if not isinstance(returned_files, dict):
                    raise RuntimeError("Git sandbox did not return the synchronized working tree.")
                try:
                    result["files"] = validate_product_files(returned_files)
                except ValueError as exc:
                    raise RuntimeError("Git sandbox returned an unsafe working tree.") from exc
                if sum(len(value.encode("utf-8")) for value in result["files"].values()) > 3_000_000:
                    raise RuntimeError("Git sandbox returned an oversized working tree.")
                return result
            await asyncio.sleep(0.2)
        raise TimeoutError("The isolated Git sandbox did not return before the job deadline.")
    finally:
        for candidate in (request_path, result_path, temporary):
            try:
                candidate.unlink()
            except OSError:
                pass


_GIT_REPOSITORY_LOCKS: dict[str, asyncio.Lock] = {}


async def run_product_git_operation(
    files: dict[str, str],
    repository_id: str,
    action: str,
    arguments: dict | None = None,
) -> dict:
    """Serialize operations against the same shared product repository."""
    try:
        key = str(uuid.UUID(str(repository_id)))
    except (ValueError, TypeError, AttributeError):
        # The underlying operation returns the consistent validation error.
        return await _run_product_git_operation_unlocked(
            files, repository_id, action, arguments
        )
    lock = _GIT_REPOSITORY_LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        return await _run_product_git_operation_unlocked(
            files, key, action, arguments
        )


async def run_product_powershell(
    files: dict[str, str],
    script: str,
    timeout_seconds: int | None = None,
) -> dict:
    """Execute PowerShell 7 against one temporary copy of a saved workspace product."""
    return await run_product_sandbox(
        files,
        "powershell_run",
        script=script,
        timeout_seconds=timeout_seconds,
    )


def powershell_operation_matches_task(query: str) -> bool:
    """Allow PowerShell for direct script requests and explicit software tasks."""
    task = " ".join(str(query or "").lower().split())
    if not task:
        return False
    if re.search(
        r"\b(?:don't|do not|never|avoid|must not|should not)\b[^.!?\n]{0,100}(?:\b(?:powershell|pwsh)\b|(?:^|\s)\.ps1\b|\brun (?:a )?script\b|\bexecute (?:a )?script\b|\brun commands\b)",
        task,
    ) or re.search(
        r"\b(?:no|without)\s+(?:using\s+)?(?:powershell|pwsh|scripts?|\.ps1)\b",
        task,
    ):
        return False
    if re.match(r"^(?:please\s+)?(?:explain|describe|teach|what is|how do i|how to)\b", task):
        return False
    direct = bool(
        (
            re.search(r"\b(?:powershell|pwsh)\b", task)
            or re.search(r"(?:^|\s)\.ps1\b", task)
        )
        and re.search(r"\b(?:run|execute|use|write|create|build|automate|operate|perform)\b", task)
    )
    software = bool(
        re.search(r"\b(?:build|create|implement|write|develop|modify|update|fix|refactor|extend|improve|test|verify)\b", task)
        and re.search(
            r"\b(?:code|codebase|website|web app|application|app|script|program|feature|bug|api|backend|frontend|module|function|library|service|software|project|product|repository|repo)\b",
            task,
        )
    )
    return direct or software
