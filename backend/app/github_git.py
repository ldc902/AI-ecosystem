from __future__ import annotations

import base64
import io
import json
import re
import stat
import zipfile
import zlib
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import httpx

from app.products import (
    MAX_PRODUCT_FILES,
    MAX_PRODUCT_FILE_BYTES,
    MAX_PRODUCT_TOTAL_BYTES,
    validate_product_files,
)
from app.github_publish import (
    GITHUB_API_BASE_URL,
    GITHUB_API_VERSION,
    MAX_GITHUB_RESPONSE_BYTES,
    REPOSITORY_PATTERN,
    _safe_error,
    _validate_branch_component,
)


MAX_REMOTE_FILES = MAX_PRODUCT_FILES
MAX_REMOTE_BYTES = MAX_PRODUCT_TOTAL_BYTES
MAX_REMOTE_FILE_BYTES = MAX_PRODUCT_FILE_BYTES
MAX_REMOTE_ARCHIVE_BYTES = 32_000_000
MAX_BRANCHES = 100
MAX_PULL_REQUESTS = 50


def supports_github_remote(provider: Any | None) -> bool:
    """Only use the saved credential with the official GitHub API host."""
    from app.github_publish import supports_github_publish

    return supports_github_publish(provider)


def _validate_repository(value: str) -> tuple[str, str]:
    repository = str(value or "").strip()
    if not REPOSITORY_PATTERN.fullmatch(repository) or repository.endswith(".git"):
        raise ValueError("Use an explicit GitHub repository in owner/repository format.")
    owner, name = repository.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise ValueError("Use an explicit GitHub repository in owner/repository format.")
    return owner, name


async def _request(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    token: str | None,
    payload: dict[str, Any] | None = None,
    accepted_statuses: set[int] | None = None,
) -> Any:
    if token is not None and (not token or len(token) > 4096):
        raise ValueError("The saved GitHub credential is invalid.")
    if not token and method.upper() != "GET":
        raise ValueError("GitHub write operations require an enabled saved GitHub credential.")
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
        "Content-Type": "application/json",
        "User-Agent": "AI-Ecosystem",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        async with client.stream(
            method,
            GITHUB_API_BASE_URL + path,
            headers=headers,
            json=payload,
        ) as response:
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_GITHUB_RESPONSE_BYTES:
                    raise RuntimeError("GitHub returned a response larger than the bounded API limit.")
            allowed = accepted_statuses or {200}
            if response.status_code not in allowed:
                try:
                    document = json.loads(bytes(body).decode("utf-8"))
                    detail = document.get("message") if isinstance(document, dict) else None
                except (UnicodeDecodeError, json.JSONDecodeError):
                    detail = None
                raise RuntimeError(_safe_error(
                    f"GitHub returned HTTP {response.status_code}: {detail or 'request rejected'}",
                    token or "",
                ))
            if response.status_code == 204 or not body:
                return {}
            content_type = response.headers.get("content-type", "").lower()
            if "json" not in content_type:
                raise RuntimeError("GitHub returned an unexpected response type.")
    except httpx.TimeoutException as exc:
        raise RuntimeError("GitHub operation timed out.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("GitHub operation could not reach the official API.") from exc

    try:
        return json.loads(bytes(body).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("GitHub returned invalid JSON.") from exc


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(25.0, connect=8.0),
        follow_redirects=False,
    )


def _repo_path(owner: str, repository: str) -> str:
    return f"/repos/{quote(owner, safe='')}/{quote(repository, safe='')}"


def _require_repo_document(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict) or document.get("archived"):
        if isinstance(document, dict) and document.get("archived"):
            raise RuntimeError("The GitHub repository is archived.")
        raise RuntimeError("GitHub returned an invalid repository document.")
    return document


def _safe_snapshot(files: Any) -> dict[str, str]:
    safe = validate_product_files(files)
    if len(safe) > MAX_REMOTE_FILES:
        raise ValueError(f"GitHub synchronization supports at most {MAX_REMOTE_FILES} text files.")
    total = 0
    for path, content in safe.items():
        encoded = content.encode("utf-8")
        if len(encoded) > MAX_REMOTE_FILE_BYTES:
            raise ValueError(f"GitHub file '{path}' exceeds the {MAX_REMOTE_FILE_BYTES}-byte synchronization limit.")
        total += len(encoded)
    if total > MAX_REMOTE_BYTES:
        raise ValueError(f"GitHub source snapshot exceeds the {MAX_REMOTE_BYTES}-byte synchronization limit.")
    return safe


async def _repository_and_branch(
    client: httpx.AsyncClient,
    token: str | None,
    repository: str,
    branch: str | None = None,
) -> tuple[dict[str, Any], str, str, str]:
    owner, repo = _validate_repository(repository)
    prefix = _repo_path(owner, repo)
    info = _require_repo_document(await _request(client, "GET", prefix, token=token))
    default_branch = str(info.get("default_branch") or "").strip()
    selected_branch = _validate_branch_component(branch or default_branch)
    if not default_branch:
        raise RuntimeError("GitHub did not return a default branch.")
    reference = await _request(
        client,
        "GET",
        prefix + "/git/ref/heads/" + quote(selected_branch, safe="/"),
        token=token,
    )
    sha = str((reference.get("object") or {}).get("sha") or "")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise RuntimeError("GitHub did not return a valid branch commit SHA.")
    return info, default_branch, selected_branch, sha


async def _download_repository_archive(
    token: str | None,
    repository: str,
    commit_sha: str,
) -> bytes:
    """Download one pinned GitHub ZIP using bounded, validated redirects."""
    if token is not None and (not token or len(token) > 4096):
        raise ValueError("The saved GitHub credential is invalid.")
    owner, repo = _validate_repository(repository)
    if not re.fullmatch(r"[0-9a-fA-F]{40}", str(commit_sha or "")):
        raise ValueError("GitHub archive downloads require a verified commit SHA.")

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
        "User-Agent": "AI-Ecosystem",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    current_url = (
        GITHUB_API_BASE_URL
        + _repo_path(owner, repo)
        + "/zipball/"
        + quote(commit_sha, safe="")
    )
    allowed_hosts = {"api.github.com", "codeload.github.com"}
    redirect_statuses = {301, 302, 303, 307, 308}

    def validate_archive_url(value: str) -> str:
        parsed = urlsplit(value)
        try:
            port = parsed.port
        except ValueError as exc:
            raise RuntimeError("GitHub archive download returned an invalid redirect URL.") from exc
        if (
            parsed.scheme != "https"
            or parsed.hostname not in allowed_hosts
            or port not in {None, 443}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            raise RuntimeError("GitHub archive download redirected to an unsupported host.")
        return parsed.hostname

    try:
        timeout = httpx.Timeout(60.0, connect=8.0)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as archive_client:
            for redirect_index in range(6):
                current_host = validate_archive_url(current_url)
                async with archive_client.stream(
                    "GET", current_url, headers=headers
                ) as response:
                    if response.status_code in redirect_statuses:
                        location = str(response.headers.get("location") or "").strip()
                        if not location:
                            raise RuntimeError("GitHub archive redirect did not include a target URL.")
                        if redirect_index >= 5:
                            raise RuntimeError("GitHub archive download exceeded the redirect limit.")
                        next_url = urljoin(current_url, location)
                        next_host = validate_archive_url(next_url)
                        # The archive is public-readable; do not forward a saved API
                        # bearer credential to codeload or any other host.
                        if next_host != current_host:
                            headers.pop("Authorization", None)
                        current_url = next_url
                        continue

                    if response.status_code != 200:
                        body = bytearray()
                        async for chunk in response.aiter_bytes():
                            body.extend(chunk)
                            if len(body) > 64_000:
                                break
                        try:
                            document = json.loads(bytes(body).decode("utf-8"))
                            detail = document.get("message") if isinstance(document, dict) else None
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            detail = None
                        raise RuntimeError(_safe_error(
                            f"GitHub returned HTTP {response.status_code}: {detail or 'archive download rejected'}",
                            token or "",
                        ))

                    declared_length = response.headers.get("content-length")
                    if declared_length:
                        try:
                            declared_size = int(declared_length)
                        except ValueError as exc:
                            raise RuntimeError("GitHub returned an invalid archive size header.") from exc
                        if declared_size > MAX_REMOTE_ARCHIVE_BYTES:
                            raise ValueError("GitHub repository archive exceeds the bounded download limit.")

                    archive_bytes = bytearray()
                    async for chunk in response.aiter_bytes():
                        archive_bytes.extend(chunk)
                        if len(archive_bytes) > MAX_REMOTE_ARCHIVE_BYTES:
                            raise ValueError("GitHub repository archive exceeds the bounded download limit.")
                    if not archive_bytes:
                        raise RuntimeError("GitHub returned an empty repository archive.")
                    return bytes(archive_bytes)
            raise RuntimeError("GitHub archive download exceeded the redirect limit.")
    except httpx.TimeoutException as exc:
        raise RuntimeError("GitHub repository archive download timed out.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("GitHub repository archive download could not reach the official service.") from exc


def _files_from_repository_archive(archive_bytes: bytes) -> tuple[dict[str, str], list[str]]:
    """Read a bounded ZIP in memory; never extract archive paths to the filesystem."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except (OSError, zipfile.BadZipFile) as exc:
        raise RuntimeError("GitHub returned an invalid repository ZIP archive.") from exc

    files: dict[str, str] = {}
    excluded_paths: list[str] = []
    archive_root: str | None = None
    total_declared = 0

    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_REMOTE_FILES * 8:
            raise ValueError("GitHub repository archive contains too many entries.")
        for entry in entries:
            raw_name = str(entry.filename or "")
            if not raw_name or chr(92) in raw_name or chr(0) in raw_name:
                raise ValueError("GitHub archive contains an unsafe file path.")
            path = raw_name.rstrip("/")
            parts = path.split("/")
            if not path or any(part in {"", ".", ".."} for part in parts):
                raise ValueError("GitHub archive contains an unsafe file path.")
            if len(parts) == 1 and entry.is_dir():
                if ":" in parts[0]:
                    raise ValueError("GitHub archive contains an unsafe repository root.")
                if archive_root is None:
                    archive_root = parts[0]
                elif parts[0] != archive_root:
                    raise ValueError("GitHub archive contains more than one repository root.")
                continue
            if len(parts) < 2 or ":" in parts[0]:
                raise ValueError("GitHub archive contains an unsafe file path.")
            if archive_root is None:
                archive_root = parts[0]
            elif parts[0] != archive_root:
                raise ValueError("GitHub archive contains more than one repository root.")

            # Directory records and non-regular entries (for example symlinks)
            # are never imported as source files.
            if entry.is_dir():
                continue
            unix_mode = (entry.external_attr >> 16) & 0xFFFF
            file_type = stat.S_IFMT(unix_mode)
            if file_type not in {0, stat.S_IFREG}:
                continue

            relative_path = "/".join(parts[1:])
            if not relative_path:
                continue
            if relative_path.rsplit("/", 1)[-1].casefold() == ".env.example":
                excluded_paths.append(relative_path)
                continue
            if entry.file_size < 0 or entry.file_size > MAX_REMOTE_FILE_BYTES:
                raise ValueError(
                    f"GitHub file '{relative_path}' exceeds the supported text-file limit."
                )
            total_declared += entry.file_size
            if total_declared > MAX_REMOTE_BYTES or len(files) >= MAX_REMOTE_FILES:
                raise ValueError(
                    f"GitHub repository exceeds the supported {MAX_REMOTE_FILES}-file / "
                    f"{MAX_REMOTE_BYTES}-byte source limit."
                )
            if relative_path in files:
                raise ValueError(f"GitHub archive contains a duplicate file path: {relative_path}.")
            try:
                # Read at most one byte beyond the product-file limit. This also
                # bounds actual decompression, rather than trusting ZIP metadata.
                with archive.open(entry, "r") as source:
                    raw_content = source.read(MAX_REMOTE_FILE_BYTES + 1)
                if len(raw_content) > MAX_REMOTE_FILE_BYTES:
                    raise ValueError(
                        f"GitHub file '{relative_path}' exceeds the supported text-file limit."
                    )
                content = raw_content.decode("utf-8")
            except (OSError, RuntimeError, NotImplementedError, zlib.error, zipfile.BadZipFile, UnicodeDecodeError) as exc:
                raise ValueError(
                    f"GitHub file '{relative_path}' is binary, corrupt, or not valid UTF-8 text."
                ) from exc
            if len(raw_content) != entry.file_size:
                raise ValueError(f"GitHub file '{relative_path}' did not match its declared size.")
            files[relative_path] = content

    safe_files = _safe_snapshot(files)
    if not safe_files:
        raise ValueError("The GitHub repository archive contains no supported text source files.")
    return safe_files, sorted(excluded_paths)


async def _fetch_snapshot(
    client: httpx.AsyncClient,
    token: str | None,
    repository: str,
    branch: str | None = None,
) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    prefix = _repo_path(owner, repo)
    info, default_branch, selected_branch, commit_sha = await _repository_and_branch(
        client, token, repository, branch
    )
    commit = await _request(
        client, "GET", prefix + "/git/commits/" + quote(commit_sha, safe=""), token=token
    )
    tree_sha = str((commit.get("tree") or {}).get("sha") or "")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", tree_sha):
        raise RuntimeError("GitHub did not return a valid source tree SHA.")
    archive_bytes = await _download_repository_archive(token, repository, commit_sha)
    safe_files, excluded_paths = _files_from_repository_archive(archive_bytes)
    return {
        "repository": f"{owner}/{repo}",
        "branch": selected_branch,
        "default_branch": default_branch,
        "commit_sha": commit_sha,
        "tree_sha": tree_sha,
        "files": safe_files,
        "excluded_files": sorted(excluded_paths),
        "permissions": info.get("permissions") if isinstance(info.get("permissions"), dict) else {},
        "private": bool(info.get("private")),
        "html_url": str(info.get("html_url") or f"https://github.com/{owner}/{repo}"),
    }


async def list_github_repositories(token: str, limit: int = 30) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit), 50))
    async with _client() as client:
        response = await _request(
            client, "GET",
            f"/user/repos?per_page={safe_limit}&sort=updated&affiliation=owner,collaborator,organization_member",
            token=token,
        )
    if not isinstance(response, list):
        raise RuntimeError("GitHub returned an invalid repository list.")
    return {
        "repositories": [
            {
                "full_name": item.get("full_name"),
                "private": item.get("private"),
                "default_branch": item.get("default_branch"),
                "permissions": item.get("permissions") or {},
                "html_url": item.get("html_url"),
                "archived": bool(item.get("archived")),
                "description": str(item.get("description") or "")[:500],
            }
            for item in response[:safe_limit]
            if isinstance(item, dict)
        ]
    }


async def inspect_github_repository(token: str | None, repository: str) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    async with _client() as client:
        info = _require_repo_document(await _request(
            client, "GET", _repo_path(owner, repo), token=token
        ))
    permissions = info.get("permissions") if isinstance(info.get("permissions"), dict) else {}
    return {
        "repository": f"{owner}/{repo}",
        "private": bool(info.get("private")),
        "archived": bool(info.get("archived")),
        "default_branch": info.get("default_branch"),
        "html_url": info.get("html_url"),
        "description": str(info.get("description") or "")[:1000],
        "permissions": {
            key: bool(permissions.get(key))
            for key in ("pull", "triage", "push", "maintain", "admin")
            if key in permissions
        } if token else {},
        "size_kb": info.get("size"),
        "message": (
            "Effective permissions are the permissions granted to the saved GitHub credential for this repository."
            if token else
            "Public repository metadata was inspected anonymously; credential-specific permission details are unavailable."
        ),
    }


async def list_github_branches(token: str | None, repository: str) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    async with _client() as client:
        response = await _request(
            client, "GET", _repo_path(owner, repo) + "/branches?per_page=100",
            token=token,
        )
    if not isinstance(response, list):
        raise RuntimeError("GitHub returned an invalid branch list.")
    return {
        "repository": f"{owner}/{repo}",
        "branches": [
            {
                "name": item.get("name"),
                "commit_sha": (item.get("commit") or {}).get("sha"),
                "protected": bool(item.get("protected")),
            }
            for item in response[:MAX_BRANCHES]
            if isinstance(item, dict)
        ],
    }


async def clone_github_repository(
    token: str | None, repository: str, branch: str | None = None
) -> dict[str, Any]:
    async with _client() as client:
        return await _fetch_snapshot(client, token, repository, branch)



async def list_github_commits(
    token: str | None,
    repository: str,
    branch: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """List recent commits from a named repository's selected/default branch."""
    owner, repo = _validate_repository(repository)
    safe_limit = max(1, min(int(limit), 50))
    prefix = _repo_path(owner, repo)
    async with _client() as client:
        info = _require_repo_document(await _request(client, "GET", prefix, token=token))
        default_branch = str(info.get("default_branch") or "").strip()
        if not default_branch:
            raise RuntimeError("GitHub did not return a default branch.")
        selected_branch = _validate_branch_component(branch or default_branch)
        response = await _request(
            client,
            "GET",
            prefix + "/commits?sha=" + quote(selected_branch, safe="/")
            + f"&per_page={safe_limit}",
            token=token,
        )
    if not isinstance(response, list):
        raise RuntimeError("GitHub returned an invalid commit history.")
    return {
        "repository": f"{owner}/{repo}",
        "branch": selected_branch,
        "default_branch": default_branch,
        "commits": [
            {
                "sha": str(item.get("sha") or ""),
                "message": str(((item.get("commit") or {}).get("message")) or "")[:2000],
                "author": ((item.get("commit") or {}).get("author") or {}).get("name"),
                "author_date": ((item.get("commit") or {}).get("author") or {}).get("date"),
                "committer": ((item.get("commit") or {}).get("committer") or {}).get("name"),
                "committer_date": ((item.get("commit") or {}).get("committer") or {}).get("date"),
                "url": item.get("html_url"),
            }
            for item in response[:safe_limit]
            if isinstance(item, dict)
        ],
    }


async def inspect_github_commit(
    token: str | None,
    repository: str,
    commit_sha: str,
) -> dict[str, Any]:
    """Inspect one commit and its changed-file metadata without writing to GitHub."""
    owner, repo = _validate_repository(repository)
    sha = str(commit_sha or "").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise ValueError("Provide a valid 40-character commit SHA.")
    async with _client() as client:
        document = await _request(
            client,
            "GET",
            _repo_path(owner, repo) + "/commits/" + quote(sha, safe=""),
            token=token,
        )
    if not isinstance(document, dict) or not isinstance(document.get("commit"), dict):
        raise RuntimeError("GitHub returned an invalid commit document.")
    commit_document = document["commit"]
    stats = document.get("stats") if isinstance(document.get("stats"), dict) else {}
    raw_files = document.get("files") if isinstance(document.get("files"), list) else []
    files = [
        {
            "filename": str(item.get("filename") or "")[:500],
            "status": str(item.get("status") or "")[:80],
            "additions": int(item.get("additions") or 0),
            "deletions": int(item.get("deletions") or 0),
            "changes": int(item.get("changes") or 0),
            "patch": str(item.get("patch") or "")[:6000],
        }
        for item in raw_files[:100]
        if isinstance(item, dict)
    ]
    return {
        "repository": f"{owner}/{repo}",
        "sha": str(document.get("sha") or sha),
        "message": str(commit_document.get("message") or "")[:4000],
        "author": commit_document.get("author") or {},
        "committer": commit_document.get("committer") or {},
        "parents": [
            str(item.get("sha") or "")
            for item in (document.get("parents") or [])[:20]
            if isinstance(item, dict)
        ],
        "url": document.get("html_url"),
        "stats": {
            "total": int(stats.get("total") or 0),
            "additions": int(stats.get("additions") or 0),
            "deletions": int(stats.get("deletions") or 0),
        },
        "changed_files": files,
        "changed_files_returned": len(files),
    }


def _three_way_merge(
    base_files: dict[str, str],
    local_files: dict[str, str],
    remote_files: dict[str, str],
) -> tuple[dict[str, str], list[str]]:
    missing = object()
    merged: dict[str, str] = {}
    conflicts: list[str] = []
    all_paths = sorted(set(base_files) | set(local_files) | set(remote_files))
    for path in all_paths:
        base = base_files.get(path, missing)
        local = local_files.get(path, missing)
        remote = remote_files.get(path, missing)
        if local == base:
            selected = remote
        elif remote == base:
            selected = local
        elif local == remote:
            selected = local
        else:
            conflicts.append(path)
            continue
        if selected is not missing:
            merged[path] = selected
    return merged, conflicts


async def pull_github_repository(
    token: str | None,
    *,
    repository: str,
    branch: str,
    current_files: dict[str, str],
    tracked_repository: str | None,
    tracked_branch: str | None,
    tracked_sha: str | None,
    base_files: dict[str, str] | None,
) -> dict[str, Any]:
    if tracked_repository != repository or tracked_branch != branch or not tracked_sha or base_files is None:
        raise ValueError(
            "This workspace product is not tracking that GitHub repository and branch. Clone it first or create a remote branch for this product."
        )
    safe_local = _safe_snapshot(current_files)
    safe_base = _safe_snapshot(base_files)
    snapshot = await clone_github_repository(token, repository, branch)
    if snapshot["commit_sha"] == tracked_sha:
        return {
            **snapshot,
            "files": safe_local,
            "base_files": safe_base,
            "status": "up_to_date",
            "conflicts": [],
        }
    merged, conflicts = _three_way_merge(safe_base, safe_local, snapshot["files"])
    if conflicts:
        return {
            **snapshot,
            "files": safe_local,
            "base_files": safe_base,
            "status": "conflict",
            "conflicts": conflicts[:100],
            "message": "Remote changes conflict with local product edits. No files or upstream tracking metadata were changed.",
        }
    return {
        **snapshot,
        "files": _safe_snapshot(merged),
        "base_files": snapshot["files"],
        "status": "pulled",
        "conflicts": [],
    }


async def create_github_branch(
    token: str,
    *,
    repository: str,
    branch: str,
    source_branch: str | None = None,
) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    selected = _validate_branch_component(branch)
    async with _client() as client:
        info = _require_repo_document(await _request(client, "GET", _repo_path(owner, repo), token=token))
        default_branch = str(info.get("default_branch") or "")
        if selected == default_branch:
            raise ValueError("A new review branch must not reuse the repository's default branch.")
        _, _, base_branch, base_sha = await _repository_and_branch(
            client, token, repository, source_branch or default_branch
        )
        created = await _request(
            client, "POST", _repo_path(owner, repo) + "/git/refs",
            token=token,
            payload={"ref": "refs/heads/" + selected, "sha": base_sha},
            accepted_statuses={201},
        )
    if str(created.get("ref") or "") != "refs/heads/" + selected:
        raise RuntimeError("GitHub returned a different branch reference than requested.")
    return {
        "repository": f"{owner}/{repo}",
        "branch": selected,
        "source_branch": base_branch,
        "base_sha": base_sha,
        "branch_url": f"https://github.com/{owner}/{repo}/tree/{quote(selected, safe='/')}",
        "status": "created",
    }


async def push_github_product(
    token: str,
    *,
    repository: str,
    branch: str,
    files: dict[str, str],
    tracked_sha: str,
    base_files: dict[str, str],
    commit_message: str,
) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    selected = _validate_branch_component(branch)
    safe_files = _safe_snapshot(files)
    safe_base = _safe_snapshot(base_files)
    clean_message = " ".join(str(commit_message or "").split())
    if not clean_message or len(clean_message) > 500:
        raise ValueError("Commit messages must contain 1 to 500 characters.")
    prefix = _repo_path(owner, repo)
    async with _client() as client:
        info = _require_repo_document(await _request(client, "GET", prefix, token=token))
        default_branch = str(info.get("default_branch") or "")
        if selected == default_branch:
            raise ValueError("Direct pushes to the repository's default branch are disabled. Push to a review branch and open a pull request.")
        permissions = info.get("permissions")
        if isinstance(permissions, dict) and permissions.get("push") is False:
            raise RuntimeError("The saved GitHub credential does not have push permission for this repository.")
        current = await _request(
            client, "GET", prefix + "/git/ref/heads/" + quote(selected, safe="/"), token=token
        )
        current_sha = str((current.get("object") or {}).get("sha") or "")
        if current_sha != tracked_sha:
            raise RuntimeError(
                "The remote branch has advanced since the last fetch. Pull and review remote changes before pushing; no remote refs were changed."
            )
        snapshot = await _fetch_snapshot(client, token, repository, selected)
        remote_files = snapshot["files"]
        if remote_files != safe_base:
            raise RuntimeError(
                "The saved upstream snapshot does not match the selected remote branch. Pull and review the branch before pushing; no remote refs were changed."
            )
        changed_entries: list[dict[str, Any]] = []
        for path in sorted(set(safe_base) | set(safe_files)):
            old = safe_base.get(path)
            new = safe_files.get(path)
            if old == new:
                continue
            if new is None:
                changed_entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
            else:
                changed_entries.append({"path": path, "mode": "100644", "type": "blob", "content": new})
        if not changed_entries:
            return {
                "repository": f"{owner}/{repo}",
                "branch": selected,
                "commit_sha": current_sha,
                "status": "up_to_date",
                "changed_files": 0,
                "base_files": remote_files,
                "message": "There are no local changes to push.",
            }

        base_commit = await _request(
            client, "GET", prefix + "/git/commits/" + quote(current_sha, safe=""), token=token
        )
        base_tree_sha = str((base_commit.get("tree") or {}).get("sha") or "")
        tree = await _request(
            client, "POST", prefix + "/git/trees", token=token,
            payload={"base_tree": base_tree_sha, "tree": changed_entries},
            accepted_statuses={201},
        )
        new_tree_sha = str(tree.get("sha") or "")
        commit = await _request(
            client, "POST", prefix + "/git/commits", token=token,
            payload={
                "message": clean_message,
                "tree": new_tree_sha,
                "parents": [current_sha],
            },
            accepted_statuses={201},
        )
        new_commit_sha = str(commit.get("sha") or "")
        updated = await _request(
            client,
            "PATCH",
            prefix + "/git/refs/heads/" + quote(selected, safe="/"),
            token=token,
            payload={"sha": new_commit_sha, "force": False},
        )
    if not re.fullmatch(r"[0-9a-fA-F]{40}", new_commit_sha):
        raise RuntimeError("GitHub did not return a valid commit SHA.")
    if updated.get("ref") not in (None, "refs/heads/" + selected):
        raise RuntimeError("GitHub updated an unexpected branch reference.")
    return {
        "repository": f"{owner}/{repo}",
        "branch": selected,
        "commit_sha": new_commit_sha,
        "commit_url": f"https://github.com/{owner}/{repo}/commit/{new_commit_sha}",
        "branch_url": f"https://github.com/{owner}/{repo}/tree/{quote(selected, safe='/')}",
        "status": "pushed",
        "changed_files": len(changed_entries),
        "base_files": safe_files,
        "message": "Workspace changes were committed to the requested review branch. The default branch was not modified.",
    }



async def commit_github_file(
    token: str,
    *,
    repository: str,
    path: str,
    append_text: str,
    commit_message: str,
    run_id: str,
) -> dict[str, Any]:
    """Append text to one explicitly selected file on a new AI Ecosystem review branch."""
    owner, repo = _validate_repository(repository)
    selected_path = str(path or "").strip().replace("\\", "/")
    path_parts = selected_path.split("/")
    if (
        not selected_path
        or selected_path.startswith("/")
        or any(part in {"", ".", ".."} for part in path_parts)
        or "\x00" in selected_path
        or len(selected_path) > 500
    ):
        raise ValueError("Provide a safe relative repository file path.")
    addition = str(append_text or "").strip()
    if not addition or len(addition) > 20_000:
        raise ValueError("The commit text must contain 1 to 20,000 characters.")
    clean_message = " ".join(str(commit_message or "").split())
    if not clean_message or len(clean_message) > 500:
        raise ValueError("Commit messages must contain 1 to 500 characters.")

    branch = autonomous_git_branch_name(f"{repo}-test-commit", run_id)
    prefix = _repo_path(owner, repo)
    async with _client() as client:
        info = _require_repo_document(await _request(client, "GET", prefix, token=token))
        permissions = info.get("permissions")
        if isinstance(permissions, dict) and permissions.get("push") is False:
            raise RuntimeError("The saved GitHub credential does not have push permission for this repository.")

        default_branch = str(info.get("default_branch") or "").strip()
        if not default_branch:
            raise RuntimeError("GitHub did not return a default branch.")

        _, _, source_branch, base_sha = await _repository_and_branch(
            client, token, repository, default_branch
        )
        created = await _request(
            client,
            "POST",
            prefix + "/git/refs",
            token=token,
            payload={"ref": "refs/heads/" + branch, "sha": base_sha},
            accepted_statuses={201},
        )
        if str(created.get("ref") or "") != "refs/heads/" + branch:
            raise RuntimeError("GitHub returned a different review branch than requested.")

        contents_path = prefix + "/contents/" + quote(selected_path, safe="/")
        file_document = await _request(
            client,
            "GET",
            contents_path + "?ref=" + quote(branch, safe=""),
            token=token,
        )
        if not isinstance(file_document, dict) or file_document.get("type") != "file":
            raise RuntimeError("GitHub did not return the selected repository file.")
        file_sha = str(file_document.get("sha") or "")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", file_sha):
            raise RuntimeError("GitHub did not return a valid file SHA.")
        if str(file_document.get("encoding") or "").lower() != "base64":
            raise RuntimeError("GitHub returned the selected file in an unsupported encoding.")
        try:
            original = base64.b64decode(
                "".join(str(file_document.get("content") or "").split()),
                validate=True,
            ).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise RuntimeError("The selected file is not valid UTF-8 text.") from exc

        separator = "" if not original or original.endswith("\n") else "\n"
        updated_content = original + separator + "\n" + addition + "\n"
        if len(updated_content.encode("utf-8")) > MAX_REMOTE_FILE_BYTES:
            raise ValueError("The updated file exceeds the 300 KB GitHub file limit.")
        updated = await _request(
            client,
            "PUT",
            contents_path,
            token=token,
            payload={
                "message": clean_message,
                "content": base64.b64encode(updated_content.encode("utf-8")).decode("ascii"),
                "branch": branch,
                "sha": file_sha,
            },
            accepted_statuses={200},
        )

    commit = updated.get("commit") if isinstance(updated, dict) else None
    commit_sha = str((commit or {}).get("sha") or "")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", commit_sha):
        raise RuntimeError("GitHub did not return a valid commit SHA after updating the file.")
    return {
        "repository": f"{owner}/{repo}",
        "path": selected_path,
        "branch": branch,
        "source_branch": source_branch,
        "commit_sha": commit_sha,
        "commit_url": str((commit or {}).get("html_url") or f"https://github.com/{owner}/{repo}/commit/{commit_sha}"),
        "branch_url": f"https://github.com/{owner}/{repo}/tree/{quote(branch, safe='/')}",
        "status": "committed",
        "message": (
            f"Appended the requested text to {selected_path} and committed it on {branch}. "
            "The repository default branch was not changed."
        ),
    }



async def list_github_pull_requests(
    token: str | None, repository: str, state: str = "open", limit: int = 20
) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    safe_state = state if state in {"open", "closed", "all"} else "open"
    safe_limit = max(1, min(int(limit), MAX_PULL_REQUESTS))
    async with _client() as client:
        response = await _request(
            client, "GET",
            _repo_path(owner, repo) + f"/pulls?state={safe_state}&per_page={safe_limit}&sort=updated&direction=desc",
            token=token,
        )
    if not isinstance(response, list):
        raise RuntimeError("GitHub returned an invalid pull-request list.")
    return {
        "repository": f"{owner}/{repo}",
        "pull_requests": [
            {
                "number": item.get("number"),
                "title": str(item.get("title") or "")[:500],
                "state": item.get("state"),
                "draft": bool(item.get("draft")),
                "merged": bool(item.get("merged_at")),
                "head": (item.get("head") or {}).get("ref"),
                "base": (item.get("base") or {}).get("ref"),
                "url": item.get("html_url"),
                "updated_at": item.get("updated_at"),
            }
            for item in response[:safe_limit]
            if isinstance(item, dict)
        ],
    }


async def inspect_github_pull_request(token: str | None, repository: str, number: int) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    if not 1 <= int(number) <= 2_147_483_647:
        raise ValueError("Provide a valid pull request number.")
    prefix = _repo_path(owner, repo) + f"/pulls/{int(number)}"
    async with _client() as client:
        pull = await _request(client, "GET", prefix, token=token)
        changed = await _request(client, "GET", prefix + "/files?per_page=50", token=token)
    if not isinstance(changed, list):
        changed = []
    head = pull.get("head") or {}
    base = pull.get("base") or {}
    return {
        "repository": f"{owner}/{repo}",
        "number": pull.get("number"),
        "title": str(pull.get("title") or "")[:500],
        "body": str(pull.get("body") or "")[:20_000],
        "state": pull.get("state"),
        "draft": bool(pull.get("draft")),
        "merged": bool(pull.get("merged_at")),
        "mergeable": pull.get("mergeable"),
        "mergeable_state": pull.get("mergeable_state"),
        "head": {"branch": head.get("ref"), "sha": (head.get("sha") or ""), "repo": (head.get("repo") or {}).get("full_name")},
        "base": {"branch": base.get("ref"), "sha": (base.get("sha") or ""), "repo": (base.get("repo") or {}).get("full_name")},
        "url": pull.get("html_url"),
        "changed_files": [
            {
                "filename": item.get("filename"),
                "status": item.get("status"),
                "additions": item.get("additions"),
                "deletions": item.get("deletions"),
                "patch": str(item.get("patch") or "")[:6000],
            }
            for item in changed[:50]
            if isinstance(item, dict)
        ],
    }


async def create_github_pull_request(
    token: str,
    *,
    repository: str,
    head: str,
    base: str,
    title: str,
    body: str = "",
    draft: bool = False,
) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    head_branch = _validate_branch_component(head)
    base_branch = _validate_branch_component(base)
    clean_title = " ".join(str(title or "").split())
    clean_body = str(body or "").strip()
    if not clean_title or len(clean_title) > 500 or len(clean_body) > 50_000:
        raise ValueError("Pull-request title must be 1–500 characters and body at most 50,000 characters.")
    if head_branch == base_branch:
        raise ValueError("A pull request must compare two different branches.")
    async with _client() as client:
        info = _require_repo_document(await _request(client, "GET", _repo_path(owner, repo), token=token))
        default_branch = str(info.get("default_branch") or "")
        if base_branch != default_branch:
            # Non-default bases are allowed, but the selected base must exist.
            await _repository_and_branch(client, token, repository, base_branch)
        await _repository_and_branch(client, token, repository, head_branch)
        pr = await _request(
            client, "POST", _repo_path(owner, repo) + "/pulls",
            token=token,
            payload={
                "title": clean_title,
                "head": head_branch,
                "base": base_branch,
                "body": clean_body,
                "draft": bool(draft),
            },
            accepted_statuses={201},
        )
    url = str(pr.get("html_url") or "")
    if not url.startswith(f"https://github.com/{owner}/{repo}/pull/"):
        raise RuntimeError("GitHub did not return a valid pull-request URL.")
    return {
        "repository": f"{owner}/{repo}",
        "number": pr.get("number"),
        "title": clean_title,
        "head": head_branch,
        "base": base_branch,
        "state": pr.get("state"),
        "draft": bool(pr.get("draft")),
        "url": url,
        "status": "created",
    }


async def merge_github_pull_request(
    token: str,
    *,
    repository: str,
    number: int,
    merge_method: str = "squash",
    commit_title: str | None = None,
    commit_message: str | None = None,
) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    if not 1 <= int(number) <= 2_147_483_647:
        raise ValueError("Provide a valid pull request number.")
    if merge_method not in {"merge", "squash", "rebase"}:
        raise ValueError("Merge method must be merge, squash, or rebase.")
    payload: dict[str, Any] = {"merge_method": merge_method}
    if commit_title:
        payload["commit_title"] = " ".join(str(commit_title).split())[:500]
    if commit_message:
        payload["commit_message"] = str(commit_message).strip()[:50_000]
    async with _client() as client:
        result = await _request(
            client, "PUT", _repo_path(owner, repo) + f"/pulls/{int(number)}/merge",
            token=token,
            payload=payload,
            accepted_statuses={200},
        )
    if result.get("merged") is not True:
        raise RuntimeError(str(result.get("message") or "GitHub did not confirm that the pull request was merged.")[:1000])
    return {
        "repository": f"{owner}/{repo}",
        "number": int(number),
        "merged": True,
        "merge_sha": result.get("sha"),
        "message": str(result.get("message") or "Pull request merged."),
        "status": "merged",
    }


async def submit_github_pull_request_review(
    token: str,
    *,
    repository: str,
    number: int,
    event: str,
    body: str,
) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    if not 1 <= int(number) <= 2_147_483_647:
        raise ValueError("Provide a valid pull request number.")
    if event not in {"COMMENT", "APPROVE", "REQUEST_CHANGES"}:
        raise ValueError("Review event must be COMMENT, APPROVE, or REQUEST_CHANGES.")
    clean_body = str(body or "").strip()
    if not clean_body or len(clean_body) > 20_000:
        raise ValueError("A pull request review must contain 1–20,000 characters.")
    async with _client() as client:
        result = await _request(
            client, "POST", _repo_path(owner, repo) + f"/pulls/{int(number)}/reviews",
            token=token,
            payload={"event": event, "body": clean_body},
            accepted_statuses={200, 201},
        )
    return {
        "repository": f"{owner}/{repo}",
        "number": int(number),
        "review_id": result.get("id"),
        "state": result.get("state"),
        "submitted": True,
        "status": "review_submitted",
    }


async def get_github_commit_checks(token: str | None, repository: str, commit_sha: str) -> dict[str, Any]:
    owner, repo = _validate_repository(repository)
    if not re.fullmatch(r"[0-9a-fA-F]{40}", str(commit_sha or "")):
        raise ValueError("Provide a valid 40-character commit SHA.")
    prefix = _repo_path(owner, repo)
    async with _client() as client:
        status = await _request(
            client, "GET", prefix + "/commits/" + commit_sha + "/status", token=token
        )
        checks = await _request(
            client, "GET", prefix + "/commits/" + commit_sha + "/check-runs?per_page=50", token=token
        )
    runs = checks.get("check_runs") if isinstance(checks, dict) else []
    return {
        "repository": f"{owner}/{repo}",
        "commit_sha": commit_sha,
        "combined_status": status.get("state") if isinstance(status, dict) else None,
        "statuses": [
            {"context": item.get("context"), "state": item.get("state"), "description": item.get("description"), "target_url": item.get("target_url")}
            for item in (status.get("statuses") or [])[:50]
            if isinstance(item, dict)
        ] if isinstance(status, dict) else [],
        "check_runs": [
            {
                "name": item.get("name"),
                "status": item.get("status"),
                "conclusion": item.get("conclusion"),
                "html_url": item.get("html_url"),
            }
            for item in runs[:50]
            if isinstance(item, dict)
        ],
    }


AUTONOMOUS_GIT_BRANCH_PREFIX = "ai-ecosystem/"


def github_workspace_auto_read_allowed(
    product: Any | None,
    operation: str,
    repository: str | None,
) -> bool:
    """Limit automatic remote reads to the exact repository linked to an opted-in product."""
    if (
        product is None
        or not bool(getattr(product, "git_auto_push_enabled", False))
        or not str(getattr(product, "git_remote_repository", "") or "")
        or str(repository or "").strip().lower()
        != str(getattr(product, "git_remote_repository", "") or "").strip().lower()
    ):
        return False
    return operation in {
        "inspect_repository", "list_branches", "pull",
        "list_pull_requests", "inspect_pull_request", "check_ci",
    }


def github_workspace_auto_write_allowed(
    product: Any | None,
    operation: str,
    repository: str | None,
    *,
    branch: str | None = None,
    source_branch: str | None = None,
    draft: bool = False,
) -> bool:
    """Permit only product-scoped review-branch publishing explicitly enabled in workspace settings."""
    if (
        product is None
        or not bool(getattr(product, "git_auto_push_enabled", False))
        or not str(getattr(product, "git_remote_repository", "") or "")
        or str(repository or "").strip().lower()
        != str(getattr(product, "git_remote_repository", "") or "").strip().lower()
    ):
        return False

    tracked_branch = str(getattr(product, "git_remote_branch", "") or "").strip()
    selected = str(branch or "").strip()
    if operation == "create_branch":
        source = str(source_branch or tracked_branch).strip()
        return bool(
            selected
            and selected.startswith(AUTONOMOUS_GIT_BRANCH_PREFIX)
            and selected != tracked_branch
            and tracked_branch
            and not tracked_branch.startswith(AUTONOMOUS_GIT_BRANCH_PREFIX)
            and source == tracked_branch
        )
    if operation == "push":
        return bool(
            selected
            and selected == tracked_branch
            and selected.startswith(AUTONOMOUS_GIT_BRANCH_PREFIX)
        )
    if operation == "create_pull_request":
        return bool(
            bool(getattr(product, "git_auto_draft_pr_enabled", False))
            and draft
            and selected
            and selected == tracked_branch
            and selected.startswith(AUTONOMOUS_GIT_BRANCH_PREFIX)
        )
    return False


def autonomous_git_branch_name(product_name: str, run_id: str) -> str:
    """Create a deterministic, non-default review branch name for one workflow run."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(product_name or "").lower()).strip("-")[:48] or "product"
    suffix = re.sub(r"[^a-z0-9]", "", str(run_id or "").lower())[-8:]
    if len(suffix) < 6:
        raise ValueError("A workflow run identifier is required to generate an autonomous Git branch.")
    return f"{AUTONOMOUS_GIT_BRANCH_PREFIX}{slug}-{suffix}"


def github_read_matches_task(query: str, operation: str, repository: str | None = None) -> bool:
    """Require explicit operation intent and exact target before reading remote data."""
    task = " ".join(str(query or "").lower().split())
    if not task:
        return False

    if operation == "list_repositories":
        return all((
            re.search(r"\b(?:list|show|enumerate|find|search|display)\b", task),
            re.search(r"\b(?:repositories|repos)\b", task),
            re.search(r"\b(?:my|accessible|available|linked|connected|account)\b", task),
        ))

    intent_patterns = {
        "inspect_repository": r"\b(?:inspect|show|view|read|check)\b.{0,80}\b(?:repository|repo|project|default branch|permissions|settings)\b|\b(?:repository|repo|project)\b.{0,80}\b(?:inspect|show|view|read|check)\b",
        "list_branches": r"\b(?:list|show|view|inspect)\b.{0,80}\bbranches\b|\bbranches\b.{0,80}\b(?:list|show|view|inspect)\b",
        "list_pull_requests": r"\b(?:list|show|view)\b.{0,80}\b(?:pull requests|prs)\b|\b(?:pull requests|prs)\b.{0,80}\b(?:list|show|view)\b",
        "inspect_pull_request": r"\b(?:inspect|show|view|read)\b.{0,80}\b(?:pull request|pr)\b|\b(?:pull request|pr)\b.{0,80}\b(?:inspect|show|view|read)\b",
        "check_ci": r"\b(?:check|inspect|show|view|read)\b.{0,80}\b(?:ci|checks|workflows|build status|actions)\b|\b(?:ci|checks|workflows|build status|actions)\b.{0,80}\b(?:check|inspect|show|view|read)\b",
        "list_commits": r"\b(?:recent|latest|last)\b.{0,50}\bcommits\b|\b(?:list|show|view|inspect|check)\b.{0,50}\bcommits\b|\bcommit history\b",
        "inspect_commit": r"\b(?:changed files|files changed|commit details|commit diff)\b|\b(?:inspect|show|view|read|check)\b.{0,70}\bcommit\b",
    }
    pattern = intent_patterns.get(operation)
    if pattern is None or not re.search(pattern, task):
        return False

    target = str(repository or "").strip().lower()
    if not target:
        return False
    return bool(re.search(
        r"(?<![a-z0-9_.-])" + re.escape(target) + r"(?=$|[\s.,;:!?\]\)])",
        task,
    ))


def github_write_matches_task(query: str, operation: str) -> bool:
    """Permit remote Git writes only for direct, affirmative user instructions."""
    task = " ".join(str(query or "").lower().split())
    if not task:
        return False
    forbidden = re.compile(
        r"\b(?:don't|do not|never|avoid|without|must not|should not)\b[^.!?;]{0,120}$"
    )
    patterns = {
        "clone_repository": r"\bclone\b",
        "pull": r"\b(?:pull|fetch|sync)\b.{0,70}\b(?:github|remote|repository|repo|branch|changes|latest|updates|origin)\b|\b(?:github|remote|repository|repo|branch)\b.{0,70}\b(?:pull|fetch|sync)\b",
        "create_branch": r"\b(?:create|make|start)\b.{0,70}\bbranch\b",
        "push": r"\b(?:push|commit|publish)\b",
        "commit_file": r"\b(?:push|commit|publish)\b",
        "create_pull_request": r"\b(?:create|open|submit|raise)\b.{0,50}\b(?:pull request|pr)\b|\b(?:pull request|pr)\b.{0,50}\b(?:create|open|submit|raise)\b",
        "merge_pull_request": r"\bmerge\b.{0,60}\b(?:pull request|pr)\b",
        "submit_review": r"\b(?:submit|post|leave|write|comment)\b.{0,50}\b(?:review|review comment|approval|request changes|pr|pull request)\b|\bapprove\b.{0,50}\b(?:pr|pull request)\b|\brequest changes\b.{0,50}\b(?:pr|pull request)\b",
    }
    pattern = patterns.get(operation)
    if pattern is None:
        return False
    repository_reference = re.search(
        r"\b(?:to|into|on|for)\s+[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_-]*(?!\.(?:py|js|ts|tsx|jsx|json|md|txt|ya?ml|toml|html|css|sh|ps1|go|rs|java|c|cpp|h|sql)\b)\b",
        task,
    )
    if operation in {"push", "commit_file"} and not re.search(
        r"\b(?:github|remote|repository|repo|branch|origin)\b", task
    ) and not repository_reference:
        return False
    match = re.search(pattern, task)
    if not match:
        return False
    before = task[:match.start()]
    if forbidden.search(before[-140:]):
        return False
    direct_prefix = re.fullmatch(
        r"(?:please|kindly)?|"
        r"(?:(?:can|could|would|will)\s+you(?:\s+please)?|"
        r"(?:i want|i need)\s+(?:you to|to)|"
        r"(?:i would like|i'd like)\s+(?:you to|to)|"
        r"(?:help me|go ahead and))",
        before.strip(),
    )
    continuation_prefix = re.search(
        r"(?:^|[.!?;])\s*(?:please\s+)?$|"
        r"\b(?:and then|then|also|next|after that)\s+(?:please\s+)?$|"
        r"\b(?:please|kindly)\s+(?:make|create|add)\s+(?:a\s+)?$|"
        r"\byou\s+should\s+(?:please\s+)?$|"
        r"\byou\s+must\s+(?:please\s+)?$|"
        r"\b(?:you should|you must)\s+(?:please\s+)?(?:create|make|add|write)\s+(?:a\s+)?(?:\x22|\x27)?(?:test\s+)?$|"
        r"\b(?:please|kindly)\s+(?:create|make|add|write)\s+(?:a\s+)?(?:\x22|\x27)?(?:test\s+)?$",
        before,
    )
    if not direct_prefix and not continuation_prefix:
        return False
    if operation == "merge_pull_request":
        number = re.search(r"\b(?:pr|pull request)\s*#?\s*(\d+)\b", task)
        if not number:
            return False
    return True
