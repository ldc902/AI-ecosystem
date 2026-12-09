from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx


GITHUB_API_BASE_URL = "https://api.github.com"
GITHUB_API_VERSION = "2026-03-10"
MAX_PRODUCT_FILES = 50
MAX_PRODUCT_BYTES = 2_000_000
MAX_GITHUB_RESPONSE_BYTES = 2_000_000
REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9._/-]{1,180}$")


def supports_github_publish(provider: Any | None) -> bool:
    """Send a saved GitHub token only to the official GitHub API."""
    if provider is None or not provider.enabled or not provider.api_key:
        return False
    if str(provider.provider_type).lower() != "github":
        return False
    base = str(provider.api_base or GITHUB_API_BASE_URL).strip()
    parsed = urlsplit(base)
    try:
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and parsed.hostname == "api.github.com"
        and port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and parsed.path.rstrip("/") in {"", "/"}
        and not parsed.query
        and not parsed.fragment
    )


def _safe_error(value: Any, token: str) -> str:
    message = str(value or "GitHub repository operation failed.")
    if token:
        message = message.replace(token, "[REDACTED]")
    message = re.sub(
        r"(?i)(gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})",
        "[REDACTED]",
        message,
    )
    message = re.sub(
        r"(?i)(authorization|access[_-]?token|api[_-]?key|secret|password)(\s*[:=]\s*)(?:Bearer\s+)?[^\s,;]+",
        r"\1\2[REDACTED]",
        message,
    )
    return message[:1000]


async def _request_json(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    token: str,
    payload: dict[str, Any] | None = None,
    accepted_statuses: set[int] | None = None,
) -> dict[str, Any]:
    try:
        async with client.stream(
            method,
            f"{GITHUB_API_BASE_URL}{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": GITHUB_API_VERSION,
                "Content-Type": "application/json",
                "User-Agent": "AI-Ecosystem",
            },
            json=payload,
        ) as response:
            collected = bytearray()
            async for chunk in response.aiter_bytes():
                collected.extend(chunk)
                if len(collected) > MAX_GITHUB_RESPONSE_BYTES:
                    raise RuntimeError("GitHub returned a response larger than the bounded API limit.")
            allowed = accepted_statuses or {200}
            if response.status_code not in allowed:
                try:
                    document = json.loads(bytes(collected).decode("utf-8"))
                    detail = document.get("message") or document.get("errors")
                except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                    detail = None
                raise RuntimeError(_safe_error(
                    f"GitHub returned HTTP {response.status_code}: {detail or 'request rejected'}",
                    token,
                ))
            if response.status_code == 204 or not collected:
                return {}
            content_type = response.headers.get("content-type", "").lower()
            if "json" not in content_type:
                raise RuntimeError("GitHub returned an unexpected response type.")
    except httpx.TimeoutException as exc:
        raise RuntimeError("GitHub repository publication timed out.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("GitHub repository publication could not reach the official API.") from exc

    try:
        document = json.loads(bytes(collected).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("GitHub returned invalid JSON.") from exc
    if not isinstance(document, dict):
        raise RuntimeError("GitHub returned an unexpected JSON document.")
    return document


def _validate_repository(value: str) -> tuple[str, str]:
    repository = str(value or "").strip()
    if not REPOSITORY_PATTERN.fullmatch(repository) or repository.endswith(".git"):
        raise ValueError("Use an explicit GitHub repository in owner/repository format.")
    owner, name = repository.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise ValueError("Use an explicit GitHub repository in owner/repository format.")
    return owner, name


def _validate_branch_component(value: str) -> str:
    branch = str(value or "").strip()
    if (
        not branch
        or not BRANCH_PATTERN.fullmatch(branch)
        or branch.startswith(("/", "refs/", "heads/"))
        or branch.endswith("/")
        or ".." in branch
        or "@{" in branch
        or "//" in branch
        or any(part in {"", ".", ".."} for part in branch.split("/"))
        or any(char in branch for char in (" ", "~", "^", ":", "?", "*", "[", "\\", "\x00"))
    ):
        raise ValueError("The requested branch name contains unsupported Git reference characters.")
    return branch


async def publish_workspace_product(
    token: str,
    *,
    repository: str,
    product_name: str,
    files: dict[str, str],
    run_id: str,
    branch_name: str | None = None,
    commit_message: str | None = None,
    create_pull_request: bool = False,
    pull_request_title: str | None = None,
    pull_request_body: str | None = None,
) -> dict[str, Any]:
    """Publish a product as a single commit on a new, isolated GitHub branch."""
    if not token:
        raise ValueError("The GitHub provider has no API key configured.")
    owner, repo = _validate_repository(repository)
    if not isinstance(files, dict) or not files:
        raise ValueError("The workspace product contains no files to publish.")
    if len(files) > MAX_PRODUCT_FILES:
        raise ValueError(f"Products may publish at most {MAX_PRODUCT_FILES} files per commit.")

    safe_files: list[dict[str, str]] = []
    total_bytes = 0
    for path, source in files.items():
        if not isinstance(path, str) or not isinstance(source, str):
            raise ValueError("Product file paths and source contents must be strings.")
        clean_path = path.replace("\\", "/")
        if (
            not clean_path
            or clean_path.startswith("/")
            or "\x00" in clean_path
            or any(part in {"", ".", ".."} for part in clean_path.split("/"))
            or len(clean_path) > 240
            or any(part.startswith(".git") for part in clean_path.split("/"))
        ):
            raise ValueError("The product contains an unsafe Git file path.")
        size = len(source.encode("utf-8"))
        total_bytes += size
        if total_bytes > MAX_PRODUCT_BYTES:
            raise ValueError("The product source exceeds the 2 MB GitHub publication limit.")
        safe_files.append({"path": clean_path, "content": source})

    if len({item["path"] for item in safe_files}) != len(safe_files):
        raise ValueError("The product contains duplicate file paths.")
    if not isinstance(product_name, str) or not product_name.strip():
        raise ValueError("A product name is required.")
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("A workflow run ID is required for the publication branch.")
    if not isinstance(create_pull_request, bool):
        raise ValueError("create_pull_request must be a boolean.")
    clean_pr_title = ""
    clean_pr_body = ""
    if create_pull_request:
        clean_pr_title = (pull_request_title or f"Publish {product_name.strip()}").strip()
        clean_pr_body = str(pull_request_body or "").strip()
        if not clean_pr_title or len(clean_pr_title) > 500:
            raise ValueError("Pull request titles must be 1–500 characters.")
        if len(clean_pr_body) > 50_000:
            raise ValueError("Pull request descriptions must be no longer than 50,000 characters.")

    timeout = httpx.Timeout(25.0, connect=8.0)
    owner_path = quote(owner, safe="")
    repo_path = quote(repo, safe="")

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        repository_info = await _request_json(
            client,
            "GET",
            f"/repos/{owner_path}/{repo_path}",
            token=token,
        )
        if repository_info.get("archived"):
            raise RuntimeError("The target GitHub repository is archived and cannot receive a publication.")
        permissions = repository_info.get("permissions")
        if isinstance(permissions, dict) and permissions.get("push") is False:
            raise RuntimeError("The saved GitHub credential does not have write access to this repository.")
        default_branch = str(repository_info.get("default_branch") or "").strip()
        if not default_branch:
            raise RuntimeError("GitHub did not return a default branch for the target repository.")

        encoded_default_branch = quote(default_branch, safe="")
        reference = await _request_json(
            client,
            "GET",
            f"/repos/{owner_path}/{repo_path}/git/ref/heads/{encoded_default_branch}",
            token=token,
        )
        base_commit_sha = str((reference.get("object") or {}).get("sha") or "")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", base_commit_sha):
            raise RuntimeError("GitHub did not return a valid base commit SHA.")

        base_commit = await _request_json(
            client,
            "GET",
            f"/repos/{owner_path}/{repo_path}/git/commits/{base_commit_sha}",
            token=token,
        )
        base_tree_sha = str((base_commit.get("tree") or {}).get("sha") or "")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", base_tree_sha):
            raise RuntimeError("GitHub did not return a valid base tree SHA.")

        tree = await _request_json(
            client,
            "POST",
            f"/repos/{owner_path}/{repo_path}/git/trees",
            token=token,
            payload={
                "base_tree": base_tree_sha,
                "tree": [
                    {
                        "path": item["path"],
                        "mode": "100644",
                        "type": "blob",
                        "content": item["content"],
                    }
                    for item in safe_files
                ],
            },
            accepted_statuses={201},
        )
        tree_sha = str(tree.get("sha") or "")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", tree_sha):
            raise RuntimeError("GitHub did not return a valid product tree SHA.")

        clean_commit_message = (commit_message or f"Publish {product_name.strip()} from AI Ecosystem").strip()
        if not clean_commit_message or len(clean_commit_message) > 500:
            raise ValueError("Commit messages must be 1–500 characters.")
        commit = await _request_json(
            client,
            "POST",
            f"/repos/{owner_path}/{repo_path}/git/commits",
            token=token,
            payload={
                "message": clean_commit_message,
                "tree": tree_sha,
                "parents": [base_commit_sha],
            },
            accepted_statuses={201},
        )
        commit_sha = str(commit.get("sha") or "")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", commit_sha):
            raise RuntimeError("GitHub did not return a valid product commit SHA.")

        prefix = re.sub(r"[^a-z0-9]+", "-", product_name.lower()).strip("-")[:36] or "product"
        run_suffix = re.sub(r"[^a-zA-Z0-9]", "", run_id)[-8:].lower() or "workflow"
        requested = _validate_branch_component(branch_name) if branch_name else f"ai-ecosystem/{prefix}-{run_suffix}"
        branch = _validate_branch_component(requested)
        created_ref = await _request_json(
            client,
            "POST",
            f"/repos/{owner_path}/{repo_path}/git/refs",
            token=token,
            payload={
                "ref": f"refs/heads/{branch}",
                "sha": commit_sha,
            },
            accepted_statuses={201},
        )

        pull_request: dict[str, Any] | None = None
        if create_pull_request:
            try:
                pull_request_document = await _request_json(
                    client,
                    "POST",
                    f"/repos/{owner_path}/{repo_path}/pulls",
                    token=token,
                    payload={
                        "title": clean_pr_title,
                        "head": branch,
                        "base": default_branch,
                        "body": clean_pr_body,
                        "draft": False,
                    },
                    accepted_statuses={201},
                )
                pull_request_number = pull_request_document.get("number")
                pull_request_url = str(
                    pull_request_document.get("html_url") or ""
                ).strip()
                parsed_pull_request_url = urlsplit(pull_request_url)
                if (
                    not pull_request_number
                    or parsed_pull_request_url.scheme != "https"
                    or parsed_pull_request_url.hostname != "github.com"
                    or parsed_pull_request_url.username
                    or parsed_pull_request_url.password
                    or parsed_pull_request_url.port not in (None, 443)
                ):
                    raise RuntimeError("GitHub created the pull request without returning a valid official URL.")
                pull_request = {
                    "status": "created",
                    "number": int(pull_request_number),
                    "url": pull_request_url,
                    "title": clean_pr_title,
                    "base": default_branch,
                    "head": branch,
                }
            except Exception as pull_request_error:
                # The branch and commit already exist. Report partial success
                # without pretending the PR was opened or losing the commit link.
                pull_request = {
                    "status": "failed",
                    "error": _safe_error(pull_request_error, token),
                    "title": clean_pr_title,
                    "base": default_branch,
                    "head": branch,
                }

    created_branch = str(created_ref.get("ref") or f"refs/heads/{branch}")
    if created_branch != f"refs/heads/{branch}":
        raise RuntimeError("GitHub returned a different branch reference than the one requested.")
    return {
        "repository": f"{owner}/{repo}",
        "default_branch": default_branch,
        "branch": branch,
        "commit_sha": commit_sha,
        "commit_url": f"https://github.com/{owner}/{repo}/commit/{commit_sha}",
        "compare_url": f"https://github.com/{owner}/{repo}/compare/{default_branch}...{branch}",
        "branch_url": f"https://github.com/{owner}/{repo}/tree/{quote(branch, safe='/')}",
        "pull_request": pull_request,
        "file_count": len(safe_files),
        "total_bytes": total_bytes,
        "status": "published",
    }
