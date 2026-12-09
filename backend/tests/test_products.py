import asyncio
import io
import zipfile

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Base, WorkspaceProduct

from app.products import (
    MAX_PRODUCT_FILE_BYTES,
    MAX_PRODUCT_FILES,
    MAX_PRODUCT_TOTAL_BYTES,
    build_product_archive,
    new_git_workspace_requested,
    new_workspace_product_requested,
    validate_product_description,
    validate_product_files,
    validate_product_name,
    workspace_product_write_matches_task,
)


def test_product_file_tree_accepts_a_small_web_project():
    files = {
        "index.html": "<!doctype html><html><body>Hello</body></html>",
        "src/app.js": "console.log('hello');",
        "styles/main.css": "body { margin: 0; }",
    }

    result = validate_product_files(files)

    assert result == files


@pytest.mark.parametrize(
    "path",
    [
        "../outside.txt",
        "src/../../outside.txt",
        "/absolute/path.txt",
        "C:/Windows/win.ini",
        "src\\windows-path.txt",
        ".env",
        "config/.env.production",
        ".git/config",
        "node_modules/package/index.js",
        "__pycache__/module.pyc",
        "keys/private.pem",
        "credentials.json",
        "settings.secret",
        ".npmrc",
        ".pypirc",
        ".netrc",
        ".htpasswd",
        "auth.json",
    ],
)
def test_product_file_tree_rejects_unsafe_paths(path):
    with pytest.raises(ValueError):
        validate_product_files({path: "not safe"})


def test_product_file_tree_accepts_large_repository_source_snapshot():
    files = {
        f"src/module_{index:03d}.py": "x" * 10_500
        for index in range(439)
    }

    result = validate_product_files(files)

    assert len(result) == 439
    assert sum(len(content.encode("utf-8")) for content in result.values()) > 3_000_000


def test_product_file_tree_allows_credential_related_source_and_documentation_files():
    files = {
        "src/ai_company/agent_credentials.py": "class CredentialManager: pass",
        "src/ai_company/credential_cli.py": "def main(): pass",
        "src/ai_company/credential_store.py": "class CredentialStore: pass",
        "tests/test_agent_credentials.py": "def test_credentials(): pass",
        "docs/STAGE_57_CREDENTIAL_SCOPED_AGENT_RUN_INBOX_2026-12-02.md": "# Credential scope",
    }

    assert validate_product_files(files) == files

    with pytest.raises(ValueError, match="Private credentials"):
        validate_product_files({"config/credential_store.json": "{}"})


def test_product_file_tree_enforces_count_and_per_file_size_limits():
    with pytest.raises(ValueError, match="at most"):
        validate_product_files({f"file-{index}.txt": "" for index in range(MAX_PRODUCT_FILES + 1)})

    with pytest.raises(ValueError, match="exceeds"):
        validate_product_files({"large.txt": "x" * (MAX_PRODUCT_FILE_BYTES + 1)})


def test_product_file_tree_enforces_total_size_limit():
    files = {
        f"file-{index}.txt": "x" * (MAX_PRODUCT_FILE_BYTES - 1)
        for index in range(MAX_PRODUCT_TOTAL_BYTES // (MAX_PRODUCT_FILE_BYTES - 1) + 1)
    }
    with pytest.raises(ValueError, match="cannot exceed"):
        validate_product_files(files)


def test_product_name_and_description_are_bounded_and_normalized():
    assert validate_product_name("  Demo   Website  ") == "Demo Website"
    assert validate_product_description("  A product.  ") == "A product."
    with pytest.raises(ValueError):
        validate_product_name("   ")
    with pytest.raises(ValueError):
        validate_product_description("x" * 2001)


def test_product_archive_contains_validated_project_files():
    files = {
        "index.html": "<h1>Project</h1>",
        "src/main.js": "export const answer = 42;",
    }

    archive_bytes = build_product_archive("Demo", files)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        assert set(archive.namelist()) == set(files)
        assert archive.read("index.html").decode("utf-8") == files["index.html"]
        assert archive.read("src/main.js").decode("utf-8") == files["src/main.js"]


def test_product_archive_rejects_path_traversal_before_packaging():
    with pytest.raises(ValueError, match="\\.\\."):
        build_product_archive("Demo", {"../secret.txt": "secret"})



def test_workspace_product_api_lists_reads_and_downloads_saved_source():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(
                WorkspaceProduct(
                    id="product-test-1",
                    name="Demo website",
                    description="A demo website source bundle.",
                    files={
                        "index.html": "<h1>Hello</h1>",
                        "src/app.js": "console.log('hello');",
                        ".github/workflows/build-attestation.yml": "name: Build and attest\npermissions:\n  contents: read\n  id-token: write\n  attestations: write\njobs:\n  build:\n    permissions:\n      contents: read\n      id-token: write\n      attestations: write\n    steps:\n      - uses: actions/checkout@v4\n",
                    },
                    created_by_agent_id="agent-test-1",
                    created_by_agent_name="Web builder",
                    run_id=None,
                )
            )
            await session.commit()

            listed = await main.list_workspace_products(session=session)
            assert len(listed) == 1
            assert listed[0].id == "product-test-1"
            assert listed[0].file_count == 3

            detail = await main.get_workspace_product("product-test-1", session=session)
            assert detail.files["index.html"] == "<h1>Hello</h1>"
            assert detail.files["src/app.js"] == "console.log('hello');"
            assert detail.files[".github/workflows/build-attestation.yml"] == "name: Build and attest\npermissions:\n  contents: read\n  id-token: write\n  attestations: write\njobs:\n  build:\n    permissions:\n      contents: read\n      id-token: write\n      attestations: write\n    steps:\n      - uses: actions/checkout@v4\n"

            response = await main.download_workspace_product("product-test-1", session=session)
            archive_content = bytearray()
            async for chunk in response.body_iterator:
                archive_content.extend(chunk.encode() if isinstance(chunk, str) else chunk)

            with zipfile.ZipFile(io.BytesIO(bytes(archive_content))) as archive:
                assert archive.read("index.html").decode() == "<h1>Hello</h1>"
                assert archive.read("src/app.js").decode() == "console.log('hello');"
                assert archive.read(".github/workflows/build-attestation.yml").decode() == "name: Build and attest\npermissions:\n  contents: read\n  id-token: write\n  attestations: write\njobs:\n  build:\n    permissions:\n      contents: read\n      id-token: write\n      attestations: write\n    steps:\n      - uses: actions/checkout@v4\n"

        await engine.dispose()

    asyncio.run(scenario())



@pytest.mark.parametrize(
    "query",
    [
        "Create a new project for task tracking.",
        "Build another standalone web app.",
        "Make a brand-new dashboard for reporting.",
        "I need a separate website for this business.",
    ],
)
def test_new_workspace_product_intent_detects_independent_projects(query):
    assert new_workspace_product_requested(query)


@pytest.mark.parametrize(
    "query",
    [
        "Update the existing app with a new feature.",
        "Add another component to this project.",
        "Create a new branch in the existing repository.",
        "Revise the current website's dashboard.",
    ],
)
def test_new_workspace_product_intent_does_not_mistake_revisions_for_new_projects(query):
    assert not new_workspace_product_requested(query)



@pytest.mark.parametrize(
    "query",
    [
        "Use PowerShell to build a new website for my business.",
        "Can you use Git to create a new dashboard?",
        "Please create a new standalone app.",
        "I need you to write a script for this project.",
    ],
)
def test_workspace_product_write_intent_accepts_direct_and_tool_assisted_requests(query):
    assert workspace_product_write_matches_task(query)


@pytest.mark.parametrize(
    "query",
    [
        "How do I use PowerShell to create a website?",
        "Explain how to build a new application.",
        "Do not create a new product.",
        "Without modifying the existing project, explain the Git workflow.",
    ],
)
def test_workspace_product_write_intent_rejects_explanations_and_denials(query):
    assert not workspace_product_write_matches_task(query)



@pytest.mark.parametrize(
    "query",
    [
        "Build a dashboard for the sales team.",
        "Use PowerShell to build a website for my business.",
        "Create an application for inventory tracking.",
        "Write a standalone Python script for reporting.",
    ],
)
def test_new_workspace_product_intent_detects_implicit_new_builds(query):
    assert new_workspace_product_requested(query)


@pytest.mark.parametrize(
    "query",
    [
        "Update the existing website with a dashboard.",
        "Build a feature in the current app.",
        "Create a new branch in the existing repository.",
        "Fix the saved project script.",
    ],
)
def test_new_workspace_product_intent_preserves_existing_projects(query):
    assert not new_workspace_product_requested(query)



@pytest.mark.parametrize(
    "query",
    [
        "Use PowerShell to create a maintenance script in this software project.",
        "Create a new dashboard page in the existing website.",
        "Build a feature in the current app.",
        "Add another component to this project.",
    ],
)
def test_new_product_intent_keeps_new_files_inside_existing_projects(query):
    assert not new_workspace_product_requested(query)


def test_new_product_intent_detects_new_standalone_product_without_existing_scope():
    assert new_workspace_product_requested("Create a new website for my business.")



@pytest.mark.parametrize(
    "query",
    [
        "Do not create a new website.",
        "No new website.",
        "No new dashboard, please.",
        "There is no need to create a new app.",
        "Please don't build a new application.",
        "I don't want a new dashboard.",
        "Explain how to build a new app.",
        "How do I create a new website?",
        "Do not create a new website; use Git only to inspect the current status.",
    ],
)
def test_new_workspace_product_intent_rejects_negated_or_explanatory_mentions(query):
    assert not new_workspace_product_requested(query)


def test_new_workspace_product_intent_allows_a_clear_new_request_after_a_negation():
    assert new_workspace_product_requested(
        "Do not create a new app, but create a separate website for this business."
    )


def test_workspace_product_api_lists_more_than_five_saved_products():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([
                WorkspaceProduct(
                    id=f"product-list-{index}",
                    name=f"Product {index}",
                    description=f"Saved product {index}",
                    files={"README.md": f"# Product {index}"},
                    created_by_agent_id="agent-list-test",
                    created_by_agent_name="Product listing agent",
                )
                for index in range(8)
            ])
            await session.commit()

            listed = await main.list_workspace_products(limit=100, session=session)
            assert len(listed) == 8
            assert {item.id for item in listed} == {
                f"product-list-{index}" for index in range(8)
            }

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "query",
    [
        "Initialize a Git repository for my codebase.",
        "Create a new Git project.",
        "Set up a fresh repository with Git.",
        "Start a brand-new Git repo.",
        "I need a new Git repository.",
    ],
)
def test_new_git_workspace_intent_detects_initialization_requests(query):
    assert new_git_workspace_requested(query)


@pytest.mark.parametrize(
    "query",
    [
        "Show me how to initialize a Git repository.",
        "Explain Git repositories.",
        "Check the status of my existing repository.",
        "Do not initialize a Git repository.",
        "Don't initialize a new Git repository.",
        "I don't need a new Git repo.",
        "I don't want a new repository.",
        "No new Git repo.",
        "No new repository, just inspect the current status.",
        "There is no need to initialize a new Git repository.",
        "Create a new branch in the existing repository.",
        "Create a feature branch in my existing Git repo.",
        "Do not create a new repo; only inspect the existing branch.",
    ],
)
def test_new_git_workspace_intent_rejects_explanations_existing_repos_and_denials(query):
    assert not new_git_workspace_requested(query)


def test_new_git_workspace_intent_accepts_affirmative_clause_after_denial():
    assert new_git_workspace_requested(
        "Do not initialize a Git repo, but create a separate Git repository for this project."
    )


@pytest.mark.parametrize(
    "query",
    [
        "Create a new feature in the app.",
        "Create a feature in an app.",
        "Add a new module inside the application.",
        "Create a new page for my website.",
    ],
)
def test_new_workspace_product_intent_does_not_treat_in_app_changes_as_new_products(query):
    assert not new_workspace_product_requested(query)


@pytest.mark.parametrize(
    "query",
    [
        "Create a repository branch.",
        "Create a new repository branch.",
        "Create a repo branch.",
        "Create a new Git repo branch.",
    ],
)
def test_new_git_workspace_intent_does_not_treat_branch_creation_as_repo_initialization(query):
    assert not new_git_workspace_requested(query)


def test_workspace_product_write_intent_allows_update_after_a_negated_creation_clause():
    assert workspace_product_write_matches_task(
        "Do not create a new app; update the existing website with a feature."
    )


def test_workspace_product_write_intent_allows_update_after_a_negated_creation_with_comma():
    assert workspace_product_write_matches_task(
        "Do not create a new app, but update the existing website with a feature."
    )


def test_workspace_product_write_intent_rejects_multiple_negated_write_clauses():
    assert not workspace_product_write_matches_task(
        "Do not create a new app, and do not update the existing website."
    )


@pytest.mark.parametrize(
    ("path", "content"),
    [
        ("src/credential_store.py", "API_KEY = 'hard-coded-api-key-value-123456'\n"),
        ("src/settings.py", "GITHUB_TOKEN = 'ghp_" + "A" * 36 + "'\n"),
        ("docs/deployment.md", "DATABASE_URL: postgresql://deploy:hardcoded-password@db.example.com:5432/app\n"),
        ("config/runtime.json", '{"api_key": "another-hardcoded-secret-value"}'),
    ],
)
def test_product_file_tree_rejects_embedded_credentials_in_any_file(path, content):
    with pytest.raises(ValueError, match="embedded credential"):
        validate_product_files({path: content})



def test_product_file_tree_allows_github_actions_id_token_permission_in_workflow():
    content = "name: Build and attest\npermissions:\n  contents: read\n  id-token: write\n  attestations: write\njobs:\n  build:\n    permissions:\n      contents: read\n      id-token: write\n      attestations: write\n    steps:\n      - uses: actions/checkout@v4\n"
    files = {".github/workflows/build-attestation.yml": content}
    assert validate_product_files(files) == files


def test_product_file_tree_allows_github_actions_secret_expressions():
    content = (
        "name: Publish\\n"
        "jobs:\\n"
        "  publish:\\n"
        "    steps:\\n"
        "      - name: Publish release\\n"
        "        env:\\n"
        "          API_KEY: ${{ secrets.API_KEY }}\\n"
        "          GITHUB_TOKEN: ${{ github.token }}\\n"
        "          DEPLOY_PASSWORD: ${{ secrets.DEPLOY_PASSWORD }}\\n"
        "        run: echo publishing\\n"
    )
    files = {".github/workflows/publish.yml": content}
    assert validate_product_files(files) == files

def test_product_file_tree_still_rejects_hard_coded_id_token_values_outside_workflow_permissions():
    with pytest.raises(ValueError, match="embedded credential"):
        validate_product_files({"src/config.yml": "id-token: hard-coded-token-value-123456\n"})

def test_product_file_tree_rejects_private_key_material_in_a_source_file():
    content = (
        "PRIVATE_KEY = '''-----BEGIN PRIVATE KEY-----\n"
        "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcw\n"
        "-----END PRIVATE KEY-----'''\n"
    )
    with pytest.raises(ValueError, match="embedded credential"):
        validate_product_files({"src/credential_store.py": content})


def test_product_file_tree_allows_environment_references_and_documented_placeholders():
    environment_reference = chr(36) + "{GITHUB_TOKEN}"
    files = {
        "src/credential_store.py": (
            "API_KEY = os.getenv('API_KEY')\n"
            "PASSWORD = settings.database_password\n"
            "GITHUB_TOKEN = '" + environment_reference + "'\n"
            "class CredentialStore: pass\n"
        ),
        "docs/deployment.md": (
            "Set api_key: your_api_key_here in your local environment.\n"
        ),
    }
    assert validate_product_files(files) == files

