import asyncio
import json
from types import SimpleNamespace

import pytest

from app.github_publish import (
    GITHUB_API_BASE_URL,
    publish_workspace_product,
    supports_github_publish,
)


BASE_SHA = "a" * 40
BASE_TREE_SHA = "b" * 40
NEW_TREE_SHA = "c" * 40
COMMIT_SHA = "d" * 40


def _provider(**overrides):
    values = {
        "provider_type": "github",
        "enabled": True,
        "api_key": "github-secret-token",
        "api_base": GITHUB_API_BASE_URL,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_supports_only_saved_github_credentials_on_the_official_api():
    assert supports_github_publish(_provider())
    assert supports_github_publish(_provider(api_base=None))
    assert not supports_github_publish(None)
    assert not supports_github_publish(_provider(api_key=None))
    assert not supports_github_publish(_provider(enabled=False))
    assert not supports_github_publish(_provider(provider_type="github-enterprise"))
    assert not supports_github_publish(_provider(api_base="https://api.github.com.attacker.example"))
    assert not supports_github_publish(_provider(api_base="http://api.github.com"))
    assert not supports_github_publish(_provider(api_base="https://user:pass@api.github.com"))


def test_publish_product_creates_one_commit_on_a_new_branch(monkeypatch):
    calls = []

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
            assert headers["X-GitHub-Api-Version"] == "2022-11-28"
            calls.append({"method": method, "url": url, "headers": headers, "json": json})
            if url.endswith("/repos/acme/widget"):
                return FakeResponse(200, {
                    "default_branch": "main",
                    "archived": False,
                    "permissions": {"push": True},
                })
            if url.endswith("/git/ref/heads/main"):
                return FakeResponse(200, {"object": {"sha": BASE_SHA}})
            if url.endswith("/git/commits/" + BASE_SHA):
                return FakeResponse(200, {"tree": {"sha": BASE_TREE_SHA}})
            if url.endswith("/git/trees"):
                return FakeResponse(201, {"sha": NEW_TREE_SHA})
            if url.endswith("/git/commits"):
                return FakeResponse(201, {"sha": COMMIT_SHA})
            if url.endswith("/git/refs"):
                return FakeResponse(201, {"ref": "refs/heads/ai-ecosystem/widget-run123456"})
            raise AssertionError("Unexpected GitHub API request: " + url)

    monkeypatch.setattr("app.github_publish.httpx.AsyncClient", FakeClient)
    result = asyncio.run(publish_workspace_product(
        "github-secret-token",
        repository="acme/widget",
        product_name="Widget",
        files={
            "README.md": "# Widget\nA new product.",
            "src/main.py": "print('hello')\n",
        },
        run_id="run-12345678",
    ))

    assert result["repository"] == "acme/widget"
    assert result["default_branch"] == "main"
    assert result["branch"] == "ai-ecosystem/widget-run123456"
    assert result["commit_sha"] == COMMIT_SHA
    assert result["file_count"] == 2
    assert result["status"] == "published"
    assert len(calls) == 6
    tree_call = next(item for item in calls if item["url"].endswith("/git/trees"))
    assert tree_call["method"] == "POST"
    assert tree_call["json"]["base_tree"] == BASE_TREE_SHA
    assert {item["path"] for item in tree_call["json"]["tree"]} == {
        "README.md", "src/main.py"
    }
    assert next(item for item in calls if item["url"].endswith("/git/commits"))["json"]["parents"] == [BASE_SHA]
    ref_call = next(item for item in calls if item["url"].endswith("/git/refs"))
    assert ref_call["json"] == {
        "ref": "refs/heads/ai-ecosystem/widget-run123456",
        "sha": COMMIT_SHA,
    }
    assert "/git/refs/heads/main" not in [item["url"] for item in calls]


@pytest.mark.parametrize("repository", [
    "https://github.com/acme/widget",
    "acme/widget.git",
    "../widget",
    "acme",
    "acme/widget?ref=main",
])
def test_rejects_noncanonical_repository_input(repository):
    with pytest.raises(ValueError, match="owner/repository"):
        asyncio.run(publish_workspace_product(
            "github-secret-token",
            repository=repository,
            product_name="Widget",
            files={"README.md": "Hello"},
            run_id="run-12345678",
        ))


@pytest.mark.parametrize("branch", [
    "../main",
    "refs/heads/main",
    "bad branch",
    "feature//oops",
    "feature/../main",
])
def test_rejects_unsafe_branch_names(branch):
    from app.github_publish import _validate_branch_component

    with pytest.raises(ValueError):
        _validate_branch_component(branch)


def test_rejects_archived_repo_or_missing_write_permission(monkeypatch):
    class FakeResponse:
        def __init__(self, status_code, body):
            self.status_code = status_code
            self.headers = {"content-type": "application/json"}
            self.body = json.dumps(body).encode()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield self.body

    class FakeClient:
        def __init__(self, **kwargs):
            self.document = {"default_branch": "main", "archived": True}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None, json=None):
            return FakeResponse(200, self.document)

    monkeypatch.setattr("app.github_publish.httpx.AsyncClient", FakeClient)
    with pytest.raises(RuntimeError, match="archived"):
        asyncio.run(publish_workspace_product(
            "github-secret-token",
            repository="acme/widget",
            product_name="Widget",
            files={"README.md": "Hello"},
            run_id="run-12345678",
        ))


def test_rejects_unbounded_or_unsafe_product_paths_before_network(monkeypatch):
    def network_must_not_run(*args, **kwargs):
        raise AssertionError("Invalid product content must not be sent to GitHub.")

    monkeypatch.setattr("app.github_publish.httpx.AsyncClient", network_must_not_run)
    with pytest.raises(ValueError, match="unsafe Git file path"):
        asyncio.run(publish_workspace_product(
            "github-secret-token",
            repository="acme/widget",
            product_name="Widget",
            files={"../README.md": "Hello"},
            run_id="run-12345678",
        ))
    with pytest.raises(ValueError, match="2 MB"):
        asyncio.run(publish_workspace_product(
            "github-secret-token",
            repository="acme/widget",
            product_name="Widget",
            files={"README.md": "x" * 2_000_001},
            run_id="run-12345678",
        ))
