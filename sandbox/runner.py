import asyncio
import configparser
import copy
import csv
import http.client
import io
import json
import os
import re
import signal
import socket
import tomllib
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit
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
MAX_POWERSHELL_SCRIPT_BYTES = 32_000
MAX_POWERSHELL_RESULT_BYTES = 8_000_000
DEFAULT_TIMEOUT = 35
ACTIONS = {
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
GIT_ACTIONS = {
    "git_init", "git_status", "git_branches", "git_branch_create",
    "git_branch_switch", "git_add", "git_unstage", "git_commit",
    "git_log", "git_diff", "git_show", "git_merge", "git_merge_abort",
    "git_rebase", "git_rebase_continue", "git_rebase_abort",
    "git_cherry_pick", "git_cherry_pick_continue", "git_cherry_pick_abort",
    "git_revert", "git_revert_continue", "git_revert_abort", "git_stash_push", "git_stash_list", "git_stash_apply",
    "git_tags", "git_tag_create",
}

GIT_COMMIT_SHA_PATTERN = re.compile(r"^[0-9a-fA-F]{7,40}$")
GIT_HEAD_REVISION_PATTERN = re.compile(r"^HEAD(?:~[1-9][0-9]*|\^[1-9]?)?$")
GIT_STASH_REF_PATTERN = re.compile(r"^stash@\{[0-9]+\}$")


def _validate_revision_input(value: object, *, allow_head: bool = False) -> str:
    revision = str(value or "").strip()
    if GIT_COMMIT_SHA_PATTERN.fullmatch(revision):
        return revision.lower()
    if allow_head and GIT_HEAD_REVISION_PATTERN.fullmatch(revision):
        return revision
    raise ValueError("Provide a commit SHA (7–40 hexadecimal characters)" + (" or a safe HEAD expression." if allow_head else "."))


def _validate_stash_reference(value: object) -> str:
    reference = str(value or "").strip()
    if not GIT_STASH_REF_PATTERN.fullmatch(reference):
        raise ValueError("Use a stash reference in the form stash@{0}.")
    return reference


def _is_git_conflict(exit_code: int, stdout: str, stderr: str) -> bool:
    if exit_code == 0:
        return False
    combined = (stdout + "\n" + stderr).upper()
    return "CONFLICT" in combined or "COULD NOT APPLY" in combined or "CONFLICTING" in combined

MAX_GIT_FILES = 100
MAX_GIT_TOTAL_BYTES = 3_000_000
MAX_GIT_OUTPUT_BYTES = 48_000
SECRET_FILE_NAMES = {
    ".env", ".npmrc", ".pypirc", ".netrc", ".htpasswd",
    "id_rsa", "id_ed25519", "credentials.json", "secrets.json",
    "auth.json",
}
SECRET_CONTENT_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.IGNORECASE),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(
        r"""(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)\s*[:=]\s*["']?[A-Za-z0-9_./+=-]{20,}"""
    ),
)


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
        or basename == "__ai_ecosystem_task.ps1"
    ):
        raise ValueError("Private credential files cannot be executed in the sandbox.")
    return path


def _write_product_files(workdir: Path, files: object) -> None:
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


def _git_secret_paths_or_contents(repo: Path, staged_paths: list[str]) -> list[str]:
    flagged: list[str] = []
    for raw_path in staged_paths:
        try:
            relative = _safe_relative_path(raw_path)
        except ValueError:
            flagged.append(str(raw_path)[:240])
            continue
        basename = relative.name.lower()
        if (
            basename in SECRET_FILE_NAMES
            or basename.startswith(".env.")
            or basename.endswith((".pem", ".key", ".p12", ".pfx", ".keystore"))
        ):
            flagged.append(raw_path)
            continue
        target = repo.joinpath(*relative.parts)
        if not target.is_file() or target.is_symlink():
            continue
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if any(pattern.search(content) for pattern in SECRET_CONTENT_PATTERNS):
            flagged.append(raw_path)
    return flagged


async def _git_call(repo: Path, arguments: list[str], timeout_seconds: int = 20) -> tuple[int, str, str]:
    if not isinstance(arguments, list) or not arguments or any(not isinstance(arg, str) for arg in arguments):
        raise ValueError("Invalid Git operation arguments.")
    command = [
        "/usr/bin/git",
        "-c", "core.hooksPath=/dev/null",
        "-c", "commit.gpgsign=false",
        "--no-pager",
        *arguments,
    ]
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(repo),
        "TMPDIR": "/tmp",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_PAGER": "cat",
        "GIT_EDITOR": "true",
        "GIT_SEQUENCE_EDITOR": "true",
        "GIT_AUTHOR_NAME": "AI Ecosystem Agent",
        "GIT_AUTHOR_EMAIL": "agent@ai-ecosystem.local",
        "GIT_COMMITTER_NAME": "AI Ecosystem Agent",
        "GIT_COMMITTER_EMAIL": "agent@ai-ecosystem.local",
        "GIT_OPTIONAL_LOCKS": "0",
    }
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=str(repo),
        env=environment,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(),
            timeout=max(1, min(int(timeout_seconds), 30)),
        )
    except asyncio.TimeoutError:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
        raise TimeoutError("The Git operation exceeded its sandbox time limit.")
    if len(stdout) > MAX_GIT_OUTPUT_BYTES or len(stderr) > MAX_GIT_OUTPUT_BYTES:
        raise ValueError("Git output exceeded the 48 KB limit.")
    return (
        int(process.returncode or 0),
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


async def _sync_product_files(repo: Path, files: object) -> None:
    if not isinstance(files, dict) or not files or len(files) > MAX_GIT_FILES:
        raise ValueError("Git workspace must contain between 1 and 100 text files.")
    checked: list[tuple[Path, str, str]] = []
    total = 0
    for raw_path, content in files.items():
        relative = _safe_relative_path(raw_path)
        if not isinstance(content, str):
            raise ValueError("Git workspace files must contain UTF-8 text.")
        size = len(content.encode("utf-8"))
        total += size
        if size > MAX_FILE_BYTES or total > MAX_GIT_TOTAL_BYTES:
            raise ValueError("Git workspace exceeds its file or total size limit.")
        target = repo.joinpath(*relative.parts)
        if not target.resolve().is_relative_to(repo) or target.is_symlink():
            raise ValueError("Git workspace file path escaped its repository.")
        checked.append((target, raw_path, content))

    # The database-backed product file tree is the agent-visible working tree.
    # Synchronise it into the persistent .git checkout without touching .git.
    try:
        tracked_code, tracked_output, tracked_error = await _git_call(repo, ["ls-files", "-z"])
    except Exception:
        tracked_code, tracked_output = 128, ""
    if tracked_code == 0:
        incoming_paths = {raw_path for _, raw_path, _ in checked}
        for tracked_path in tracked_output.split("\x00"):
            if not tracked_path or tracked_path in incoming_paths:
                continue
            try:
                relative = _safe_relative_path(tracked_path)
            except ValueError:
                continue
            candidate = repo.joinpath(*relative.parts)
            if candidate.is_file() and not candidate.is_symlink():
                candidate.unlink()

    for target, _, content in checked:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if target.exists() and target.is_symlink():
            raise ValueError("Git workspace refuses to overwrite symbolic links.")
        current = target.read_text(encoding="utf-8") if target.is_file() else None
        if current == content:
            continue
        temporary = target.with_name("." + target.name + ".git-sync-tmp")
        temporary.write_text(content, encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(target)
        target.chmod(0o600)


def _collect_git_files(repo: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    total = 0
    for root, directories, names in os.walk(repo, followlinks=False):
        directories[:] = [
            name for name in directories
            if name != ".git" and not (Path(root) / name).is_symlink()
        ]
        for name in names:
            path = Path(root) / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("Git workspace contains an unsupported symbolic link or special file.")
            relative = path.relative_to(repo).as_posix()
            _safe_relative_path(relative)
            raw = path.read_bytes()
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Git workspace file '{relative}' is not UTF-8 text.") from exc
            total += len(raw)
            if len(files) >= MAX_GIT_FILES or total > MAX_GIT_TOTAL_BYTES:
                raise ValueError("Git workspace exceeds its 100-file or 3 MB limit.")
            files[relative] = text
    if not files:
        raise ValueError("Git workspace cannot be synchronized because it contains no text files.")
    return files


async def _execute_git_job_as_current_user(job: dict) -> dict:
    repository_id = str(job.get("repository_id") or "")
    try:
        repository_uuid = uuid.UUID(repository_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid workspace Git repository identifier.") from exc
    if str(repository_uuid) != repository_id.lower():
        raise ValueError("Workspace Git repository identifier must be a canonical UUID.")

    repositories_root = JOBS / "repositories"
    if not repositories_root.is_dir():
        raise RuntimeError("Persistent Git workspace storage is unavailable.")
    repo = repositories_root / repository_id
    repo.mkdir(mode=0o700, exist_ok=True)
    repo.chmod(0o700)
    if repo.stat().st_uid != os.getuid():
        raise RuntimeError("Git workspace ownership validation failed.")

    await _sync_product_files(repo, job.get("files"))
    action = str(job.get("action") or "")
    arguments = job.get("arguments") if isinstance(job.get("arguments"), dict) else {}
    stdout = ""
    stderr = ""
    status = "passed"
    exit_code = 0

    async def call(*args: str) -> tuple[int, str, str]:
        return await _git_call(repo, list(args))

    is_repo_code, is_repo_out, _ = await call("rev-parse", "--is-inside-work-tree")
    initialized = is_repo_code == 0 and is_repo_out.strip() == "true"

    if action == "git_init":
        if not initialized:
            exit_code, stdout, stderr = await call("init", "--initial-branch=main")
            if exit_code != 0:
                raise RuntimeError(stderr or "Git repository initialization failed.")
            _, config_out, config_err = await call("config", "user.name", "AI Ecosystem Agent")
            _, _, _ = await call("config", "user.email", "agent@ai-ecosystem.local")
            _, _, _ = await call("config", "core.hooksPath", "/dev/null")
            stdout = (stdout + "\nInitialized an isolated Git repository on branch main.").strip()
        else:
            stdout = "This product already has an initialized Git repository."
    else:
        if not initialized:
            raise ValueError("This product has no Git repository yet. Run git_init first.")

        if action == "git_status":
            _, stdout, stderr = await call("status", "--short", "--branch")
            _, current_branch, _ = await call("branch", "--show-current")
            _, remotes, _ = await call("remote", "-v")
            stdout = (
                f"Current branch: {current_branch.strip() or '(detached)'}\n"
                f"Repository status:\n{stdout or '(clean)'}\n"
                f"Configured remotes:\n{remotes or '(none; sandbox network is disabled)'}"
            )
        elif action == "git_branches":
            code, stdout, stderr = await call("branch", "--list", "--format=%(refname:short)")
            if code != 0:
                raise RuntimeError(stderr or "Could not list Git branches.")
            stdout = stdout or "No local branches yet."
        elif action in {"git_branch_create", "git_branch_switch"}:
            branch = str(arguments.get("branch") or "").strip()
            if not branch or len(branch) > 180:
                raise ValueError("Provide a valid Git branch name.")
            valid_code, _, valid_error = await call("check-ref-format", "--branch", branch)
            if valid_code != 0:
                raise ValueError("The requested branch name is not a valid Git branch.")
            if action == "git_branch_create":
                code, stdout, stderr = await call("branch", branch)
            else:
                code, stdout, stderr = await call("switch", branch)
            if code != 0:
                raise RuntimeError(stderr or "The Git branch operation failed.")
            stdout = (stdout + "\nCurrent branch: " + (await call("branch", "--show-current"))[1].strip()).strip()
        elif action == "git_add":
            paths = arguments.get("paths") or []
            add_all = bool(arguments.get("all", False))
            if add_all:
                if paths:
                    raise ValueError("Choose either explicit paths or all files, not both.")
                code, stdout, stderr = await call("add", "-A", "--", ".")
            else:
                if not isinstance(paths, list) or not paths or len(paths) > MAX_FILES:
                    raise ValueError("Provide 1 to 100 explicit relative paths to stage, or set all=true.")
                pathspecs = []
                for raw_path in paths:
                    relative = _safe_relative_path(raw_path)
                    pathspecs.append(":(literal)" + relative.as_posix())
                code, stdout, stderr = await call("add", "--", *pathspecs)
            if code != 0:
                raise RuntimeError(stderr or "Git could not stage the requested paths.")
            _, staged, staged_error = await call("diff", "--cached", "--name-only")
            stdout = "Staged paths:\n" + (staged or "(no staged changes)")
        elif action == "git_unstage":
            paths = arguments.get("paths") or []
            if not isinstance(paths, list) or not paths or len(paths) > MAX_FILES:
                raise ValueError("Provide 1 to 100 relative paths to unstage.")
            pathspecs = []
            for raw_path in paths:
                relative = _safe_relative_path(raw_path)
                pathspecs.append(":(literal)" + relative.as_posix())
            code, stdout, stderr = await call("restore", "--staged", "--", *pathspecs)
            if code != 0:
                # Before the first commit, restore --staged has no HEAD tree.
                # Removing a new path from the index leaves its working file intact.
                code, stdout, stderr = await call("rm", "--cached", "--ignore-unmatch", "--", *pathspecs)
                if code != 0:
                    raise RuntimeError(stderr or "Git could not unstage the requested paths.")
            stdout = "Unstaged paths:\n" + ", ".join(paths)
        elif action == "git_commit":
            message = " ".join(str(arguments.get("message") or "").split())
            if not message or len(message) > 500:
                raise ValueError("Commit messages must contain 1 to 500 characters.")
            _, staged_text, staged_error = await call("diff", "--cached", "--name-only", "-z")
            staged_paths = [item for item in staged_text.split("\x00") if item]
            if not staged_paths:
                raise ValueError("There are no staged changes to commit. Use git_add first.")
            _, unstaged_text, _ = await call("diff", "--name-only", "-z")
            unstaged_paths = {item for item in unstaged_text.split("\x00") if item}
            staged_and_modified = sorted(set(staged_paths) & unstaged_paths)
            if staged_and_modified:
                raise ValueError(
                    "Some staged paths also contain newer unstaged edits: "
                    + ", ".join(staged_and_modified[:10])
                    + ". Stage their latest contents before committing."
                )
            flagged = _git_secret_paths_or_contents(repo, staged_paths)
            if flagged:
                raise ValueError(
                    "Commit blocked because staged files may contain credentials or secrets: "
                    + ", ".join(flagged[:10])
                    + ". Unstage or remove the secret before committing."
                )
            code, stdout, stderr = await call("commit", "--no-gpg-sign", "--no-verify", "-m", message)
            if code != 0:
                raise RuntimeError(stderr or "Git commit failed.")
            _, commit_sha, _ = await call("rev-parse", "HEAD")
            stdout = (stdout + "\nCommit: " + commit_sha.strip()).strip()
        elif action == "git_log":
            code, raw_log, stderr = await call(
                "log", "-n", "20", "--date=iso-strict",
                "--format=%H%x1f%an%x1f%ad%x1f%s",
            )
            if code != 0:
                if "does not have any commits yet" in stderr.lower():
                    stdout = "This repository has no commits yet."
                else:
                    raise RuntimeError(stderr or "Git log failed.")
            else:
                entries = []
                for row in raw_log.splitlines():
                    parts = row.split("\x1f", 3)
                    if len(parts) == 4:
                        entries.append({
                            "sha": parts[0],
                            "author": parts[1],
                            "date": parts[2],
                            "message": parts[3][:500],
                        })
                stdout = json.dumps(entries, ensure_ascii=False)
        elif action == "git_diff":
            cached = bool(arguments.get("cached", False))
            diff_args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
            if cached:
                diff_args.append("--cached")
            code, stdout, stderr = await call(*diff_args)
            if code != 0:
                raise RuntimeError(stderr or "Git diff failed.")
            if not stdout:
                stdout = "No differences."
        elif action == "git_show":
            revision = _validate_revision_input(arguments.get("revision") or "HEAD", allow_head=True)
            code, resolved, stderr = await call("rev-parse", "--verify", f"{revision}^{{commit}}")
            if code != 0:
                raise ValueError(stderr or "The requested commit could not be resolved.")
            code, stdout, stderr = await call(
                "show", "--no-ext-diff", "--no-textconv", "--no-color",
                "--format=fuller", "--stat", "--summary", resolved.strip(),
            )
            if code != 0:
                raise RuntimeError(stderr or "Git show failed.")
        elif action == "git_tags":
            code, stdout, stderr = await call("tag", "--list", "--sort=-creatordate")
            if code != 0:
                raise RuntimeError(stderr or "Could not list Git tags.")
            stdout = stdout or "This repository has no local tags."
        elif action == "git_tag_create":
            tag_name = str(arguments.get("tag") or "").strip()
            message = " ".join(str(arguments.get("message") or "").split())
            if not tag_name or len(tag_name) > 180:
                raise ValueError("Provide a valid tag name of at most 180 characters.")
            valid_code, _, _ = await call("check-ref-format", f"refs/tags/{tag_name}")
            if valid_code != 0:
                raise ValueError("The requested tag name is invalid.")
            if not message or len(message) > 500:
                raise ValueError("Annotated tag messages must contain 1 to 500 characters.")
            revision = _validate_revision_input(arguments.get("revision") or "HEAD", allow_head=True)
            code, resolved, stderr = await call("rev-parse", "--verify", f"{revision}^{{commit}}")
            if code != 0:
                raise ValueError(stderr or "The tag target commit could not be resolved.")
            code, stdout, stderr = await call("tag", "-a", tag_name, resolved.strip(), "-m", message)
            if code != 0:
                raise RuntimeError(stderr or "Git tag creation failed.")
            stdout = f"Created local annotated tag {tag_name} at {resolved.strip()}."
        elif action == "git_stash_push":
            message = " ".join(str(arguments.get("message") or "AI Ecosystem agent work").split())[:500]
            code, stdout, stderr = await call("stash", "push", "--include-untracked", "-m", message)
            if code != 0:
                raise RuntimeError(stderr or "Git stash failed.")
            stdout = stdout or "Git stash command completed."
        elif action == "git_stash_list":
            code, stdout, stderr = await call("stash", "list", "--format=%gd%x1f%gs")
            if code != 0:
                raise RuntimeError(stderr or "Could not list Git stashes.")
            entries = [
                {"reference": row.split("\x1f",1)[0], "message": row.split("\x1f",1)[1][:500]}
                for row in stdout.splitlines() if "\x1f" in row
            ]
            stdout = json.dumps(entries, ensure_ascii=False) if entries else "There are no saved Git stashes."
        elif action == "git_stash_apply":
            stash_ref = _validate_stash_reference(arguments.get("stash_ref"))
            code, stdout, stderr = await call("stash", "apply", stash_ref)
            if _is_git_conflict(code, stdout, stderr):
                status = "conflict"
                exit_code = code
                stdout = (stdout + "\n" + stderr).strip()
            elif code != 0:
                raise RuntimeError(stderr or stdout or "Git stash apply failed.")
            else:
                stdout = (stdout + "\nThe stash was applied and retained in the stash list.").strip()
        elif action == "git_rebase":
            branch = str(arguments.get("branch") or "").strip()
            if not branch or len(branch) > 180:
                raise ValueError("Provide the branch to rebase the current branch onto.")
            valid_code, _, _ = await call("check-ref-format", "--branch", branch)
            if valid_code != 0:
                raise ValueError("The requested rebase branch is invalid.")
            _, dirty, _ = await call("status", "--porcelain")
            if dirty.strip():
                raise ValueError("Rebase requires a clean working tree. Commit or stash the current changes first.")
            code, stdout, stderr = await call("rebase", "--no-autostash", "--no-verify", branch)
            if _is_git_conflict(code, stdout, stderr):
                status = "conflict"
                exit_code = code
                stdout = (stdout + "\n" + stderr).strip()
            elif code != 0:
                raise RuntimeError(stderr or stdout or "Git rebase failed.")
        elif action == "git_rebase_continue":
            code, stdout, stderr = await call("rebase", "--continue")
            if _is_git_conflict(code, stdout, stderr):
                status = "conflict"
                exit_code = code
                stdout = (stdout + "\n" + stderr).strip()
            elif code != 0:
                raise RuntimeError(stderr or stdout or "Git rebase could not continue.")
        elif action == "git_rebase_abort":
            code, stdout, stderr = await call("rebase", "--abort")
            if code != 0:
                raise RuntimeError(stderr or "There is no rebase in progress to abort.")
            stdout = "The rebase was aborted; the pre-rebase branch state was restored."
        elif action in {"git_cherry_pick", "git_revert"}:
            revision = _validate_revision_input(arguments.get("revision"))
            code, resolved, stderr = await call("rev-parse", "--verify", f"{revision}^{{commit}}")
            if code != 0:
                raise ValueError(stderr or "The requested commit could not be resolved.")
            command = "cherry-pick" if action == "git_cherry_pick" else "revert"
            code, stdout, stderr = await call(command, "--no-edit", resolved.strip())
            if _is_git_conflict(code, stdout, stderr):
                status = "conflict"
                exit_code = code
                stdout = (stdout + "\n" + stderr).strip()
            elif code != 0:
                raise RuntimeError(stderr or stdout or f"Git {command} failed.")
        elif action == "git_cherry_pick_continue":
            code, stdout, stderr = await call("cherry-pick", "--continue")
            if _is_git_conflict(code, stdout, stderr):
                status = "conflict"
                exit_code = code
                stdout = (stdout + "\n" + stderr).strip()
            elif code != 0:
                raise RuntimeError(stderr or stdout or "Git cherry-pick could not continue.")
        elif action == "git_cherry_pick_abort":
            code, stdout, stderr = await call("cherry-pick", "--abort")
            if code != 0:
                raise RuntimeError(stderr or "There is no cherry-pick in progress to abort.")
            stdout = "The cherry-pick was aborted; the current branch was preserved."
        elif action == "git_revert_continue":
            code, stdout, stderr = await call("revert", "--continue")
            if _is_git_conflict(code, stdout, stderr):
                status = "conflict"
                exit_code = code
                stdout = (stdout + "\n" + stderr).strip()
            elif code != 0:
                raise RuntimeError(stderr or stdout or "Git revert could not continue.")
        elif action == "git_revert_abort":
            code, stdout, stderr = await call("revert", "--abort")
            if code != 0:
                raise RuntimeError(stderr or "There is no revert in progress to abort.")
            stdout = "The revert was aborted; the current branch was preserved."
        elif action == "git_merge":
            branch = str(arguments.get("branch") or "").strip()
            if not branch or len(branch) > 180:
                raise ValueError("Provide the branch name to merge into the current branch.")
            valid_code, _, _ = await call("check-ref-format", "--branch", branch)
            if valid_code != 0:
                raise ValueError("The requested merge branch is not valid.")
            code, stdout, stderr = await call("merge", "--no-edit", "--no-verify", branch)
            if _is_git_conflict(code, stdout, stderr):
                status = "conflict"
                exit_code = code
                stdout = (stdout + "\n" + stderr).strip()
            elif code != 0:
                raise RuntimeError(stderr or stdout or "Git merge failed.")
        elif action == "git_merge_abort":
            code, stdout, stderr = await call("merge", "--abort")
            if code != 0:
                raise RuntimeError(stderr or "There is no merge in progress to abort.")
            stdout = "The merge was aborted; the current branch was preserved."
        else:
            raise ValueError("Unsupported Git workspace action.")

    if action == "git_init":
        initialized_code, initialized_result, _ = await call("rev-parse", "--is-inside-work-tree")
        if initialized_code != 0 or initialized_result.strip() != "true":
            raise RuntimeError("Git repository initialization could not be verified.")

    files = _collect_git_files(repo)
    return {
        "status": status,
        "exit_code": exit_code,
        "stdout": stdout[:MAX_GIT_OUTPUT_BYTES],
        "stderr": stderr[:MAX_GIT_OUTPUT_BYTES],
        "files": files,
        "branch": (await call("branch", "--show-current"))[1].strip(),
        "duration_ms": 0,
    }


async def execute_git_job_cli() -> None:
    try:
        raw = sys.stdin.buffer.read(MAX_JOB_BYTES + 1)
        if len(raw) > MAX_JOB_BYTES:
            raise ValueError("Git workspace job exceeded the request size limit.")
        job = json.loads(raw.decode("utf-8"))
        if not isinstance(job, dict) or job.get("action") not in GIT_ACTIONS:
            raise ValueError("Unsupported Git workspace job.")
        result = await _execute_git_job_as_current_user(job)
    except TimeoutError as exc:
        fallback_files = job.get("files") if isinstance(locals().get("job"), dict) else {}
        result = {
            "status": "timed_out",
            "exit_code": None,
            "stdout": "",
            "stderr": str(exc)[:1000],
            "files": fallback_files if isinstance(fallback_files, dict) else {},
            "branch": "",
            "duration_ms": 0,
        }
    except Exception as exc:
        fallback_files = job.get("files") if isinstance(locals().get("job"), dict) else {}
        result = {
            "status": "rejected",
            "exit_code": None,
            "stdout": "",
            "stderr": str(exc)[:1000],
            "files": fallback_files if isinstance(fallback_files, dict) else {},
            "branch": "",
            "duration_ms": 0,
        }
    sys.stdout.write(json.dumps(result, ensure_ascii=False))


def _command(job: dict, root: Path) -> list[str]:
    action = job.get("action")
    if action == "python_compile":
        return ["/usr/local/bin/python", "-m", "compileall", "-q", "."]
    if action == "python_tests":
        return ["/usr/local/bin/python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    if action == "powershell_run":
        script = job.get("script")
        if not isinstance(script, str) or not script.strip():
            raise ValueError("powershell_run requires a non-empty PowerShell script.")
        if len(script.encode("utf-8")) > MAX_POWERSHELL_SCRIPT_BYTES:
            raise ValueError("PowerShell scripts are limited to 32 KB.")
        script_path = root / "__ai_ecosystem_task.ps1"
        if not script_path.is_file() or script_path.is_symlink():
            raise ValueError("The isolated PowerShell script file is missing.")
        return [
            "/usr/bin/pwsh", "-NoLogo", "-NoProfile", "-NonInteractive",
            "-File", str(script_path),
        ]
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


def _limits(
    uid: int,
    gid: int,
    memory_limit: int | None = 512 * 1024 * 1024,
    nofile_limit: int = 64,
):
    def apply() -> None:
        import resource

        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
        resource.setrlimit(resource.RLIMIT_CPU, (25, 25))
        # .NET reserves a large virtual address space at startup. Keep Docker's
        # cgroup memory cap for PowerShell instead of imposing a small RLIMIT_AS.
        if memory_limit is not None:
            resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))
        resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024 * 1024, 32 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (nofile_limit, nofile_limit))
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


class _HTMLDocumentInspector(HTMLParser):
    """Collect bounded structural signals from one local HTML document."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.element_ids: set[str] = set()
        self.fragment_targets: set[str] = set()
        self.duplicate_ids: set[str] = set()
        self.local_references: list[tuple[str, str, str]] = []
        self.has_title = False
        self.has_doctype = False
        self.images_missing_alt = 0

    def handle_decl(self, decl: str) -> None:
        if str(decl or "").strip().casefold().startswith("doctype html"):
            self.has_doctype = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        normalized_tag = str(tag or "").casefold()
        attributes = {
            str(name or "").casefold(): value
            for name, value in attrs
            if name
        }
        if normalized_tag == "title":
            self.has_title = True
        if normalized_tag == "img" and "alt" not in attributes:
            self.images_missing_alt += 1

        element_id = attributes.get("id")
        if isinstance(element_id, str) and element_id:
            if element_id in self.element_ids:
                self.duplicate_ids.add(element_id)
            self.element_ids.add(element_id)
            self.fragment_targets.add(element_id)

        named_anchor = attributes.get("name")
        if normalized_tag == "a" and isinstance(named_anchor, str) and named_anchor:
            self.fragment_targets.add(named_anchor)

        for attribute in ("src", "href", "poster"):
            value = attributes.get(attribute)
            if isinstance(value, str) and value.strip():
                self.local_references.append(
                    (normalized_tag, attribute, value.strip())
                )

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


_CSS_URL_REFERENCE = re.compile(
    r"""url\(\s*(?:(?P<quote>["'])(?P<quoted>.*?)(?P=quote)|(?P<bare>[^)]*?))\s*\)""",
    flags=re.IGNORECASE | re.DOTALL,
)
_CSS_IMPORT_REFERENCE = re.compile(
    r"""@import\s+(?P<quote>["'])(?P<quoted>.*?)(?P=quote)""",
    flags=re.IGNORECASE | re.DOTALL,
)


def _strip_css_comments(source: str) -> str:
    """Remove CSS comments without treating comment markers inside strings as comments."""
    output: list[str] = []
    index = 0
    quote: str | None = None
    while index < len(source):
        character = source[index]
        if quote:
            output.append(character)
            if character == "\\" and index + 1 < len(source):
                index += 1
                output.append(source[index])
            elif character == quote:
                quote = None
        elif character in {"'", '"'}:
            quote = character
            output.append(character)
        elif source.startswith("/*", index):
            end = source.find("*/", index + 2)
            if end < 0:
                output.append(" ")
                break
            output.append(" ")
            index = end + 1
        else:
            output.append(character)
        index += 1
    return "".join(output)


def _css_local_references(source: str) -> list[str]:
    """Collect local url() and quoted @import paths from a CSS stylesheet."""
    cleaned = _strip_css_comments(source)
    references: list[str] = []
    for match in _CSS_URL_REFERENCE.finditer(cleaned):
        value = match.group("quoted") if match.group("quote") else match.group("bare")
        if isinstance(value, str) and value.strip():
            references.append(value.strip())
    for match in _CSS_IMPORT_REFERENCE.finditer(cleaned):
        value = match.group("quoted")
        if isinstance(value, str) and value.strip():
            references.append(value.strip())
    return list(dict.fromkeys(references))


_NODE_SOURCE_SUFFIXES = {".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"}
_NODE_RESOLUTION_SUFFIXES = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".json")


def _javascript_tokens(source: str) -> list[tuple[str, str, int]]:
    """Tokenize enough JavaScript syntax to locate literal module specifiers."""
    tokens: list[tuple[str, str, int]] = []
    index = 0
    line = 1
    length = len(source)
    while index < length:
        character = source[index]
        if character.isspace():
            if character == "\n":
                line += 1
            index += 1
            continue
        if index == 0 and source.startswith("#!", index):
            end = source.find("\n", index)
            index = length if end < 0 else end
            continue
        if source.startswith("//", index):
            end = source.find("\n", index + 2)
            index = length if end < 0 else end
            continue
        if source.startswith("/*", index):
            end = source.find("*/", index + 2)
            segment = source[index:] if end < 0 else source[index:end + 2]
            line += segment.count("\n")
            index = length if end < 0 else end + 2
            continue
        if character in {"'", '"'}:
            quote = character
            index += 1
            value: list[str] = []
            while index < length:
                current = source[index]
                if current == "\\" and index + 1 < length:
                    escaped = source[index + 1]
                    if escaped == "\n":
                        line += 1
                    elif escaped == "\r":
                        if index + 2 < length and source[index + 2] == "\n":
                            line += 1
                            index += 1
                    else:
                        value.append(escaped)
                    index += 2
                    continue
                if current == quote:
                    index += 1
                    break
                if current == "\n":
                    line += 1
                value.append(current)
                index += 1
            tokens.append(("string", "".join(value), line))
            continue
        if ord(character) == 96:
            index += 1
            while index < length:
                current = source[index]
                if current == "\\" and index + 1 < length:
                    if source[index + 1] == "\n":
                        line += 1
                    index += 2
                    continue
                if ord(current) == 96:
                    index += 1
                    break
                if current == "\n":
                    line += 1
                index += 1
            tokens.append(("template", "", line))
            continue
        if character.isalpha() or character in {"_", "$"}:
            start = index
            index += 1
            while index < length and (
                source[index].isalnum() or source[index] in {"_", "$"}
            ):
                index += 1
            tokens.append(("identifier", source[start:index], line))
            continue

        previous = tokens[-1] if tokens else None
        regex_start = (
            previous is None
            or (previous[0] == "punct" and previous[1] in {
                "=", "(", "[", "{", ",", ":", ";", "!", "?", "&", "|"
            })
            or (previous[0] == "identifier" and previous[1] in {
                "return", "throw", "case", "delete", "void", "typeof",
                "instanceof", "in", "of", "yield", "await",
            })
        )
        if character == "/" and regex_start:
            index += 1
            in_character_class = False
            while index < length:
                current = source[index]
                if current == "\\" and index + 1 < length:
                    index += 2
                    continue
                if current == "[":
                    in_character_class = True
                elif current == "]":
                    in_character_class = False
                elif current == "/" and not in_character_class:
                    index += 1
                    while index < length and source[index].isalpha():
                        index += 1
                    break
                elif current == "\n":
                    line += 1
                    break
                index += 1
            tokens.append(("regex", "", line))
            continue

        tokens.append(("punct", character, line))
        index += 1
    return tokens


def _javascript_module_specifiers(source: str) -> list[str]:
    tokens = _javascript_tokens(source)
    references: list[str] = []
    for index, (kind, value, _line) in enumerate(tokens):
        if kind != "identifier":
            continue
        next_token = tokens[index + 1] if index + 1 < len(tokens) else None
        if value == "require":
            if (
                next_token is not None
                and next_token[0] == "punct"
                and next_token[1] == "("
                and index + 2 < len(tokens)
                and tokens[index + 2][0] == "string"
            ):
                references.append(tokens[index + 2][1])
            continue
        if value == "import":
            if next_token and next_token[0] == "punct" and next_token[1] == ".":
                continue
            if (
                next_token and next_token[0] == "punct" and next_token[1] == "("
                and index + 2 < len(tokens)
                and tokens[index + 2][0] == "string"
            ):
                references.append(tokens[index + 2][1])
                continue
            if next_token and next_token[0] == "string":
                references.append(next_token[1])
                continue
        if value not in {"import", "export"}:
            continue
        upper = min(len(tokens), index + 130)
        for cursor in range(index + 1, upper - 1):
            if tokens[cursor][0] == "punct" and tokens[cursor][1] == ";":
                break
            if (
                tokens[cursor][0] == "identifier"
                and tokens[cursor][1] == "from"
                and tokens[cursor + 1][0] == "string"
            ):
                references.append(tokens[cursor + 1][1])
                break
    return list(dict.fromkeys(references))


def _resolve_local_node_module(
    workspace: Path,
    source_file: Path,
    specifier: str,
) -> tuple[Path | None, str | None]:
    try:
        parsed = urlsplit(specifier)
    except ValueError:
        return None, f"invalid local module specifier {specifier[:160]!r}"
    if parsed.scheme or parsed.netloc:
        return None, None
    raw_path = unquote(parsed.path)
    if not raw_path or not (
        raw_path.startswith("./") or raw_path.startswith("../") or raw_path.startswith("/")
    ):
        return None, None
    if "\x00" in raw_path or "\\" in raw_path:
        return None, f"unsafe local module specifier {specifier[:160]!r}"
    base = workspace / raw_path.lstrip("/") if raw_path.startswith("/") else source_file.parent / raw_path
    try:
        base_resolved = base.resolve()
    except (OSError, RuntimeError, ValueError):
        return None, f"local module path could not be resolved safely: {specifier[:160]!r}"
    if not base_resolved.is_relative_to(workspace):
        return None, f"local module reference escapes the product workspace: {specifier[:160]!r}"
    candidates: list[Path] = [base_resolved]
    if not base_resolved.suffix:
        candidates.extend(base_resolved.with_name(base_resolved.name + suffix) for suffix in _NODE_RESOLUTION_SUFFIXES)
        candidates.extend(base_resolved / ("index" + suffix) for suffix in _NODE_RESOLUTION_SUFFIXES)
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError, ValueError):
            return None, f"local module path could not be resolved safely: {specifier[:160]!r}"
        if not resolved.is_relative_to(workspace):
            return None, f"local module reference escapes the product workspace: {specifier[:160]!r}"
        if resolved.is_file():
            return resolved, None
    return None, f"missing local module target {specifier[:160]!r}"


def _node_dependency_check_job(root: Path, raw_path: object = None) -> dict:
    workspace = root.resolve()
    if raw_path is not None and str(raw_path).strip():
        relative = _safe_relative_path(raw_path)
        if relative.suffix.casefold() not in _NODE_SOURCE_SUFFIXES:
            raise ValueError("node_dependency_check path must point to a JavaScript or TypeScript source file.")
        selected = workspace.joinpath(*relative.parts)
        if not selected.is_file() or selected.is_symlink():
            raise ValueError("The selected JavaScript/TypeScript source file does not exist in this product.")
        source_files = [selected]
    else:
        ignored_directories = {"node_modules", ".git", ".next", "dist", "build", "coverage"}
        source_files = sorted(
            (
                candidate for candidate in workspace.rglob("*")
                if candidate.is_file()
                and not candidate.is_symlink()
                and candidate.suffix.casefold() in _NODE_SOURCE_SUFFIXES
                and not any(part.casefold() in ignored_directories for part in candidate.relative_to(workspace).parts[:-1])
                and candidate.resolve().is_relative_to(workspace)
            ),
            key=lambda candidate: candidate.as_posix(),
        )
    if not source_files:
        raise ValueError("node_dependency_check requires at least one JavaScript or TypeScript source file.")
    errors: list[str] = []
    local_reference_count = 0
    for source_file in source_files:
        relative_source = source_file.relative_to(workspace).as_posix()
        try:
            source = source_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            errors.append(f"{relative_source}: could not read valid UTF-8 source.")
            continue
        for specifier in _javascript_module_specifiers(source):
            if not (
                specifier.startswith("./")
                or specifier.startswith("../")
                or specifier.startswith("/")
            ):
                continue
            local_reference_count += 1
            _target, error = _resolve_local_node_module(workspace, source_file, specifier)
            if error:
                errors.append(f"{relative_source}: {error}.")
    errors = list(dict.fromkeys(errors))
    summary = (
        f"Checked {len(source_files)} JavaScript/TypeScript source file(s) and "
        f"{local_reference_count} local module reference(s): {len(errors)} error(s)."
    )
    return {
        "status": "failed" if errors else "passed",
        "exit_code": 1 if errors else 0,
        "stdout": summary,
        "stderr": "\n".join(f"ERROR: {item}" for item in errors[:80])[:40_000],
    }


_OPENAPI_SUFFIXES = {".json", ".yaml", ".yml"}
_OPENAPI_HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def _openapi_load_document(path: Path) -> object:
    """Load JSON or safe YAML while rejecting duplicate mapping keys."""
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"could not read valid UTF-8 document: {path.name}") from exc

    if path.suffix.casefold() == ".json":
        def unique_object(pairs: list[tuple[str, object]]) -> dict:
            result: dict = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"duplicate JSON object key {key!r}")
                result[key] = value
            return result
        try:
            return json.loads(source, object_pairs_hook=unique_object)
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"invalid JSON: {str(exc)[:220]}") from exc

    try:
        import yaml
    except ImportError as exc:
        raise ValueError("YAML parsing is unavailable in this sandbox image.") from exc

    class UniqueKeySafeLoader(yaml.SafeLoader):
        pass

    def construct_unique_mapping(loader, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            try:
                duplicate = key in mapping
            except TypeError as exc:
                raise ValueError("YAML mapping keys must be scalar values.") from exc
            if duplicate:
                raise ValueError(f"duplicate YAML mapping key {key!r}")
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    UniqueKeySafeLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
        construct_unique_mapping,
    )
    try:
        return yaml.load(source, Loader=UniqueKeySafeLoader)
    except (yaml.YAMLError, ValueError) as exc:
        raise ValueError(f"invalid YAML: {str(exc)[:220]}") from exc


def _iter_openapi_refs(value: object, seen: set[int] | None = None):
    """Yield literal $ref values while guarding against YAML alias cycles."""
    if seen is None:
        seen = set()
    if isinstance(value, (dict, list)):
        identity = id(value)
        if identity in seen:
            return
        seen.add(identity)
    if isinstance(value, dict):
        reference = value.get("$ref")
        if isinstance(reference, str):
            yield reference
        for child in value.values():
            yield from _iter_openapi_refs(child, seen)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_openapi_refs(child, seen)


def _resolve_openapi_pointer(document: object, fragment: str) -> tuple[bool, str | None]:
    """Resolve a local JSON Pointer or named JSON Schema anchor."""
    if not fragment:
        return True, None
    if not fragment.startswith("/"):
        seen: set[int] = set()
        stack = [document]
        while stack:
            current = stack.pop()
            if isinstance(current, dict):
                identity = id(current)
                if identity in seen:
                    continue
                seen.add(identity)
                if current.get("$anchor") == fragment or current.get("$dynamicAnchor") == fragment:
                    return True, None
                stack.extend(current.values())
            elif isinstance(current, list):
                identity = id(current)
                if identity in seen:
                    continue
                seen.add(identity)
                stack.extend(current)
        return False, f"missing JSON Schema anchor #{fragment}"

    current = document
    for raw_segment in fragment[1:].split("/"):
        if re.search(r"~(?![01])", raw_segment):
            return False, f"invalid JSON Pointer escape in #{fragment}"
        segment = raw_segment.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        elif isinstance(current, list) and segment.isdigit():
            position = int(segment)
            if position >= len(current):
                return False, f"missing JSON Pointer target #{fragment}"
            current = current[position]
        else:
            return False, f"missing JSON Pointer target #{fragment}"
    return True, None


def _openapi_check_references(
    workspace: Path,
    root_path: Path,
    root_document: object,
) -> tuple[list[str], int]:
    """Validate local $ref targets only; never fetch remote references."""
    errors: list[str] = []
    documents: dict[Path, object] = {root_path: root_document}
    pending: list[Path] = [root_path]
    scanned: set[Path] = set()
    reference_count = 0

    while pending:
        source_path = pending.pop(0)
        if source_path in scanned:
            continue
        scanned.add(source_path)
        source_name = source_path.relative_to(workspace).as_posix()
        source_document = documents[source_path]

        for reference in _iter_openapi_refs(source_document):
            reference_count += 1
            try:
                parsed = urlsplit(reference)
            except ValueError:
                errors.append(f"{source_name}: invalid $ref URL {reference[:160]!r}.")
                continue
            if parsed.scheme or parsed.netloc:
                # External network references are intentionally not requested.
                continue
            if parsed.query:
                errors.append(f"{source_name}: local $ref query strings are not supported: {reference[:160]!r}.")
                continue

            decoded_path = unquote(parsed.path)
            if "\x00" in decoded_path or "\\" in decoded_path:
                errors.append(f"{source_name}: unsafe local $ref {reference[:160]!r}.")
                continue
            if decoded_path:
                target_candidate = (
                    workspace / decoded_path.lstrip("/")
                    if decoded_path.startswith("/")
                    else source_path.parent / decoded_path
                )
                try:
                    target_path = target_candidate.resolve()
                except (OSError, RuntimeError, ValueError):
                    errors.append(f"{source_name}: local $ref path could not be resolved safely: {reference[:160]!r}.")
                    continue
                if not target_path.is_relative_to(workspace):
                    errors.append(f"{source_name}: local $ref escapes the product workspace: {reference[:160]!r}.")
                    continue
                if target_path.suffix.casefold() not in _OPENAPI_SUFFIXES:
                    errors.append(f"{source_name}: local $ref must target JSON or YAML: {reference[:160]!r}.")
                    continue
                if not target_path.is_file():
                    errors.append(f"{source_name}: missing local $ref target {decoded_path[:160]!r}.")
                    continue
                if target_path not in documents:
                    try:
                        documents[target_path] = _openapi_load_document(target_path)
                    except ValueError as exc:
                        errors.append(f"{target_path.relative_to(workspace).as_posix()}: {exc}.")
                        continue
                target_document = documents[target_path]
                if target_path not in scanned and target_path not in pending:
                    pending.append(target_path)
            else:
                target_path = source_path
                target_document = source_document

            fragment = unquote(parsed.fragment)
            found, message = _resolve_openapi_pointer(target_document, fragment)
            if not found and message:
                target_name = target_path.relative_to(workspace).as_posix()
                errors.append(f"{source_name}: {target_name}: {message}.")
    return list(dict.fromkeys(errors)), reference_count


def _validate_openapi_structure(document: object, relative_name: str) -> tuple[list[str], list[str], int]:
    """Perform bounded structural checks for OpenAPI 3.0, 3.1 and 3.2 documents."""
    errors: list[str] = []
    warnings: list[str] = []
    operation_count = 0
    prefix = f"{relative_name}: "

    if not isinstance(document, dict):
        return [prefix + "the document root must be an object."], warnings, operation_count

    version = document.get("openapi")
    version_match = re.fullmatch("3[.](0|1|2)[.][0-9]+", version) if isinstance(version, str) else None
    minor_version = int(version_match.group(1)) if version_match else -1
    if not version_match:
        errors.append(prefix + "openapi must declare a supported 3.0.x, 3.1.x, or 3.2.x version.")

    info = document.get("info")
    if not isinstance(info, dict):
        errors.append(prefix + "info must be an object.")
    else:
        for field in ("title", "version"):
            if not isinstance(info.get(field), str) or not info[field].strip():
                errors.append(prefix + f"info.{field} must be a non-empty string.")

    paths = document.get("paths")
    if not isinstance(paths, dict):
        errors.append(prefix + "paths must be an object (it may be empty).")
        paths = {}

    seen_operation_ids: set[str] = set()

    def validate_parameters(parameters: object, context: str) -> list[dict]:
        usable: list[dict] = []
        if not isinstance(parameters, list):
            errors.append(prefix + f"{context} parameters must be an array.")
            return usable
        for index, parameter in enumerate(parameters):
            if not isinstance(parameter, dict):
                errors.append(prefix + f"{context} parameter {index} must be an object.")
                continue
            if "$ref" in parameter:
                usable.append(parameter)
                continue
            name = parameter.get("name")
            location = parameter.get("in")
            if not isinstance(name, str) or not name.strip():
                errors.append(prefix + f"{context} parameter {index} needs a non-empty name.")
            if location not in {"query", "header", "path", "cookie"}:
                errors.append(prefix + f"{context} parameter {index} has an invalid 'in' location.")
            if location == "path" and parameter.get("required") is not True:
                errors.append(prefix + f"{context} path parameter {name!r} must set required: true.")
            usable.append(parameter)
        return usable

    for path_template, path_item in paths.items():
        if not isinstance(path_template, str) or not path_template.startswith("/"):
            errors.append(prefix + f"path key {path_template!r} must start with '/'.")
            continue
        if not isinstance(path_item, dict):
            errors.append(prefix + f"path item {path_template!r} must be an object.")
            continue
        path_parameters = validate_parameters(
            path_item["parameters"], f"path {path_template!r}"
        ) if "parameters" in path_item else []
        methods = _OPENAPI_HTTP_METHODS | ({"query"} if minor_version == 2 else set())
        for method, operation in path_item.items():
            if not isinstance(method, str) or method.casefold() not in methods:
                continue
            operation_count += 1
            context = f"{method.upper()} {path_template}"
            if not isinstance(operation, dict):
                errors.append(prefix + f"{context} operation must be an object.")
                continue

            operation_id = operation.get("operationId")
            if operation_id is not None:
                if not isinstance(operation_id, str) or not operation_id.strip():
                    errors.append(prefix + f"{context} operationId must be a non-empty string.")
                elif operation_id in seen_operation_ids:
                    errors.append(prefix + f"duplicate operationId {operation_id!r}.")
                else:
                    seen_operation_ids.add(operation_id)

            operation_parameters = validate_parameters(
                operation["parameters"], context
            ) if "parameters" in operation else []
            all_path_parameters = path_parameters + operation_parameters
            path_variables = set(re.findall(r"{([^{}]+)}", path_template))
            declared_path_variables = {
                parameter.get("name")
                for parameter in all_path_parameters
                if isinstance(parameter, dict)
                and parameter.get("in") == "path"
                and isinstance(parameter.get("name"), str)
            }
            for variable in sorted(path_variables - declared_path_variables):
                errors.append(prefix + f"{context} is missing path parameter {variable!r}.")

            responses = operation.get("responses")
            if not isinstance(responses, dict) or not responses:
                errors.append(prefix + f"{context} must define a non-empty responses object.")
            else:
                for response_code, response in responses.items():
                    if not isinstance(response_code, str) or not re.fullmatch(
                        r"(?i)(?:[1-5](?:[0-9]{2}|XX)|default)", response_code
                    ):
                        errors.append(prefix + f"{context} has invalid response key {response_code!r}.")
                    if not isinstance(response, dict):
                        errors.append(prefix + f"{context} response {response_code!r} must be an object.")
                    elif "$ref" not in response and (
                        not isinstance(response.get("description"), str)
                        or not response["description"].strip()
                    ):
                        errors.append(prefix + f"{context} response {response_code!r} needs a description.")
                    elif "content" in response and not isinstance(response["content"], dict):
                        errors.append(prefix + f"{context} response {response_code!r} content must be an object.")

            request_body = operation.get("requestBody")
            if request_body is not None and not isinstance(request_body, dict):
                errors.append(prefix + f"{context} requestBody must be an object.")
            elif isinstance(request_body, dict) and "$ref" not in request_body:
                if not isinstance(request_body.get("content"), dict) or not request_body["content"]:
                    errors.append(prefix + f"{context} requestBody needs a non-empty content object.")

    servers = document.get("servers", [])
    if not isinstance(servers, list):
        errors.append(prefix + "servers must be an array.")
    else:
        for index, server in enumerate(servers):
            if not isinstance(server, dict) or not isinstance(server.get("url"), str) or not server["url"].strip():
                errors.append(prefix + f"server {index} must be an object with a non-empty url.")

    components = document.get("components")
    if components is not None and not isinstance(components, dict):
        errors.append(prefix + "components must be an object.")
    elif isinstance(components, dict):
        schemes = components.get("securitySchemes", {})
        if not isinstance(schemes, dict):
            errors.append(prefix + "components.securitySchemes must be an object.")
        else:
            for name, scheme in schemes.items():
                if not isinstance(scheme, dict):
                    errors.append(prefix + f"security scheme {name!r} must be an object.")
                    continue
                scheme_type = scheme.get("type")
                if scheme_type not in {"apiKey", "http", "mutualTLS", "oauth2", "openIdConnect"}:
                    errors.append(prefix + f"security scheme {name!r} has an unsupported type.")
                elif scheme_type == "apiKey":
                    if not isinstance(scheme.get("name"), str) or scheme.get("in") not in {"query", "header", "cookie"}:
                        errors.append(prefix + f"apiKey security scheme {name!r} needs name and a valid in location.")
                elif scheme_type == "http":
                    if not isinstance(scheme.get("scheme"), str) or not scheme["scheme"].strip():
                        errors.append(prefix + f"HTTP security scheme {name!r} needs a scheme.")
                elif scheme_type == "oauth2" and not isinstance(scheme.get("flows"), dict):
                    errors.append(prefix + f"OAuth2 security scheme {name!r} needs a flows object.")
                elif scheme_type == "openIdConnect" and not isinstance(scheme.get("openIdConnectUrl"), str):
                    errors.append(prefix + f"OpenID Connect security scheme {name!r} needs openIdConnectUrl.")

    if minor_version >= 1 and "webhooks" in document and not isinstance(document["webhooks"], dict):
        errors.append(prefix + "webhooks must be an object.")
    if operation_count == 0:
        warnings.append(prefix + "the document defines no HTTP path operations.")
    return errors, warnings, operation_count


def _openapi_check_job(root: Path, raw_path: object = None) -> dict:
    """Check one OpenAPI JSON/YAML document and its local references offline."""
    if raw_path is None or not str(raw_path).strip():
        raise ValueError("openapi_check requires a relative .json, .yaml, or .yml document path.")
    relative = _safe_relative_path(raw_path)
    if relative.suffix.casefold() not in _OPENAPI_SUFFIXES:
        raise ValueError("openapi_check path must point to a JSON or YAML document (.json, .yaml, or .yml).")
    workspace = root.resolve()
    selected = workspace.joinpath(*relative.parts)
    if not selected.is_file() or selected.is_symlink():
        raise ValueError("The selected OpenAPI document does not exist in this product.")
    document_path = selected.resolve()
    if not document_path.is_relative_to(workspace):
        raise ValueError("The selected OpenAPI document escapes the product workspace.")

    relative_name = document_path.relative_to(workspace).as_posix()
    try:
        document = _openapi_load_document(document_path)
    except ValueError as exc:
        return {
            "status": "failed",
            "exit_code": 1,
            "stdout": f"OpenAPI check could not parse {relative_name}.",
            "stderr": f"ERROR: {relative_name}: {exc}"[:40_000],
        }

    structural_errors, warnings, operation_count = _validate_openapi_structure(document, relative_name)
    reference_errors, reference_count = _openapi_check_references(
        workspace,
        document_path,
        document,
    )
    errors = list(dict.fromkeys(structural_errors + reference_errors))
    summary = (
        f"Checked {relative_name}: {operation_count} operation(s), "
        f"{reference_count} $ref value(s), {len(errors)} error(s), {len(warnings)} warning(s)."
    )
    diagnostic_lines = [
        *(f"ERROR: {item}" for item in errors[:80]),
        *(f"WARNING: {item}" for item in warnings[:80]),
    ]
    return {
        "status": "failed" if errors else "passed",
        "exit_code": 1 if errors else 0,
        "stdout": summary,
        "stderr": "\n".join(diagnostic_lines)[:40_000],
    }



_DOCUMENT_SUFFIXES = {
    ".md", ".markdown", ".txt", ".csv", ".tsv",
    ".json", ".yaml", ".yml", ".xml", ".toml", ".ini", ".cfg",
}
_DOCUMENT_FORMAT_LABELS = {
    ".md": "Markdown", ".markdown": "Markdown", ".txt": "Text",
    ".csv": "CSV/TSV", ".tsv": "CSV/TSV",
    ".json": "JSON", ".yaml": "YAML", ".yml": "YAML",
    ".xml": "XML", ".toml": "TOML", ".ini": "INI", ".cfg": "INI",
}


def _check_markdown_document(source: str, relative_name: str) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    fence: tuple[str, int, int] | None = None
    heading_levels: list[tuple[int, int]] = []

    for line_number, line in enumerate(source.splitlines(), start=1):
        if fence is not None:
            closing = re.match(r"^ {0,3}([~\x60]+)\s*$", line)
            if (
                closing
                and closing.group(1)[0] == fence[0]
                and len(closing.group(1)) >= fence[1]
            ):
                fence = None
            continue

        opening = re.match(r"^ {0,3}((?:~{3,}|[\x60]{3,}))(.*)$", line)
        if opening:
            marker = opening.group(1)
            if marker[0] == chr(96) and chr(96) in opening.group(2):
                errors.append(
                    f"{relative_name}:{line_number}: a backtick fence info string cannot contain a backtick."
                )
            fence = (marker[0], len(marker), line_number)
            continue

        heading = re.match(r"^ {0,3}(#{1,6})(?:[ \t]+(.*)|[ \t]*)$", line)
        if heading:
            heading_levels.append((len(heading.group(1)), line_number))

    if fence is not None:
        errors.append(f"{relative_name}:{fence[2]}: unclosed Markdown code fence.")
    if not heading_levels or heading_levels[0][0] != 1:
        warnings.append(f"{relative_name}: document has no top-level H1 heading.")
    previous_level: int | None = None
    for level, line_number in heading_levels:
        if previous_level is not None and level > previous_level + 1:
            warnings.append(
                f"{relative_name}:{line_number}: heading level jumps from H{previous_level} to H{level}."
            )
        previous_level = level
    return errors, warnings


def _check_csv_document(
    source: str,
    relative_name: str,
    delimiter: str,
) -> tuple[list[str], list[str], int]:
    errors: list[str] = []
    warnings: list[str] = []
    data_rows = 0
    reader = csv.reader(
        io.StringIO(source.lstrip("\ufeff"), newline=""),
        delimiter=delimiter,
        strict=True,
    )
    try:
        header = next(reader, None)
        if header is None:
            return [f"{relative_name}: CSV/TSV document is empty and has no header row."], warnings, 0
        normalized_header = [column.strip().casefold() for column in header]
        if not header or not any(normalized_header):
            errors.append(f"{relative_name}: CSV/TSV header row must contain column names.")
        seen: set[str] = set()
        for index, name in enumerate(normalized_header, start=1):
            if not name:
                errors.append(f"{relative_name}: header column {index} is empty.")
            elif name in seen:
                errors.append(f"{relative_name}: duplicate header column {header[index - 1]!r}.")
            seen.add(name)

        expected_columns = len(header)
        blank_rows = 0
        for row in reader:
            if not row or not any(cell.strip() for cell in row):
                blank_rows += 1
                continue
            data_rows += 1
            if len(row) != expected_columns:
                errors.append(
                    f"{relative_name}:{reader.line_num}: expected {expected_columns} field(s), found {len(row)}."
                )
        if blank_rows:
            warnings.append(f"{relative_name}: contains {blank_rows} blank data row(s).")
    except csv.Error as exc:
        errors.append(f"{relative_name}:{reader.line_num}: invalid CSV/TSV syntax: {str(exc)[:180]}.")
    return errors, warnings, data_rows


def _document_check_job(root: Path, raw_path: object = None) -> dict:
    """Parse and structurally inspect saved text documents and data files offline."""
    workspace = root.resolve()
    if raw_path is not None and str(raw_path).strip():
        relative = _safe_relative_path(raw_path)
        if relative.suffix.casefold() not in _DOCUMENT_SUFFIXES:
            raise ValueError(
                "document_check path must use a supported text-document extension "
                "(.md, .markdown, .txt, .csv, .tsv, .json, .yaml, .yml, .xml, .toml, .ini, or .cfg)."
            )
        selected = workspace.joinpath(*relative.parts)
        if not selected.is_file() or selected.is_symlink():
            raise ValueError("The selected document does not exist in this product.")
        documents = [selected]
    else:
        ignored_directories = {
            ".git", "node_modules", "__pycache__", ".venv", "venv",
            ".next", "dist", "build", "coverage",
        }
        documents = sorted(
            (
                candidate for candidate in workspace.rglob("*")
                if candidate.is_file()
                and not candidate.is_symlink()
                and candidate.suffix.casefold() in _DOCUMENT_SUFFIXES
                and not any(
                    part.casefold() in ignored_directories
                    for part in candidate.relative_to(workspace).parts[:-1]
                )
                and candidate.resolve().is_relative_to(workspace)
            ),
            key=lambda candidate: candidate.as_posix(),
        )

    if not documents:
        raise ValueError("document_check requires at least one supported text document in the product.")
    if len(documents) > MAX_FILES:
        raise ValueError(f"document_check is limited to {MAX_FILES} documents per run.")

    errors: list[str] = []
    warnings: list[str] = []
    format_counts: dict[str, int] = {}
    csv_data_rows = 0

    for document_path in documents:
        try:
            resolved = document_path.resolve()
        except (OSError, RuntimeError, ValueError):
            errors.append(f"{document_path.name}: document path could not be resolved safely.")
            continue
        if not resolved.is_relative_to(workspace) or document_path.is_symlink():
            errors.append(f"{document_path.name}: document path escapes the product workspace.")
            continue
        relative_name = resolved.relative_to(workspace).as_posix()
        suffix = resolved.suffix.casefold()
        format_label = _DOCUMENT_FORMAT_LABELS[suffix]
        format_counts[format_label] = format_counts.get(format_label, 0) + 1
        try:
            source = resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            errors.append(f"{relative_name}: could not read valid UTF-8 text.")
            continue
        if "\x00" in source:
            errors.append(f"{relative_name}: contains NUL characters and is not a supported text document.")
            continue
        if not source.strip():
            errors.append(f"{relative_name}: document is empty.")
            continue

        if suffix in {".md", ".markdown"}:
            file_errors, file_warnings = _check_markdown_document(source, relative_name)
            errors.extend(file_errors)
            warnings.extend(file_warnings)
        elif suffix in {".csv", ".tsv"}:
            file_errors, file_warnings, row_count = _check_csv_document(
                source,
                relative_name,
                "\t" if suffix == ".tsv" else ",",
            )
            errors.extend(file_errors)
            warnings.extend(file_warnings)
            csv_data_rows += row_count
        elif suffix in {".json", ".yaml", ".yml"}:
            try:
                _openapi_load_document(resolved)
            except ValueError as exc:
                errors.append(f"{relative_name}: {exc}.")
        elif suffix == ".xml":
            if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", source, re.IGNORECASE):
                errors.append(f"{relative_name}: DTD and entity declarations are not allowed.")
            else:
                try:
                    ET.fromstring(source)
                except ET.ParseError as exc:
                    errors.append(f"{relative_name}: invalid XML: {str(exc)[:180]}.")
        elif suffix == ".toml":
            try:
                tomllib.loads(source)
            except tomllib.TOMLDecodeError as exc:
                errors.append(f"{relative_name}: invalid TOML: {str(exc)[:180]}.")
        elif suffix in {".ini", ".cfg"}:
            parser = configparser.ConfigParser(interpolation=None, strict=True)
            try:
                parser.read_string(source, source=relative_name)
            except configparser.Error as exc:
                errors.append(f"{relative_name}: invalid INI configuration: {str(exc)[:180]}.")

    errors = list(dict.fromkeys(errors))
    warnings = list(dict.fromkeys(warnings))
    format_summary = ", ".join(
        f"{name}: {count}" for name, count in sorted(format_counts.items())
    ) or "no readable formats"
    summary = (
        f"Checked {len(documents)} document(s) ({format_summary}); "
        f"{csv_data_rows} CSV/TSV data row(s), {len(errors)} error(s), "
        f"{len(warnings)} warning(s)."
    )
    diagnostics = [
        *(f"ERROR: {item}" for item in errors[:100]),
        *(f"WARNING: {item}" for item in warnings[:100]),
    ]
    return {
        "status": "failed" if errors else "passed",
        "exit_code": 1 if errors else 0,
        "stdout": summary,
        "stderr": "\n".join(diagnostics)[:40_000],
    }



_API_TEST_MANIFEST_LIMIT = 64_000
_API_TEST_CASE_LIMIT = 20
_API_TEST_BODY_LIMIT = 64_000
_API_TEST_RESPONSE_LIMIT = 256_000
_API_TEST_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}
_API_TEST_BLOCKED_HEADERS = {"host", "connection", "content-length", "transfer-encoding", "upgrade"}


def _api_json_matches(actual: object, expected: object, *, subset: bool) -> bool:
    if subset and isinstance(expected, dict):
        return (
            isinstance(actual, dict)
            and all(
                key in actual and _api_json_matches(actual[key], value, subset=True)
                for key, value in expected.items()
            )
        )
    return actual == expected


def _api_manifest_error(message: str) -> dict:
    return {
        "status": "rejected",
        "exit_code": None,
        "stdout": "",
        "stderr": message[:2_000],
    }


def _api_validate_case(case: object, index: int) -> tuple[dict | None, str | None]:
    if not isinstance(case, dict):
        return None, f"API test case {index} must be an object."
    allowed = {
        "name", "method", "path", "headers", "json", "body",
        "expected_status", "expected_json", "expected_json_subset",
        "expected_text_contains", "expected_headers",
    }
    unknown = set(case) - allowed
    if unknown:
        return None, f"API test case {index} has unsupported field(s): {', '.join(sorted(map(str, unknown)))}."
    name = case.get("name", f"case-{index}")
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        return None, f"API test case {index} needs a name between 1 and 100 characters."
    method = str(case.get("method") or "GET").upper()
    if method not in _API_TEST_METHODS:
        return None, f"{name}: unsupported HTTP method."
    raw_path = case.get("path")
    if not isinstance(raw_path, str) or not raw_path.startswith("/") or len(raw_path) > 2_048:
        return None, f"{name}: path must be a relative URL path beginning with '/'."
    try:
        parsed = urlsplit(raw_path)
    except ValueError:
        return None, f"{name}: invalid request path."
    decoded_path = unquote(parsed.path)
    if (
        parsed.scheme or parsed.netloc or parsed.fragment
        or not parsed.path.startswith("/") or parsed.path.startswith("//")
        or "\\" in raw_path or "\x00" in raw_path or "\r" in raw_path or "\n" in raw_path
        or any(part in {".", ".."} for part in decoded_path.split("/"))
        or "\r" in decoded_path or "\n" in decoded_path
    ):
        return None, f"{name}: request path must stay on the local API and cannot contain fragments or traversal segments."

    headers = case.get("headers", {})
    if not isinstance(headers, dict) or len(headers) > 20:
        return None, f"{name}: headers must be an object with at most 20 entries."
    safe_headers: dict[str, str] = {}
    for key, value in headers.items():
        if (
            not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_|~-]{1,80}", key)
            or key.casefold() in _API_TEST_BLOCKED_HEADERS
            or not isinstance(value, str) or len(value) > 2_000
            or "\r" in value or "\n" in value
        ):
            return None, f"{name}: invalid or restricted request header."
        safe_headers[key] = value

    if "json" in case and "body" in case:
        return None, f"{name}: supply either json or body, not both."
    request_body: bytes | None = None
    if "json" in case:
        try:
            request_body = json.dumps(
                case["json"], ensure_ascii=False, allow_nan=False
            ).encode("utf-8")
        except (TypeError, ValueError):
            return None, f"{name}: json request body is not valid JSON data."
        if not any(key.casefold() == "content-type" for key in safe_headers):
            safe_headers["Content-Type"] = "application/json"
    elif "body" in case:
        if not isinstance(case["body"], str):
            return None, f"{name}: body must be a string."
        request_body = case["body"].encode("utf-8")
    if request_body is not None and len(request_body) > _API_TEST_BODY_LIMIT:
        return None, f"{name}: request body exceeds the 64 KB limit."

    expected_status = case.get("expected_status", 200)
    if not isinstance(expected_status, int) or isinstance(expected_status, bool) or not 100 <= expected_status <= 599:
        return None, f"{name}: expected_status must be an HTTP status integer from 100 to 599."
    if "expected_json_subset" in case and not isinstance(case["expected_json_subset"], bool):
        return None, f"{name}: expected_json_subset must be boolean."
    expected_text = case.get("expected_text_contains")
    if expected_text is not None and (
        not isinstance(expected_text, str) or len(expected_text) > 2_000
    ):
        return None, f"{name}: expected_text_contains must be a string of at most 2,000 characters."
    expected_headers = case.get("expected_headers", {})
    if not isinstance(expected_headers, dict) or len(expected_headers) > 20:
        return None, f"{name}: expected_headers must be an object with at most 20 entries."
    for key, value in expected_headers.items():
        if (
            not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_|~-]{1,80}", key)
            or not isinstance(value, str) or len(value) > 2_000
        ):
            return None, f"{name}: expected_headers contains an invalid name or value."

    return {
        "name": name,
        "method": method,
        "path": raw_path,
        "headers": safe_headers,
        "request_body": request_body,
        "expected_status": expected_status,
        "has_expected_json": "expected_json" in case,
        "expected_json": case.get("expected_json"),
        "expected_json_subset": case.get("expected_json_subset", False),
        "expected_text_contains": expected_text,
        "expected_headers": expected_headers,
    }, None


def _api_send_local_request(port: int, case: dict) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2.5)
    try:
        connection.request(
            case["method"],
            case["path"],
            body=case["request_body"],
            headers=case["headers"],
        )
        response = connection.getresponse()
        response_body = response.read(_API_TEST_RESPONSE_LIMIT + 1)
        if len(response_body) > _API_TEST_RESPONSE_LIMIT:
            raise ValueError("API response exceeded the 256 KB limit.")
        response_headers = {
            name.casefold(): value for name, value in response.getheaders()
        }
        return response.status, response_headers, response_body
    finally:
        connection.close()



def _api_openapi_case_errors(document: dict, cases: list[dict]) -> list[str]:
    """Require each runtime case to match a documented path, method and response code."""
    paths = document.get("paths")
    if not isinstance(paths, dict):
        return ["The selected OpenAPI document has no valid paths object."]

    def path_matches(template: str, actual: str) -> bool:
        template_parts = template.split("/")
        actual_parts = actual.split("/")
        if len(template_parts) != len(actual_parts):
            return False
        for template_part, actual_part in zip(template_parts, actual_parts):
            is_parameter = (
                template_part.startswith("{")
                and template_part.endswith("}")
                and len(template_part) > 2
            )
            if is_parameter:
                if not actual_part:
                    return False
            elif template_part != actual_part:
                return False
        return True

    errors: list[str] = []
    for case in cases:
        actual_path = urlsplit(case["path"]).path
        candidates = [
            (template, item)
            for template, item in paths.items()
            if isinstance(template, str)
            and isinstance(item, dict)
            and path_matches(template, actual_path)
        ]
        if not candidates:
            errors.append(
                f"{case['name']}: path {actual_path!r} is not declared in the OpenAPI document."
            )
            continue
        candidates.sort(
            key=lambda item: sum(
                not (part.startswith("{") and part.endswith("}"))
                for part in item[0].split("/")
            ),
            reverse=True,
        )
        operation = candidates[0][1].get(case["method"].lower())
        if not isinstance(operation, dict):
            errors.append(
                f"{case['name']}: HTTP {case['method']} is not declared for OpenAPI path {candidates[0][0]!r}."
            )
            continue
        case["_openapi_operation"] = operation
        responses = operation.get("responses")
        if not isinstance(responses, dict):
            errors.append(f"{case['name']}: the OpenAPI operation has no responses map.")
            continue
        expected = str(case["expected_status"])
        status_range = f"{case['expected_status'] // 100}XX"
        declared = {str(key).upper() for key in responses}
        if expected.upper() not in declared and "DEFAULT" not in declared and status_range not in declared:
            errors.append(
                f"{case['name']}: expected HTTP {expected} is not declared in the OpenAPI operation responses."
            )
    return errors




def _api_openapi_resolve_reference(document: dict, value: object, context: str) -> tuple[object | None, str | None]:
    """Resolve bounded in-document OpenAPI Reference Objects without I/O."""
    visited: set[str] = set()
    current = value
    for _ in range(12):
        if not isinstance(current, dict) or "$ref" not in current:
            return current, None
        reference = current.get("$ref")
        if not isinstance(reference, str) or not reference.startswith("#"):
            return None, f"{context}: external or invalid OpenAPI references are not supported."
        try:
            parsed = urlsplit(reference)
        except ValueError:
            return None, f"{context}: invalid OpenAPI reference."
        if parsed.scheme or parsed.netloc or parsed.path or parsed.query:
            return None, f"{context}: external or invalid OpenAPI references are not supported."
        if reference in visited:
            return None, f"{context}: cyclic OpenAPI reference."
        visited.add(reference)
        fragment = unquote(parsed.fragment)
        target: object = document
        if fragment.startswith("/"):
            for raw_segment in fragment[1:].split("/"):
                if re.search(r"~(?![01])", raw_segment):
                    return None, f"{context}: invalid JSON Pointer escape in OpenAPI reference."
                segment = raw_segment.replace("~1", "/").replace("~0", "~")
                if isinstance(target, dict) and segment in target:
                    target = target[segment]
                elif isinstance(target, list) and segment.isdigit() and int(segment) < len(target):
                    target = target[int(segment)]
                else:
                    return None, f"{context}: OpenAPI reference target does not exist."
        elif fragment:
            stack = [document]
            seen: set[int] = set()
            found = False
            while stack:
                candidate = stack.pop()
                if isinstance(candidate, dict):
                    identity = id(candidate)
                    if identity in seen:
                        continue
                    seen.add(identity)
                    if candidate.get("$anchor") == fragment or candidate.get("$dynamicAnchor") == fragment:
                        target = candidate
                        found = True
                        break
                    stack.extend(candidate.values())
                elif isinstance(candidate, list):
                    identity = id(candidate)
                    if identity in seen:
                        continue
                    seen.add(identity)
                    stack.extend(candidate)
            if not found:
                return None, f"{context}: OpenAPI schema anchor does not exist."
        current = target
    return None, f"{context}: OpenAPI reference depth exceeded the limit."


def _api_schema_reference_errors(value: object) -> list[str]:
    """Reject remote schema references and identifiers before JSON Schema evaluation."""
    errors: list[str] = []
    seen: set[int] = set()
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, (dict, list)):
            identity = id(current)
            if identity in seen:
                continue
            seen.add(identity)
        if isinstance(current, dict):
            for key in ("$ref", "$dynamicRef", "$recursiveRef"):
                reference = current.get(key)
                if reference is None:
                    continue
                if not isinstance(reference, str) or not reference.startswith("#"):
                    errors.append(f"external {key} values are disabled for API schema validation.")
                    continue
                try:
                    parsed = urlsplit(reference)
                except ValueError:
                    errors.append(f"invalid {key} value in API schema.")
                    continue
                if parsed.scheme or parsed.netloc or parsed.path or parsed.query:
                    errors.append(f"external {key} values are disabled for API schema validation.")
            identifier = current.get("$id")
            if identifier is not None:
                if not isinstance(identifier, str):
                    errors.append("JSON Schema $id values must be local fragment identifiers.")
                else:
                    try:
                        parsed_id = urlsplit(identifier)
                    except ValueError:
                        errors.append("invalid JSON Schema $id value.")
                    else:
                        if parsed_id.scheme or parsed_id.netloc or parsed_id.path or parsed_id.query:
                            errors.append("external JSON Schema $id values are disabled for API schema validation.")
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)
    return list(dict.fromkeys(errors))


def _api_oas30_nullable_schema(value: object) -> object:
    """Translate the OpenAPI 3.0 nullable extension into Draft 4 type semantics."""
    if isinstance(value, list):
        return [_api_oas30_nullable_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {
        key: _api_oas30_nullable_schema(item)
        for key, item in value.items()
        if key != "nullable"
    }
    if value.get("nullable") is True and isinstance(result.get("type"), str):
        result["type"] = [result["type"], "null"]
        enum_values = result.get("enum")
        if isinstance(enum_values, list) and None not in enum_values:
            result["enum"] = [*enum_values, None]
    return result


def _api_validate_schema_value(document: dict, schema: object, value: object, context: str) -> list[str]:
    """Validate one JSON value using the OpenAPI document's supported schema dialect."""
    safety_errors = _api_schema_reference_errors(schema)
    if safety_errors:
        return [f"{context}: {item}" for item in safety_errors[:5]]
    is_oas30 = str(document.get("openapi") or "").startswith("3.0.")
    try:
        from jsonschema import Draft4Validator, Draft202012Validator, FormatChecker
        from jsonschema.exceptions import SchemaError
        from referencing import Registry, Resource
        from referencing.jsonschema import DRAFT4, DRAFT202012
    except ImportError:
        return [f"{context}: JSON Schema validation is unavailable in this sandbox image."]
    if not isinstance(schema, (dict, bool)):
        return [f"{context}: the OpenAPI schema must be an object or boolean."]
    if is_oas30:
        if isinstance(schema, bool):
            return [f"{context}: boolean schemas are not supported by OpenAPI 3.0."]
        # Nullable is an OpenAPI 3.0 schema extension and must also be applied
        # inside component schemas reached through local references.
        validation_document = _api_oas30_nullable_schema(document)
        effective_schema = _api_oas30_nullable_schema(schema)
        validator_type = Draft4Validator
    else:
        validation_document = document
        effective_schema = schema
        validator_type = Draft202012Validator
    try:
        validator_type.check_schema(effective_schema)
        base_uri = "https://api-schema-validation.invalid/openapi.json"
        specification = DRAFT4 if is_oas30 else DRAFT202012
        registry = Registry().with_resource(
            base_uri,
            Resource.from_contents(validation_document, default_specification=specification),
        )
        # A case's schema is a nested object, not the OpenAPI document root.
        # Make local fragment references absolute so they resolve against the
        # registered OpenAPI document resource rather than the nested schema.
        effective_schema = copy.deepcopy(effective_schema)
        pending = [effective_schema]
        visited: set[int] = set()
        while pending:
            current = pending.pop()
            if isinstance(current, (dict, list)):
                identity = id(current)
                if identity in visited:
                    continue
                visited.add(identity)
            if isinstance(current, dict):
                for reference_key in ("$ref", "$dynamicRef", "$recursiveRef"):
                    reference = current.get(reference_key)
                    if isinstance(reference, str) and reference.startswith("#"):
                        current[reference_key] = base_uri + reference
                pending.extend(current.values())
            elif isinstance(current, list):
                pending.extend(current)
        validator = validator_type(
            effective_schema,
            registry=registry,
            format_checker=FormatChecker(),
        )
        failures: list[str] = []
        for error in validator.iter_errors(value):
            location = "$"
            for segment in error.absolute_path:
                location += f"[{segment}]" if isinstance(segment, int) else f".{segment}"
            failures.append(f"{context} at {location}: {str(error.message)[:220]}")
            if len(failures) == 5:
                break
        return failures
    except SchemaError as exc:
        return [f"{context}: invalid OpenAPI JSON Schema: {str(exc.message)[:220]}"]
    except Exception as exc:
        return [f"{context}: JSON Schema validation failed safely ({type(exc).__name__})."]


def _api_is_json_media_type(media_type: str) -> bool:
    normalized = media_type.split(";", 1)[0].strip().casefold()
    if "/" not in normalized:
        return False
    _major, minor = normalized.split("/", 1)
    return minor == "json" or minor.endswith("+json")


def _api_find_media_type(content: object, content_type: str, context: str) -> tuple[dict | None, str | None]:
    if not isinstance(content, dict) or not content:
        return None, None
    actual = content_type.split(";", 1)[0].strip().casefold()
    if not actual:
        return None, f"{context}: Content-Type is missing but the OpenAPI operation declares a body schema."
    exact = content.get(actual)
    if isinstance(exact, dict):
        return exact, None
    candidates: list[tuple[int, dict]] = []
    for pattern, media in content.items():
        if not isinstance(pattern, str) or not isinstance(media, dict):
            continue
        expression = "^" + re.escape(pattern.casefold()).replace(r"\*", ".*") + "$"
        if re.fullmatch(expression, actual):
            candidates.append((len(pattern.replace("*", "")), media))
    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1], None
    return None, f"{context}: Content-Type {actual!r} is not declared by the OpenAPI operation."


def _api_request_schema_errors(document: dict, operation: dict, case: dict) -> tuple[list[str], int]:
    raw_request_body = operation.get("requestBody")
    has_body = case.get("request_body") is not None
    if raw_request_body is None:
        if has_body:
            return [f"{case['name']}: request body was sent but the OpenAPI operation does not declare requestBody."], 0
        return [], 0
    request_body, reference_error = _api_openapi_resolve_reference(
        document, raw_request_body, f"{case['name']} requestBody"
    )
    if reference_error:
        return [reference_error], 0
    if not isinstance(request_body, dict):
        return [f"{case['name']}: OpenAPI requestBody reference did not resolve to an object."], 0
    if request_body.get("required") is True and not has_body:
        return [f"{case['name']}: OpenAPI requestBody is required but the test case sends no body."], 0
    if not has_body:
        return [], 0
    content = request_body.get("content")
    if not isinstance(content, dict) or not content:
        return [f"{case['name']}: OpenAPI requestBody has no usable content map."], 0
    content_type = next(
        (value for key, value in case["headers"].items() if key.casefold() == "content-type"),
        "",
    )
    media, media_error = _api_find_media_type(content, content_type, f"{case['name']} request")
    if media_error:
        return [media_error], 0
    if not isinstance(media, dict) or "schema" not in media:
        return [], 0
    body = case["request_body"]
    if _api_is_json_media_type(content_type):
        try:
            request_value = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return [f"{case['name']}: request body is not valid JSON for its declared Content-Type."], 1
    else:
        request_value = body.decode("utf-8", errors="replace")
    return _api_validate_schema_value(
        document, media["schema"], request_value, f"{case['name']} request body"
    ), 1


def _api_response_schema_errors(
    document: dict, operation: dict, case: dict, status: int,
    headers: dict[str, str], response_body: bytes,
) -> tuple[list[str], int]:
    responses = operation.get("responses")
    if not isinstance(responses, dict):
        return [f"{case['name']}: OpenAPI operation has no response map."], 0
    status_text = str(status)
    status_range = f"{status // 100}XX"
    response_value = responses.get(status_text)
    if response_value is None:
        response_value = next(
            (value for key, value in responses.items() if str(key).upper() == status_range),
            responses.get("default"),
        )
    if response_value is None:
        return [f"{case['name']}: actual HTTP {status} is not declared in the OpenAPI response map."], 0
    response, reference_error = _api_openapi_resolve_reference(
        document, response_value, f"{case['name']} response {status}"
    )
    if reference_error:
        return [reference_error], 0
    if not isinstance(response, dict):
        return [f"{case['name']}: OpenAPI response reference did not resolve to an object."], 0
    content = response.get("content")
    if not isinstance(content, dict) or not content:
        return [], 0
    content_type = headers.get("content-type", "")
    media, media_error = _api_find_media_type(content, content_type, f"{case['name']} response")
    if media_error:
        return [media_error], 0
    if not isinstance(media, dict) or "schema" not in media:
        return [], 0
    if _api_is_json_media_type(content_type):
        try:
            response_value = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return [f"{case['name']}: response body is not valid JSON for its declared Content-Type."], 1
    else:
        response_value = response_body.decode("utf-8", errors="replace")
    return _api_validate_schema_value(
        document, media["schema"], response_value, f"{case['name']} response body"
    ), 1


def _api_openapi_case_schema_errors(
    document: dict, case: dict, status: int, headers: dict[str, str], response_body: bytes,
) -> tuple[list[str], int, int]:
    operation = case.get("_openapi_operation")
    if not isinstance(operation, dict):
        return [], 0, 0
    request_errors, request_checks = _api_request_schema_errors(document, operation, case)
    response_errors, response_checks = _api_response_schema_errors(
        document, operation, case, status, headers, response_body
    )
    return request_errors + response_errors, request_checks, response_checks



async def _api_smoke_test_job(root: Path, raw_path: object = None) -> dict:
    """Start one saved API locally and run a bounded HTTP contract suite."""
    workspace = root.resolve()
    if raw_path is None or not str(raw_path).strip():
        return _api_manifest_error("api_smoke_test requires a relative JSON test-manifest path.")
    relative = _safe_relative_path(raw_path)
    if relative.suffix.casefold() != ".json":
        return _api_manifest_error("api_smoke_test path must point to a JSON test manifest.")
    manifest_path = workspace.joinpath(*relative.parts)
    if not manifest_path.is_file() or manifest_path.is_symlink():
        return _api_manifest_error("The selected API test manifest does not exist in this product.")
    manifest_resolved = manifest_path.resolve()
    if not manifest_resolved.is_relative_to(workspace):
        return _api_manifest_error("The API test manifest escapes the product workspace.")
    if manifest_resolved.stat().st_size > _API_TEST_MANIFEST_LIMIT:
        return _api_manifest_error("The API test manifest exceeds the 64 KB limit.")

    try:
        manifest = _openapi_load_document(manifest_resolved)
    except ValueError as exc:
        return _api_manifest_error(f"API test manifest is invalid: {exc}")
    if not isinstance(manifest, dict):
        return _api_manifest_error("API test manifest root must be a JSON object.")
    unknown_manifest_fields = set(manifest) - {
        "runtime", "entrypoint", "startup_timeout_seconds", "cases", "openapi_document"
    }
    if unknown_manifest_fields:
        return _api_manifest_error(
            "API test manifest contains unsupported field(s): "
            + ", ".join(sorted(map(str, unknown_manifest_fields)))
            + "."
        )

    runtime = manifest.get("runtime")
    if not isinstance(runtime, str) or runtime not in {"python", "node"}:
        return _api_manifest_error("API test manifest runtime must be 'python' or 'node'.")
    entrypoint_raw = manifest.get("entrypoint")
    try:
        entrypoint = _safe_relative_path(entrypoint_raw)
    except ValueError as exc:
        return _api_manifest_error(f"API test manifest entrypoint is invalid: {exc}")
    suffix = entrypoint.suffix.casefold()
    if (runtime == "python" and suffix != ".py") or (
        runtime == "node" and suffix not in {".js", ".mjs", ".cjs"}
    ):
        return _api_manifest_error("API test manifest runtime must match a Python or JavaScript entrypoint.")
    entrypoint_path = workspace.joinpath(*entrypoint.parts)
    if not entrypoint_path.is_file() or entrypoint_path.is_symlink():
        return _api_manifest_error("The API entrypoint does not exist in this product.")
    entrypoint_resolved = entrypoint_path.resolve()
    if not entrypoint_resolved.is_relative_to(workspace):
        return _api_manifest_error("The API entrypoint escapes the product workspace.")

    startup_timeout = manifest.get("startup_timeout_seconds", 10)
    if (
        not isinstance(startup_timeout, int) or isinstance(startup_timeout, bool)
        or not 2 <= startup_timeout <= 12
    ):
        return _api_manifest_error("startup_timeout_seconds must be an integer from 2 to 12.")
    raw_cases = manifest.get("cases")
    if not isinstance(raw_cases, list) or not 1 <= len(raw_cases) <= _API_TEST_CASE_LIMIT:
        return _api_manifest_error(
            f"API test manifest must define 1 to {_API_TEST_CASE_LIMIT} cases."
        )
    cases: list[dict] = []
    for index, raw_case in enumerate(raw_cases, start=1):
        validated, error = _api_validate_case(raw_case, index)
        if error:
            return _api_manifest_error(error)
        assert validated is not None
        cases.append(validated)

    openapi_document_path = manifest.get("openapi_document")
    if openapi_document_path is not None:
        try:
            openapi_relative = _safe_relative_path(openapi_document_path)
        except ValueError as exc:
            return _api_manifest_error(f"OpenAPI document path is invalid: {exc}")
        if openapi_relative.suffix.casefold() not in _OPENAPI_SUFFIXES:
            return _api_manifest_error("openapi_document must point to a JSON or YAML OpenAPI document.")
        openapi_result = _openapi_check_job(workspace, openapi_relative.as_posix())
        if openapi_result.get("status") != "passed":
            return {
                "status": "failed",
                "exit_code": 1,
                "stdout": "The referenced OpenAPI document did not pass structural validation.",
                "stderr": str(openapi_result.get("stderr") or "OpenAPI validation failed.")[:40_000],
            }
        try:
            openapi_data = _openapi_load_document(
                workspace.joinpath(*openapi_relative.parts).resolve()
            )
        except ValueError as exc:
            return _api_manifest_error(f"Could not load referenced OpenAPI document: {exc}")
        if not isinstance(openapi_data, dict):
            return _api_manifest_error("The referenced OpenAPI document root must be an object.")
        schema_safety_errors = _api_schema_reference_errors(openapi_data)
        if schema_safety_errors:
            return {
                "status": "failed",
                "exit_code": 1,
                "stdout": f"OpenAPI schema safety check found {len(schema_safety_errors)} unsupported reference(s).",
                "stderr": "\n".join(f"ERROR: {item}" for item in schema_safety_errors[:80])[:40_000],
            }
        contract_errors = _api_openapi_case_errors(openapi_data, cases)
        if contract_errors:
            return {
                "status": "failed",
                "exit_code": 1,
                "stdout": f"OpenAPI contract cross-check found {len(contract_errors)} mismatch(es).",
                "stderr": "\n".join(f"ERROR: {item}" for item in contract_errors[:80])[:40_000],
            }

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]

    command = (
        [sys.executable, str(entrypoint_resolved)]
        if runtime == "python"
        else ["/usr/bin/node", str(entrypoint_resolved)]
    )
    environment = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/tmp",
        "TMPDIR": "/tmp",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "PIP_NO_INDEX": "1",
        "PIP_CONFIG_FILE": "/dev/null",
        "NODE_OPTIONS": "--max-old-space-size=384",
        "PORT": str(port),
        "HOST": "127.0.0.1",
        "CI": "1",
    }
    started = time.monotonic()
    server = None
    errors: list[str] = []
    passed_cases = 0
    request_schema_checks = 0
    response_schema_checks = 0
    try:
        server = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(workspace),
            env=environment,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + startup_timeout
        ready = False
        while loop.time() < deadline:
            if server.returncode is not None:
                errors.append(
                    f"API process exited with code {server.returncode} before it became ready."
                )
                break
            try:
                _reader, writer = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", port),
                    timeout=0.25,
                )
                writer.close()
                await writer.wait_closed()
                ready = True
                break
            except (OSError, asyncio.TimeoutError):
                await asyncio.sleep(0.1)
        if not ready and not errors:
            errors.append(
                f"API did not listen on 127.0.0.1:{port} within {startup_timeout} seconds."
            )

        if ready:
            for case in cases:
                try:
                    status, headers, response_body = await asyncio.wait_for(
                        asyncio.to_thread(_api_send_local_request, port, case),
                        timeout=3,
                    )
                except Exception as exc:
                    errors.append(
                        f"{case['name']}: local request failed ({type(exc).__name__}: {str(exc)[:180]})."
                    )
                    continue

                case_errors: list[str] = []
                if status != case["expected_status"]:
                    case_errors.append(
                        f"expected HTTP {case['expected_status']}, received {status}"
                    )
                for header_name, expected_value in case["expected_headers"].items():
                    actual_value = headers.get(header_name.casefold())
                    if actual_value != expected_value:
                        case_errors.append(
                            f"header {header_name!r}: expected {expected_value!r}, received {actual_value!r}"
                        )
                response_text = response_body.decode("utf-8", errors="replace")
                if case["has_expected_json"]:
                    try:
                        actual_json = json.loads(response_text)
                    except json.JSONDecodeError:
                        case_errors.append("response body was not valid JSON")
                    else:
                        if not _api_json_matches(
                            actual_json,
                            case["expected_json"],
                            subset=case["expected_json_subset"],
                        ):
                            case_errors.append("JSON response did not match expected_json")
                if (
                    case["expected_text_contains"] is not None
                    and case["expected_text_contains"] not in response_text
                ):
                    case_errors.append(
                        f"response body did not contain {case['expected_text_contains']!r}"
                    )
                if isinstance(openapi_document_path, str):
                    schema_errors, request_checks, response_checks = _api_openapi_case_schema_errors(
                        openapi_data, case, status, headers, response_body
                    )
                    request_schema_checks += request_checks
                    response_schema_checks += response_checks
                    case_errors.extend(schema_errors)
                if case_errors:
                    errors.append(f"{case['name']}: " + "; ".join(case_errors) + ".")
                else:
                    passed_cases += 1
    except Exception as exc:
        errors.append(f"API smoke test could not start the local process ({type(exc).__name__}).")
    finally:
        if server is not None:
            # Kill the process group even when the entrypoint has already exited:
            # it may have left a child process running in the same sandbox group.
            try:
                os.killpg(server.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            if server.returncode is None:
                try:
                    await asyncio.wait_for(server.wait(), timeout=2)
                except asyncio.TimeoutError:
                    try:
                        os.killpg(server.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await server.wait()

    errors = list(dict.fromkeys(errors))
    summary = (
        f"Ran {len(cases)} local API case(s): {passed_cases} passed, "
        f"{len(errors)} error(s); external network access was not used."
    )
    if isinstance(openapi_document_path, str):
        summary += (
            f" OpenAPI schema validations: {request_schema_checks} request and "
            f"{response_schema_checks} response body check(s)."
        )
    return {
        "status": "failed" if errors else "passed",
        "exit_code": 1 if errors else 0,
        "stdout": summary,
        "stderr": "\n".join(f"ERROR: {item}" for item in errors[:80])[:40_000],
        "duration_ms": int((time.monotonic() - started) * 1000),
    }



def _html_check_job(root: Path, raw_path: object = None) -> dict:
    """Check HTML structure, local files and anchor fragments without network access."""
    workspace = root.resolve()
    if raw_path is not None and str(raw_path).strip():
        relative = _safe_relative_path(raw_path)
        if relative.suffix.casefold() not in {".html", ".htm"}:
            raise ValueError("html_check path must point to an .html or .htm file.")
        selected = workspace.joinpath(*relative.parts)
        if not selected.is_file() or selected.is_symlink():
            raise ValueError("The selected HTML document does not exist in this product.")
        documents = [selected]
    else:
        documents = sorted(
            (
                candidate for candidate in workspace.rglob("*")
                if candidate.is_file()
                and not candidate.is_symlink()
                and candidate.suffix.casefold() in {".html", ".htm"}
                and candidate.resolve().is_relative_to(workspace)
            ),
            key=lambda candidate: candidate.as_posix(),
        )
    if not documents:
        raise ValueError("html_check requires at least one .html or .htm file.")

    errors: list[str] = []
    warnings: list[str] = []
    local_reference_count = 0
    fragment_cache: dict[Path, set[str] | None] = {}
    stylesheet_paths: list[Path] = []

    def fragment_targets_for(target: Path) -> set[str] | None:
        resolved = target.resolve()
        if resolved in fragment_cache:
            return fragment_cache[resolved]
        try:
            target_source = resolved.read_text(encoding="utf-8")
            target_inspector = _HTMLDocumentInspector()
            target_inspector.feed(target_source)
            target_inspector.close()
            targets: set[str] | None = target_inspector.fragment_targets
        except (OSError, UnicodeDecodeError, ValueError):
            targets = None
        except Exception:
            targets = None
        fragment_cache[resolved] = targets
        return targets

    for document in documents:
        relative_document = document.relative_to(workspace).as_posix()
        try:
            source = document.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            errors.append(f"{relative_document}: could not read valid UTF-8 HTML.")
            continue

        inspector = _HTMLDocumentInspector()
        try:
            inspector.feed(source)
            inspector.close()
        except Exception:
            errors.append(f"{relative_document}: HTML parsing failed.")
            continue
        fragment_cache[document.resolve()] = inspector.fragment_targets

        for element_id in sorted(inspector.duplicate_ids):
            errors.append(
                f"{relative_document}: duplicate element id {element_id[:120]!r}."
            )
        if not inspector.has_doctype:
            warnings.append(f"{relative_document}: missing <!doctype html> declaration.")
        if not inspector.has_title:
            warnings.append(f"{relative_document}: missing a document <title>.")
        if inspector.images_missing_alt:
            warnings.append(
                f"{relative_document}: {inspector.images_missing_alt} image(s) missing an alt attribute."
            )

        for tag, attribute, raw_reference in inspector.local_references:
            try:
                parsed = urlsplit(raw_reference)
            except ValueError:
                errors.append(
                    f"{relative_document}: invalid {attribute} reference {raw_reference[:160]!r}."
                )
                continue
            if parsed.scheme or parsed.netloc:
                continue

            decoded_path = unquote(parsed.path)
            if "\\" in decoded_path:
                errors.append(
                    f"{relative_document}: unsafe local {attribute} reference {raw_reference[:160]!r}."
                )
                continue

            # A fragment-only (or query-plus-fragment) anchor points to this page.
            if not decoded_path:
                if tag == "a" and attribute == "href" and parsed.fragment:
                    local_reference_count += 1
                    fragment = unquote(parsed.fragment)
                    if fragment not in inspector.fragment_targets:
                        errors.append(
                            f"{relative_document}: missing local fragment target #{fragment[:120]}."
                        )
                continue

            # Extensionless anchor routes are commonly handled by client-side routers.
            # File-like links of every type (PDF, images, downloads, HTML, etc.) are
            # checked instead of limiting validation to .html and .htm.
            if tag == "a" and attribute == "href":
                suffix = Path(decoded_path).suffix.casefold()
                if not suffix and not decoded_path.endswith("/"):
                    continue

            target_path = (
                workspace / decoded_path.lstrip("/")
                if decoded_path.startswith("/")
                else document.parent / decoded_path
            )
            target = target_path.resolve()
            if not target.is_relative_to(workspace):
                errors.append(
                    f"{relative_document}: local {attribute} reference escapes the product workspace."
                )
                continue
            if target.is_dir():
                target = target / "index.html"
            local_reference_count += 1
            if not target.is_file():
                errors.append(
                    f"{relative_document}: missing local {attribute} target {decoded_path[:160]!r}."
                )
                continue

            if target.suffix.casefold() == ".css" and target not in stylesheet_paths:
                stylesheet_paths.append(target)

            if (
                tag == "a"
                and attribute == "href"
                and parsed.fragment
                and target.suffix.casefold() in {".html", ".htm"}
            ):
                fragment_targets = fragment_targets_for(target)
                fragment = unquote(parsed.fragment)
                if fragment_targets is None:
                    errors.append(
                        f"{relative_document}: could not validate fragment target in {decoded_path[:120]!r}."
                    )
                elif fragment not in fragment_targets:
                    errors.append(
                        f"{relative_document}: {decoded_path[:120]!r} is missing fragment target #{fragment[:120]}."
                    )


    # Follow local CSS imports and url() references from linked stylesheets. This
    # remains an offline filesystem check; external, data, blob and fragment URLs
    # are intentionally not fetched or treated as local files.
    css_queue = list(stylesheet_paths)
    scanned_stylesheets: set[Path] = set()
    while css_queue:
        stylesheet = css_queue.pop(0)
        try:
            resolved_stylesheet = stylesheet.resolve()
        except (OSError, RuntimeError, ValueError):
            errors.append("A local stylesheet path could not be resolved safely.")
            continue
        if resolved_stylesheet in scanned_stylesheets:
            continue
        scanned_stylesheets.add(resolved_stylesheet)
        if not resolved_stylesheet.is_relative_to(workspace):
            errors.append("A local stylesheet path escapes the product workspace.")
            continue

        stylesheet_name = resolved_stylesheet.relative_to(workspace).as_posix()
        try:
            css_source = resolved_stylesheet.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            errors.append(f"{stylesheet_name}: could not read valid UTF-8 CSS.")
            continue

        for raw_reference in _css_local_references(css_source):
            try:
                parsed = urlsplit(raw_reference)
            except ValueError:
                errors.append(
                    f"{stylesheet_name}: invalid local CSS reference {raw_reference[:160]!r}."
                )
                continue
            if parsed.scheme or parsed.netloc:
                continue

            decoded_path = unquote(parsed.path)
            if not decoded_path:
                continue
            if "\x00" in decoded_path or "\\" in decoded_path:
                errors.append(
                    f"{stylesheet_name}: unsafe local CSS reference {raw_reference[:160]!r}."
                )
                continue

            target_path = (
                workspace / decoded_path.lstrip("/")
                if decoded_path.startswith("/")
                else resolved_stylesheet.parent / decoded_path
            )
            try:
                target = target_path.resolve()
            except (OSError, RuntimeError, ValueError):
                errors.append(
                    f"{stylesheet_name}: local CSS reference could not be resolved safely."
                )
                continue
            if not target.is_relative_to(workspace):
                errors.append(
                    f"{stylesheet_name}: local CSS reference escapes the product workspace."
                )
                continue

            local_reference_count += 1
            if not target.is_file():
                errors.append(
                    f"{stylesheet_name}: missing local CSS target {decoded_path[:160]!r}."
                )
                continue
            if target.suffix.casefold() == ".css" and target not in scanned_stylesheets:
                css_queue.append(target)

    errors = list(dict.fromkeys(errors))
    warnings = list(dict.fromkeys(warnings))
    summary = (
        f"Checked {len(documents)} HTML document(s) and {local_reference_count} local reference(s): "
        f"{len(errors)} error(s), {len(warnings)} warning(s)."
    )
    diagnostic_lines = [
        *(f"ERROR: {item}" for item in errors[:80]),
        *(f"WARNING: {item}" for item in warnings[:80]),
    ]
    return {
        "status": "failed" if errors else "passed",
        "exit_code": 1 if errors else 0,
        "stdout": summary,
        "stderr": "\n".join(diagnostic_lines)[:40_000],
    }

async def _execute_job_as_current_user(job: dict) -> dict:
    """Run in a child already demoted to its per-job UID and GID."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="product-check-", dir="/tmp") as temporary:
        workdir = Path(temporary)
        workdir.chmod(0o700)
        _write_product_files(workdir, job.get("files"))
        if job.get("action") == "html_check":
            result = _html_check_job(workdir, job.get("path"))
            result["duration_ms"] = int((time.monotonic() - started) * 1000)
            return result
        if job.get("action") == "node_dependency_check":
            result = _node_dependency_check_job(workdir, job.get("path"))
            result["duration_ms"] = int((time.monotonic() - started) * 1000)
            return result
        if job.get("action") == "openapi_check":
            result = _openapi_check_job(workdir, job.get("path"))
            result["duration_ms"] = int((time.monotonic() - started) * 1000)
            return result
        if job.get("action") == "document_check":
            result = _document_check_job(workdir, job.get("path"))
            result["duration_ms"] = int((time.monotonic() - started) * 1000)
            return result
        if job.get("action") == "api_smoke_test":
            result = await _api_smoke_test_job(workdir, job.get("path"))
            result["duration_ms"] = int((time.monotonic() - started) * 1000)
            return result
        powershell_script_path = None
        if job.get("action") == "powershell_run":
            script = job.get("script")
            if not isinstance(script, str) or not script.strip():
                raise ValueError("powershell_run requires a non-empty PowerShell script.")
            if len(script.encode("utf-8")) > MAX_POWERSHELL_SCRIPT_BYTES:
                raise ValueError("PowerShell scripts are limited to 32 KB.")
            powershell_script_path = workdir / "__ai_ecosystem_task.ps1"
            powershell_script_path.write_text(script, encoding="utf-8")
            powershell_script_path.chmod(0o600)
        command = _command(job, workdir)
        powershell_action = job.get("action") == "powershell_run"
        environment = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            # Keep .NET/PowerShell runtime caches outside the returned product
            # workspace. Only relative-path project files are synchronized.
            "HOME": "/tmp" if powershell_action else str(workdir),
            "XDG_CACHE_HOME": "/tmp" if powershell_action else str(workdir / ".cache"),
            "TMPDIR": "/tmp",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PIP_NO_INDEX": "1",
            "PIP_CONFIG_FILE": "/dev/null",
            "npm_config_cache": str(workdir / ".npm-cache"),
            "npm_config_userconfig": "/dev/null",
            "npm_config_offline": "true",
            "npm_config_update_notifier": "false",
            "NODE_OPTIONS": "--max-old-space-size=384",
            "POWERSHELL_TELEMETRY_OPTOUT": "1",
            "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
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
            result = {
                "exit_code": exit_code,
                "status": "passed" if exit_code == 0 else "failed",
                "stdout": stdout.decode("utf-8", errors="replace"),
                "stderr": stderr.decode("utf-8", errors="replace"),
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
            if powershell_script_path is not None:
                powershell_script_path.unlink(missing_ok=True)
                result["files"] = _collect_git_files(workdir)
            return result
        except asyncio.TimeoutError:
            status = "timed_out"
            message = "Execution exceeded the sandbox time limit."
        except ValueError as exc:
            status = "output_limit"
            message = str(exc)
        finally:
            if powershell_script_path is not None:
                powershell_script_path.unlink(missing_ok=True)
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
    powershell = job.get("action") == "powershell_run"
    memory_limit = None if powershell else 512 * 1024 * 1024
    # .NET PowerShell loads more runtime assemblies than the smaller language
    # runners. Raise only its descriptor allowance; Docker still enforces the
    # container memory, CPU, process, filesystem, and network boundaries.
    nofile_limit = 256 if powershell else 64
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
    execute_mode = (
        "--execute-git-job" if job.get("action") in GIT_ACTIONS else "--execute-job"
    )
    process = await asyncio.create_subprocess_exec(
        "/usr/local/bin/python",
        "/runner.py",
        execute_mode,
        cwd="/tmp",
        env=environment,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
        preexec_fn=_limits(uid, gid, memory_limit, nofile_limit),
    )
    request = json.dumps(job, ensure_ascii=False).encode("utf-8")
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(request),
            timeout=max(1, min(timeout, 45)) + 5,
        )
        stdout_limit = (
            MAX_POWERSHELL_RESULT_BYTES
            if job.get("action") == "powershell_run"
            else (
                MAX_GIT_TOTAL_BYTES + MAX_GIT_OUTPUT_BYTES + 100_000
                if job.get("action") in GIT_ACTIONS
                else (MAX_OUTPUT_BYTES * 2) + 4_000
            )
        )
        if len(stdout) > stdout_limit or len(stderr) > 2_000:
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
        if job.get("action") not in ACTIONS | GIT_ACTIONS:
            raise ValueError("Unsupported sandbox action.")
        if job.get("action") in GIT_ACTIONS:
            repository_id = str(job.get("repository_id") or "")
            repository_uuid = uuid.UUID(repository_id)
            uid = 200_000 + (repository_uuid.int % 1_000_000_000)
            gid = 10_001
        else:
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
    for directory in (INBOX, PROCESSING, OUTBOX, JOBS / "repositories"):
        directory.mkdir(parents=True, exist_ok=True)
    (JOBS / "repositories").chmod(0o770)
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
    elif sys.argv[1:] == ["--execute-git-job"]:
        asyncio.run(execute_git_job_cli())
    else:
        asyncio.run(main())
