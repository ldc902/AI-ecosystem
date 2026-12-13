import asyncio
import base64
import json
from types import SimpleNamespace

import httpx
import pytest

from app.github_git import (
    check_github_connection,
    supports_github_remote,
    inspect_github_repository,
    list_github_commits,
    inspect_github_commit,
    _request,
    _safe_snapshot,
    _three_way_merge,
    autonomous_git_branch_name,
    commit_github_file,
    github_read_matches_task,
    github_workspace_auto_read_allowed,
    github_workspace_auto_write_allowed,
    github_write_matches_task,
    pull_github_repository,
    push_github_product,
)


BASE_SHA = "a" * 40
TREE_SHA = "b" * 40
NEW_TREE_SHA = "c" * 40
NEW_COMMIT_SHA = "d" * 40


def _provider(**overrides):
    values = {
        "provider_type": "github",
        "enabled": True,
        "api_key": "github-secret-token",
        "api_base": "https://api.github.com",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_check_github_connection_verifies_the_authenticated_user_with_saved_token(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={"login": "workspace-owner", "id": 12345},
        )

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        "app.github_git._client",
        lambda: httpx.AsyncClient(transport=transport),
    )

    result = asyncio.run(check_github_connection("saved-github-token"))

    assert result["status"] == "connected"
    assert result["authenticated"] is True
    assert result["login"] == "workspace-owner"
    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert requests[0].url.path == "/user"
    assert requests[0].headers["Authorization"] == "Bearer saved-github-token"


@pytest.mark.parametrize("status_code", [401, 403])
def test_check_github_connection_rejects_expired_or_revoked_token(monkeypatch, status_code):
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            status_code,
            json={"message": "Bad credentials" if status_code == 401 else "Forbidden"},
        )
    )
    monkeypatch.setattr(
        "app.github_git._client",
        lambda: httpx.AsyncClient(transport=transport),
    )

    with pytest.raises(RuntimeError, match=f"HTTP {status_code}"):
        asyncio.run(check_github_connection("revoked-github-token"))


def test_github_remote_requires_saved_credential_and_official_api_host():
    assert supports_github_remote(_provider())
    assert not supports_github_remote(None)
    assert not supports_github_remote(_provider(api_key=None))
    assert not supports_github_remote(_provider(enabled=False))
    assert not supports_github_remote(_provider(api_base="https://api.github.com.attacker.example"))
    assert not supports_github_remote(_provider(api_base="http://api.github.com"))


def test_three_way_merge_applies_non_overlapping_local_and_remote_changes():
    base = {
        "README.md": "base readme",
        "src/local.py": "old local",
        "src/remote.py": "old remote",
        "remove.txt": "remove me",
    }
    local = {
        "README.md": "base readme",
        "src/local.py": "local edit",
        "src/remote.py": "old remote",
    }
    remote = {
        "README.md": "remote readme",
        "src/local.py": "old local",
        "src/remote.py": "remote edit",
    }

    merged, conflicts = _three_way_merge(base, local, remote)

    assert conflicts == []
    assert merged == {
        "README.md": "remote readme",
        "src/local.py": "local edit",
        "src/remote.py": "remote edit",
    }


def test_three_way_merge_reports_same_file_conflicts_without_guessing():
    merged, conflicts = _three_way_merge(
        {"src/app.py": "base"},
        {"src/app.py": "local version"},
        {"src/app.py": "remote version"},
    )
    assert merged == {}
    assert conflicts == ["src/app.py"]


def test_three_way_merge_resolves_identical_edits_and_delete_modify_conflicts():
    merged, conflicts = _three_way_merge(
        {"same.txt": "base", "delete.txt": "base"},
        {"same.txt": "both changed", "delete.txt": "local edit"},
        {"same.txt": "both changed"},
    )
    assert merged == {"same.txt": "both changed"}
    assert conflicts == ["delete.txt"]


def test_safe_remote_snapshot_rejects_secret_paths_and_oversized_bundles():
    with pytest.raises(ValueError, match="Environment files"):
        _safe_snapshot({".env": "API_KEY=secret"})
    with pytest.raises(ValueError, match="secret"):
        _safe_snapshot({"credentials.json": "{}"})


def test_github_reads_require_explicit_repository_or_account_discovery_intent():
    assert github_read_matches_task(
        "Inspect ldc902/AI-ecosystem and tell me its default branch.",
        "inspect_repository",
        "ldc902/AI-ecosystem",
    )
    assert github_read_matches_task(
        "List branches in ldc902/AI-ecosystem.",
        "list_branches",
        "ldc902/AI-ecosystem",
    )
    assert github_read_matches_task(
        "List my GitHub repositories.",
        "list_repositories",
    )
    assert github_read_matches_task(
        "Show repositories accessible to my connected GitHub account.",
        "list_repositories",
    )

    assert not github_read_matches_task(
        "Inspect the repository and tell me its default branch.",
        "inspect_repository",
        "ldc902/AI-ecosystem",
    )
    assert not github_read_matches_task(
        "List branches in ldc902/AI-ecosystem-fork.",
        "list_branches",
        "ldc902/AI-ecosystem",
    )
    assert not github_read_matches_task(
        "List repositories.",
        "list_repositories",
    )
    assert not github_read_matches_task(
        "List all public repositories on GitHub.",
        "list_repositories",
    )
    assert not github_read_matches_task(
        "List pull requests in ldc902/AI-ecosystem.",
        "list_pull_requests",
        "acme/other",
    )


def test_product_scoped_github_automation_grants_only_review_branch_actions():
    from types import SimpleNamespace

    product = SimpleNamespace(
        git_remote_repository="acme/widget",
        git_remote_branch="ai-ecosystem/widget-12345678",
        git_auto_push_enabled=True,
        git_auto_draft_pr_enabled=True,
    )

    for operation in (
        "inspect_repository", "list_branches", "pull",
        "list_pull_requests", "inspect_pull_request", "check_ci",
    ):
        assert github_workspace_auto_read_allowed(product, operation, "acme/widget")
    assert not github_workspace_auto_read_allowed(product, "list_repositories", None)
    assert not github_workspace_auto_read_allowed(product, "inspect_repository", "other/widget")

    assert github_workspace_auto_write_allowed(
        product, "push", "acme/widget", branch="ai-ecosystem/widget-12345678"
    )
    initial_product = SimpleNamespace(
        git_remote_repository="acme/widget",
        git_remote_branch="main",
        git_auto_push_enabled=True,
        git_auto_draft_pr_enabled=False,
    )
    assert github_workspace_auto_write_allowed(
        initial_product,
        "create_branch",
        "acme/widget",
        branch="ai-ecosystem/widget-next-87654321",
        source_branch="main",
    )
    assert not github_workspace_auto_write_allowed(
        product,
        "create_branch",
        "acme/widget",
        branch="ai-ecosystem/widget-next-87654321",
        source_branch="ai-ecosystem/widget-12345678",
    )
    assert github_workspace_auto_write_allowed(
        product,
        "create_pull_request",
        "acme/widget",
        branch="ai-ecosystem/widget-12345678",
        draft=True,
    )

    assert not github_workspace_auto_write_allowed(
        product, "push", "acme/widget", branch="main"
    )
    assert not github_workspace_auto_write_allowed(
        product, "push", "other/widget", branch="ai-ecosystem/widget-12345678"
    )
    assert not github_workspace_auto_write_allowed(
        product, "push", "acme/widget", branch="ai-ecosystem/other-branch"
    )
    assert not github_workspace_auto_write_allowed(
        product,
        "create_branch",
        "acme/widget",
        branch="main",
        source_branch="main",
    )
    assert not github_workspace_auto_write_allowed(
        product,
        "create_pull_request",
        "acme/widget",
        branch="ai-ecosystem/widget-12345678",
        draft=False,
    )
    assert not github_workspace_auto_write_allowed(
        product, "merge_pull_request", "acme/widget", branch="ai-ecosystem/widget-12345678"
    )


def test_product_scoped_github_automation_is_disabled_by_default_and_branch_names_are_safe():
    from types import SimpleNamespace

    product = SimpleNamespace(
        git_remote_repository="acme/widget",
        git_remote_branch="main",
        git_auto_push_enabled=False,
        git_auto_draft_pr_enabled=False,
    )
    assert not github_workspace_auto_read_allowed(product, "inspect_repository", "acme/widget")
    assert not github_workspace_auto_write_allowed(
        product, "push", "acme/widget", branch="ai-ecosystem/widget-12345678"
    )
    assert autonomous_git_branch_name("My New App", "run-abcdef12345678") == "ai-ecosystem/my-new-app-12345678"
    with pytest.raises(ValueError):
        autonomous_git_branch_name("My New App", "run-1")


def test_github_write_intent_requires_a_direct_affirmative_action():
    assert github_write_matches_task(
        "Please clone acme/widget from GitHub.", "clone_repository"
    )
    assert github_write_matches_task(
        "Please pull the latest updates from GitHub.", "pull"
    )
    assert github_write_matches_task(
        "I want you to create branch feature/login in acme/widget.", "create_branch"
    )
    assert github_write_matches_task(
        "Please push my changes to acme/widget on branch feature/login.", "push"
    )
    assert github_write_matches_task(
        "Inspect this public GitHub repository: https://github.com/ldc902/ai-business-ecosystem Please make a commit on the repository.",
        "push",
    )
    assert github_write_matches_task(
        "Please make a commit to acme/widget.", "push"
    )
    commit_task = (
        "Inspect this public GitHub repository: "
        "https://github.com/ldc902/ai-business-ecosystem "
        "You should create a \"test commit\" in the README.md file of that repository."
    )
    assert github_write_matches_task(commit_task, "push")
    assert github_write_matches_task(commit_task, "commit_file")
    assert not github_write_matches_task(
        "Inspect https://github.com/acme/widget. You should not create a test commit in README.md.",
        "commit_file",
    )
    assert github_write_matches_task(
        "Please create a pull request from feature/login in acme/widget.", "create_pull_request"
    )
    assert github_write_matches_task(
        "Please approve PR #17 in acme/widget.", "submit_review"
    )
    assert github_write_matches_task(
        "Please merge PR #17 in acme/widget.", "merge_pull_request"
    )

    assert not github_write_matches_task(
        "Do not push my changes to acme/widget on branch feature/login.", "push"
    )
    assert not github_write_matches_task(
        "Please do not make a commit to acme/widget.", "push"
    )
    assert not github_write_matches_task(
        "Explain how to make a commit to a repository.", "push"
    )
    multistep_main_branch_commit = (
        'On the main branch of "https://github.com/LeDinhCuong-lady/test": '
        '1. Verify the connected GitHub identity. '
        '2. Create a new README.md file. '
        '3. Put this content in it: # Test Repository This is a test commit. '
        '4. Commit with the message: "Add README.md test file". '
        'Do not modify any other files.'
    )
    assert github_write_matches_task(multistep_main_branch_commit, "commit_file")
    assert not github_write_matches_task(
        'On the main branch of "https://github.com/LeDinhCuong-lady/test": '
        'Do not create README.md or commit any changes.',
        "commit_file",
    )
    assert not github_write_matches_task(
        "Please make a commit to this local file.", "push"
    )
    assert not github_write_matches_task(
        "Please make a commit to src/local.py.", "push"
    )
    assert not github_write_matches_task(
        "Explain how to create a branch in Git.", "create_branch"
    )
    assert not github_write_matches_task(
        "I reviewed how GitHub pull requests work.", "create_pull_request"
    )
    assert not github_write_matches_task(
        "Please merge the pull request when I approve it.", "merge_pull_request"
    )


def test_pull_github_repository_fast_forwards_when_local_and_remote_changes_do_not_conflict(monkeypatch):
    snapshot = {
        "repository": "acme/widget",
        "branch": "feature/login",
        "default_branch": "main",
        "commit_sha": "f" * 40,
        "files": {
            "README.md": "remote readme",
            "src/local.py": "old local",
            "src/remote.py": "remote edit",
        },
        "permissions": {"pull": True},
        "private": False,
        "html_url": "https://github.com/acme/widget",
    }

    async def fake_clone(token, repository, branch):
        assert token == "github-secret-token"
        assert repository == "acme/widget"
        assert branch == "feature/login"
        return snapshot

    monkeypatch.setattr("app.github_git.clone_github_repository", fake_clone)
    result = asyncio.run(pull_github_repository(
        "github-secret-token",
        repository="acme/widget",
        branch="feature/login",
        current_files={
            "README.md": "base readme",
            "src/local.py": "local edit",
            "src/remote.py": "old remote",
        },
        tracked_repository="acme/widget",
        tracked_branch="feature/login",
        tracked_sha=BASE_SHA,
        base_files={
            "README.md": "base readme",
            "src/local.py": "old local",
            "src/remote.py": "old remote",
        },
    ))

    assert result["status"] == "pulled"
    assert result["files"] == {
        "README.md": "remote readme",
        "src/local.py": "local edit",
        "src/remote.py": "remote edit",
    }
    assert result["base_files"] == snapshot["files"]


def test_pull_github_repository_does_not_overwrite_conflicting_local_edits(monkeypatch):
    async def fake_clone(token, repository, branch):
        return {
            "repository": repository,
            "branch": branch,
            "default_branch": "main",
            "commit_sha": "f" * 40,
            "files": {"src/app.py": "remote edit"},
            "permissions": {"pull": True},
            "private": False,
            "html_url": "https://github.com/acme/widget",
        }

    monkeypatch.setattr("app.github_git.clone_github_repository", fake_clone)
    result = asyncio.run(pull_github_repository(
        "github-secret-token",
        repository="acme/widget",
        branch="feature/login",
        current_files={"src/app.py": "local edit"},
        tracked_repository="acme/widget",
        tracked_branch="feature/login",
        tracked_sha=BASE_SHA,
        base_files={"src/app.py": "base"},
    ))

    assert result["status"] == "conflict"
    assert result["files"] == {"src/app.py": "local edit"}
    assert result["conflicts"] == ["src/app.py"]
    assert "No files or upstream tracking metadata were changed" in result["message"]


def test_push_github_product_uses_compare_and_swap_non_force_update(monkeypatch):
    calls = []
    remote_files = {
        "README.md": "base readme",
        "old.txt": "remove me",
    }

    class FakeResponse:
        def __init__(self, status_code, body):
            self.status_code = status_code
            self.headers = {"content-type": "application/json"}
            self.body = json.dumps(body).encode("utf-8")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield self.body

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None, json=None):
            assert headers["Authorization"] == "Bearer github-secret-token"
            assert headers["X-GitHub-Api-Version"] == "2026-03-10"
            calls.append({"method": method, "url": url, "json": json})
            if url.endswith("/repos/acme/widget"):
                return FakeResponse(200, {
                    "default_branch": "main",
                    "archived": False,
                    "permissions": {"push": True, "pull": True},
                })
            if url.endswith("/git/ref/heads/feature/login"):
                return FakeResponse(200, {"object": {"sha": BASE_SHA}})
            if url.endswith("/git/commits/" + BASE_SHA):
                return FakeResponse(200, {"tree": {"sha": TREE_SHA}})
            if url.endswith("/git/trees/" + TREE_SHA + "?recursive=1"):
                entries = []
                for path, text in remote_files.items():
                    blob_sha = ("1" if path == "README.md" else "2") * 40
                    entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob_sha, "size": len(text)})
                return FakeResponse(200, {"sha": TREE_SHA, "truncated": False, "tree": entries})
            if url.endswith("/git/blobs/" + "1" * 40):
                return FakeResponse(200, {
                    "encoding": "base64",
                    "content": base64.b64encode(b"base readme").decode("ascii"),
                })
            if url.endswith("/git/blobs/" + "2" * 40):
                return FakeResponse(200, {
                    "encoding": "base64",
                    "content": base64.b64encode(b"remove me").decode("ascii"),
                })
            if url.endswith("/git/trees"):
                return FakeResponse(201, {"sha": NEW_TREE_SHA})
            if url.endswith("/git/commits"):
                return FakeResponse(201, {"sha": NEW_COMMIT_SHA})
            if url.endswith("/git/refs/heads/feature/login"):
                return FakeResponse(200, {"ref": "refs/heads/feature/login"})
            raise AssertionError("Unexpected GitHub API request: " + url)

    monkeypatch.setattr("app.github_git.httpx.AsyncClient", FakeClient)
    result = asyncio.run(push_github_product(
        "github-secret-token",
        repository="acme/widget",
        branch="feature/login",
        files={
            "README.md": "updated readme",
            "new.txt": "new source",
        },
        tracked_sha=BASE_SHA,
        base_files=remote_files,
        commit_message="Update widget",
    ))

    assert result["status"] == "pushed"
    assert result["commit_sha"] == NEW_COMMIT_SHA
    assert result["base_files"] == {
        "README.md": "updated readme",
        "new.txt": "new source",
    }
    ref_update = next(item for item in calls if item["method"] == "PATCH")
    assert ref_update["json"] == {"sha": NEW_COMMIT_SHA, "force": False}
    tree_update = next(item for item in calls if item["url"].endswith("/git/trees"))
    assert tree_update["json"]["base_tree"] == TREE_SHA
    assert {item["path"] for item in tree_update["json"]["tree"]} == {
        "README.md", "old.txt", "new.txt"
    }
    assert next(
        item for item in tree_update["json"]["tree"] if item["path"] == "old.txt"
    )["sha"] is None


def test_push_github_product_refuses_default_branch_before_writing(monkeypatch):
    calls = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps({"default_branch": "main", "archived": False}).encode()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None, json=None):
            calls.append({"method": method, "url": url})
            return FakeResponse()

    monkeypatch.setattr("app.github_git.httpx.AsyncClient", FakeClient)
    with pytest.raises(ValueError, match="default branch"):
        asyncio.run(push_github_product(
            "github-secret-token",
            repository="acme/widget",
            branch="main",
            files={"README.md": "new"},
            tracked_sha=BASE_SHA,
            base_files={"README.md": "old"},
            commit_message="Update",
        ))
    assert not any(item["method"] in {"POST", "PATCH", "PUT"} for item in calls)



def test_public_repository_inspection_allows_anonymous_read_only_access(monkeypatch):
    calls = []

    async def fake_request(client, method, path, *, token, payload=None, accepted_statuses=None):
        calls.append((method, path, token))
        return {
            "full_name": "acme/widget",
            "private": False,
            "archived": False,
            "default_branch": "main",
            "html_url": "https://github.com/acme/widget",
            "description": "Public example repository",
            "permissions": {},
            "size": 42,
        }

    monkeypatch.setattr("app.github_git._request", fake_request)

    result = asyncio.run(inspect_github_repository(None, "acme/widget"))

    assert result["repository"] == "acme/widget"
    assert result["default_branch"] == "main"
    assert result["private"] is False
    assert calls == [("GET", "/repos/acme/widget", None)]


def test_anonymous_github_request_rejects_mutations_before_network_access():
    with pytest.raises(ValueError, match="require an enabled saved GitHub credential"):
        asyncio.run(_request(
            None,
            "POST",
            "/repos/acme/widget/git/refs",
            token=None,
            payload={"ref": "refs/heads/test", "sha": BASE_SHA},
        ))



def test_github_read_intent_matches_markdown_repository_links():
    query = (
        'Inspect this project using Git: '
        '"[https://github.com/ldc902/ai-business-ecosystem]'
        '(https://github.com/ldc902/ai-business-ecosystem)".'
    )

    assert github_read_matches_task(
        query,
        "inspect_repository",
        "ldc902/ai-business-ecosystem",
    )
    assert github_read_matches_task(
        "Check the recent commits in ldc902/ai-business-ecosystem.",
        "list_commits",
        "ldc902/ai-business-ecosystem",
    )
    assert github_read_matches_task(
        "Show the changed files for the latest commit in ldc902/ai-business-ecosystem.",
        "inspect_commit",
        "ldc902/ai-business-ecosystem",
    )



def test_public_github_commit_history_and_changed_files_are_read_only(monkeypatch):
    async def fake_request(client, method, path, *, token, payload=None, accepted_statuses=None):
        assert method == "GET"
        assert token is None
        if path == "/repos/acme/widget":
            return {"default_branch": "main", "archived": False}
        if path == "/repos/acme/widget/commits?sha=main&per_page=5":
            return [{
                "sha": BASE_SHA,
                "commit": {
                    "message": "Add widget feature\\n\\nDetails",
                    "author": {"name": "Developer", "date": "2026-12-08T12:00:00Z"},
                    "committer": {"name": "Developer", "date": "2026-12-08T12:00:00Z"},
                },
                "html_url": "https://github.com/acme/widget/commit/" + BASE_SHA,
            }]
        if path == "/repos/acme/widget/commits/" + BASE_SHA:
            return {
                "sha": BASE_SHA,
                "commit": {
                    "message": "Add widget feature",
                    "author": {"name": "Developer", "date": "2026-12-08T12:00:00Z"},
                    "committer": {"name": "Developer", "date": "2026-12-08T12:00:00Z"},
                },
                "parents": [{"sha": "b" * 40}],
                "html_url": "https://github.com/acme/widget/commit/" + BASE_SHA,
                "stats": {"total": 2, "additions": 2, "deletions": 0},
                "files": [{
                    "filename": "src/widget.py",
                    "status": "added",
                    "additions": 2,
                    "deletions": 0,
                    "changes": 2,
                    "patch": "+def widget():\\n+    return True",
                }],
            }
        raise AssertionError("Unexpected GitHub API path: " + path)

    monkeypatch.setattr("app.github_git._request", fake_request)

    history = asyncio.run(list_github_commits(None, "acme/widget", limit=5))
    detail = asyncio.run(inspect_github_commit(None, "acme/widget", BASE_SHA))

    assert history["default_branch"] == "main"
    assert history["branch"] == "main"
    assert history["commits"][0]["sha"] == BASE_SHA
    assert history["commits"][0]["message"].startswith("Add widget feature")
    assert detail["sha"] == BASE_SHA
    assert detail["changed_files"][0]["filename"] == "src/widget.py"
    assert detail["stats"]["additions"] == 2


def test_commit_github_file_appends_on_generated_review_branch_without_touching_default(monkeypatch):
    calls = []
    file_sha = "e" * 40
    original = "# Widget\n"

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    async def fake_request(client, method, path, *, token, payload=None, accepted_statuses=None):
        assert token == "github-secret-token"
        calls.append({"method": method, "path": path, "payload": payload})
        if method == "GET" and path == "/user":
            return {"login": "LeDinhCuong-lady", "id": 12345}
        if method == "GET" and path == "/repos/acme/widget":
            return {
                "default_branch": "main",
                "archived": False,
                "permissions": {"push": True},
            }
        if method == "GET" and path == "/repos/acme/widget/git/ref/heads/main":
            return {"object": {"sha": BASE_SHA}}
        if method == "POST" and path == "/repos/acme/widget/git/refs":
            return {"ref": "refs/heads/ai-ecosystem/widget-test-commit-12345678"}
        if method == "GET" and path == (
            "/repos/acme/widget/contents/README.md?ref=ai-ecosystem%2Fwidget-test-commit-12345678"
        ):
            return {
                "type": "file",
                "sha": file_sha,
                "encoding": "base64",
                "content": base64.b64encode(original.encode()).decode("ascii"),
            }
        if method == "PUT" and path == "/repos/acme/widget/contents/README.md":
            return {
                "content": {"path": "README.md", "sha": "f" * 40},
                "commit": {
                    "sha": NEW_COMMIT_SHA,
                    "html_url": "https://github.com/acme/widget/commit/" + NEW_COMMIT_SHA,
                },
            }
        raise AssertionError("Unexpected GitHub request: " + method + " " + path)

    monkeypatch.setattr("app.github_git.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.github_git._request", fake_request)

    result = asyncio.run(commit_github_file(
        "github-secret-token",
        repository="acme/widget",
        path="README.md",
        append_text="## Test commit\nCreated by AI Ecosystem.",
        commit_message="Test commit: update README.md",
        run_id="run-12345678",
    ))

    assert result["status"] == "committed"
    assert result["file_action"] == "appended"
    assert result["authenticated_login"] == "LeDinhCuong-lady"
    assert result["commit_sha"] == NEW_COMMIT_SHA
    assert result["branch"] == "ai-ecosystem/widget-test-commit-12345678"
    assert result["path"] == "README.md"
    create_ref = next(item for item in calls if item["method"] == "POST")
    assert create_ref["payload"] == {
        "ref": "refs/heads/ai-ecosystem/widget-test-commit-12345678",
        "sha": BASE_SHA,
    }
    put_file = next(item for item in calls if item["method"] == "PUT")
    assert put_file["payload"]["branch"] == result["branch"]
    assert put_file["payload"]["sha"] == file_sha
    assert base64.b64decode(put_file["payload"]["content"]).decode() == (
        "# Widget\n\n## Test commit\nCreated by AI Ecosystem.\n"
    )
    assert not any(
        item["method"] in {"PATCH", "PUT"} and item["path"].endswith("/refs/heads/main")
        for item in calls
    )

def test_commit_github_file_creates_missing_file_on_generated_review_branch(monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    async def fake_request(client, method, path, *, token, payload=None, accepted_statuses=None):
        calls.append({
            "method": method,
            "path": path,
            "payload": payload,
            "accepted_statuses": accepted_statuses,
        })
        if method == "GET" and path == "/user":
            return {"login": "LeDinhCuong-lady", "id": 12345}
        if method == "GET" and path == "/repos/acme/widget":
            return {
                "default_branch": "main",
                "archived": False,
                "permissions": {"push": True},
            }
        if method == "GET" and path == "/repos/acme/widget/git/ref/heads/main":
            return {"object": {"sha": BASE_SHA}}
        if method == "POST" and path == "/repos/acme/widget/git/refs":
            return {"ref": "refs/heads/ai-ecosystem/widget-test-commit-87654321"}
        if method == "GET" and path == (
            "/repos/acme/widget/contents/README.md?ref=ai-ecosystem%2Fwidget-test-commit-87654321"
        ):
            assert accepted_statuses == {200, 404}
            return {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}
        if method == "PUT" and path == "/repos/acme/widget/contents/README.md":
            assert accepted_statuses == {200, 201}
            return {
                "content": {"path": "README.md", "sha": "f" * 40},
                "commit": {
                    "sha": NEW_COMMIT_SHA,
                    "html_url": "https://github.com/acme/widget/commit/" + NEW_COMMIT_SHA,
                },
            }
        raise AssertionError("Unexpected GitHub request: " + method + " " + path)

    monkeypatch.setattr("app.github_git.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.github_git._request", fake_request)

    result = asyncio.run(commit_github_file(
        "github-secret-token",
        repository="acme/widget",
        path="README.md",
        append_text="# Test Repository\n\nCreated by AI Ecosystem.",
        commit_message="Add README.md test file",
        run_id="run-87654321",
    ))

    assert result["status"] == "committed"
    assert result["file_action"] == "created"
    assert result["path"] == "README.md"
    assert result["commit_sha"] == NEW_COMMIT_SHA
    assert result["branch"] == "ai-ecosystem/widget-test-commit-87654321"

    get_file = next(
        item for item in calls
        if item["method"] == "GET" and "/contents/README.md?" in item["path"]
    )
    assert get_file["accepted_statuses"] == {200, 404}

    put_file = next(item for item in calls if item["method"] == "PUT")
    assert put_file["accepted_statuses"] == {200, 201}
    assert put_file["payload"]["branch"] == result["branch"]
    assert "sha" not in put_file["payload"]
    assert base64.b64decode(put_file["payload"]["content"]).decode() == (
        "# Test Repository\n\nCreated by AI Ecosystem.\n"
    )
    assert not any(
        item["method"] in {"PATCH", "PUT"} and item["path"].endswith("/refs/heads/main")
        for item in calls
    )

def test_commit_github_file_honors_explicit_main_branch_and_reports_identity(monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    async def fake_request(client, method, path, *, token, payload=None, accepted_statuses=None):
        calls.append({
            "method": method,
            "path": path,
            "payload": payload,
            "accepted_statuses": accepted_statuses,
        })
        assert token == "github-secret-token"
        if method == "GET" and path == "/user":
            return {"login": "LeDinhCuong-lady", "id": 12345}
        if method == "GET" and path == "/repos/acme/widget":
            return {
                "default_branch": "main",
                "archived": False,
                "permissions": {"push": True},
            }
        if method == "GET" and path == "/repos/acme/widget/git/ref/heads/main":
            return {"object": {"sha": BASE_SHA}}
        if method == "GET" and path == "/repos/acme/widget/contents/README.md?ref=main":
            assert accepted_statuses == {200, 404}
            return {"message": "Not Found"}
        if method == "PUT" and path == "/repos/acme/widget/contents/README.md":
            assert accepted_statuses == {200, 201}
            return {
                "content": {"path": "README.md", "sha": "f" * 40},
                "commit": {
                    "sha": NEW_COMMIT_SHA,
                    "html_url": "https://github.com/acme/widget/commit/" + NEW_COMMIT_SHA,
                },
            }
        raise AssertionError("Unexpected GitHub request: " + method + " " + path)

    monkeypatch.setattr("app.github_git.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.github_git._request", fake_request)

    result = asyncio.run(commit_github_file(
        "github-secret-token",
        repository="acme/widget",
        path="README.md",
        append_text="# Test Repository\\n\\nThis is a test commit created by AI Ecosystem.",
        commit_message="Add README.md test file",
        run_id="run-24681357",
        target_branch="main",
    ))

    assert result["status"] == "committed"
    assert result["file_action"] == "created"
    assert result["authenticated_login"] == "LeDinhCuong-lady"
    assert result["branch"] == "main"
    assert result["default_branch"] == "main"
    assert result["default_branch_modified"] is True
    put_file = next(item for item in calls if item["method"] == "PUT")
    assert put_file["payload"]["branch"] == "main"
    assert "sha" not in put_file["payload"]
    assert base64.b64decode(put_file["payload"]["content"]).decode() == (
        "# Test Repository\\n\\nThis is a test commit created by AI Ecosystem.\\n"
    )
    assert not any(item["method"] == "POST" for item in calls)

