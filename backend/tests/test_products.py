import asyncio
import base64
import io
import zipfile

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, Base, WorkspaceProduct
from app.schemas import (
    WorkspaceProductBulkFileDelete,
    WorkspaceProductCreate,
    WorkspaceProductFileRename,
)

from app.products import (
    MAX_PRODUCT_FILE_BYTES,
    MAX_PRODUCT_FILES,
    MAX_PRODUCT_TOTAL_BYTES,
    BINARY_PRODUCT_FILE_PREFIX,
    build_product_archive,
    classify_product_check_evidence,
    decode_binary_product_file,
    is_binary_product_file,
    validate_product_description,
    validate_product_files,
    validate_product_name,
)


@pytest.mark.parametrize(
    ("overrides", "expected_state", "expected_match", "expected_verified"),
    [
        ({}, "current_passed", True, True),
        ({"audit_status": "failed"}, "current_failed", True, False),
        ({"result_status": "failed", "exit_code": 1}, "current_failed", True, False),
        ({"result_status": "passed", "exit_code": 1}, "current_failed", True, False),
        ({"result_status": "unavailable", "exit_code": None}, "current_unverified", True, False),
        ({"fingerprint": "a" * 64}, "stale", False, False),
        ({"fingerprint": None, "algorithm": None}, "legacy_unknown", None, False),
        ({"algorithm": "sha256-unknown"}, "invalid_evidence", None, False),
        ({"result_fingerprint": "b" * 64}, "invalid_evidence", True, False),
        ({"result_file_count": 2}, "invalid_evidence", True, False),
        ({"result_product_id": "another-product"}, "invalid_evidence", True, False),
        ({"result_action": "python_tests"}, "invalid_evidence", True, False),
    ],
)
def test_product_check_evidence_requires_matching_current_revision_and_consistent_receipt(
    overrides, expected_state, expected_match, expected_verified
):
    arguments = {
        "product_id": "product-1",
        "action": "node_check",
        "artifact_revision_sha256": "a" * 64,
        "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
        "artifact_file_count": 1,
    }
    result = {
        "product_id": "product-1",
        "action": "node_check",
        "status": "passed",
        "exit_code": 0,
        "artifact_revision_sha256": "a" * 64,
        "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
        "artifact_file_count": 1,
    }
    audit_status = "executed"
    if "audit_status" in overrides:
        audit_status = overrides["audit_status"]
    if "result_status" in overrides:
        result["status"] = overrides["result_status"]
    if "exit_code" in overrides:
        result["exit_code"] = overrides["exit_code"]
    if "fingerprint" in overrides:
        arguments["artifact_revision_sha256"] = overrides["fingerprint"]
    if "algorithm" in overrides:
        arguments["artifact_fingerprint_algorithm"] = overrides["algorithm"]
    if "result_fingerprint" in overrides:
        result["artifact_revision_sha256"] = overrides["result_fingerprint"]
    if "result_file_count" in overrides:
        result["artifact_file_count"] = overrides["result_file_count"]
    if "result_product_id" in overrides:
        result["product_id"] = overrides["result_product_id"]
    if "result_action" in overrides:
        result["action"] = overrides["result_action"]
    if "fingerprint" in overrides and overrides["fingerprint"] is None:
        arguments.pop("artifact_revision_sha256")
    if "algorithm" in overrides and overrides["algorithm"] is None:
        arguments.pop("artifact_fingerprint_algorithm")

    evidence = classify_product_check_evidence(
        product_id="product-1",
        current_revision_sha256="a" * 64,
        audit_status=audit_status,
        arguments=arguments,
        result=result,
    )
    assert evidence == {
        "verification_state": expected_state,
        "matches_current_revision": expected_match,
        "verified_for_current_revision": expected_verified,
    }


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


def test_binary_product_files_are_validated_by_original_byte_size_and_preserved_in_zip():
    pdf_bytes = b"%PDF-1.7\\n\\x00\\xffbinary-pdf-content\\n"
    encoded = BINARY_PRODUCT_FILE_PREFIX + base64.b64encode(pdf_bytes).decode("ascii")

    validated = validate_product_files({"reports/sample.pdf": encoded})

    assert validated["reports/sample.pdf"] == encoded
    assert is_binary_product_file(validated["reports/sample.pdf"])
    assert decode_binary_product_file(validated["reports/sample.pdf"]) == pdf_bytes

    archive_bytes = build_product_archive("Uploaded files", validated)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        assert archive.read("reports/sample.pdf") == pdf_bytes


def test_binary_product_file_rejects_invalid_base64():
    with pytest.raises(ValueError, match="invalid Base64"):
        validate_product_files({
            "documents/report.pdf": BINARY_PRODUCT_FILE_PREFIX + "not-valid-base64!"
        })


def test_binary_product_file_limits_use_decoded_bytes_not_base64_length():
    within_limit = bytes(MAX_PRODUCT_FILE_BYTES)
    over_limit = bytes(MAX_PRODUCT_FILE_BYTES + 1)
    within_encoded = BINARY_PRODUCT_FILE_PREFIX + base64.b64encode(within_limit).decode("ascii")
    over_encoded = BINARY_PRODUCT_FILE_PREFIX + base64.b64encode(over_limit).decode("ascii")

    assert validate_product_files({"archive.zip": within_encoded})["archive.zip"] == within_encoded
    with pytest.raises(ValueError, match="exceeds"):
        validate_product_files({"archive.zip": over_encoded})


def test_workspace_product_tracks_creation_and_modification_dates_per_resource():
    product = WorkspaceProduct(
        name="Timestamped project",
        description="Per-file timestamp tracking.",
        files={
            "index.html": "<h1>Original</h1>",
            "src/app.js": "console.log('unchanged');",
            "remove.txt": "remove me",
        },
    )
    product.file_metadata = {
        "index.html": {
            "created_at": "2025-01-01T00:00:00+00:00",
            "updated_at": "2025-02-01T00:00:00+00:00",
        },
        "src/app.js": {
            "created_at": "2025-01-02T00:00:00+00:00",
            "updated_at": "2025-02-02T00:00:00+00:00",
        },
        "remove.txt": {
            "created_at": "2025-01-03T00:00:00+00:00",
            "updated_at": "2025-02-03T00:00:00+00:00",
        },
    }

    product.files = {
        "index.html": "<h1>Updated</h1>",
        "src/app.js": "console.log('unchanged');",
        "new.css": "body { margin: 0; }",
    }

    assert product.file_metadata["index.html"]["created_at"] == "2025-01-01T00:00:00+00:00"
    assert product.file_metadata["index.html"]["updated_at"] != "2025-02-01T00:00:00+00:00"
    assert product.file_metadata["src/app.js"] == {
        "created_at": "2025-01-02T00:00:00+00:00",
        "updated_at": "2025-02-02T00:00:00+00:00",
    }
    assert product.file_metadata["new.css"]["created_at"] == product.file_metadata["new.css"]["updated_at"]
    assert "remove.txt" not in product.file_metadata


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



def test_workspace_product_create_api_uploads_bundle_to_selected_agent_repository():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            agent = Agent(
                id="agent-upload-target",
                name="Research Analyst",
                model="gpt-4o-mini",
                system_prompt="You are a research analyst.",
            )
            session.add(agent)
            await session.commit()

            created = await main.create_workspace_product(
                WorkspaceProductCreate(
                    name="Uploaded research data",
                    description="Reference files provided by the user.",
                    agent_id=agent.id,
                    files={
                        "sources.csv": "title,url\\nExample,https://example.com\\n",
                        "notes.md": "# Research notes\\nUser-provided reference material.",
                        "report.pdf": BINARY_PRODUCT_FILE_PREFIX + base64.b64encode(b"%PDF-1.7\\n\\x00binary report").decode("ascii"),
                    },
                ),
                session=session,
            )

            assert created.created_by_agent_id == agent.id
            assert created.created_by_agent_name == agent.name
            assert created.name == "Uploaded research data"
            assert created.file_count == 3
            stored = await session.get(WorkspaceProduct, created.id)
            assert stored is not None
            assert stored.files["sources.csv"].startswith("title,url")
            expected_pdf = b"%PDF-1.7\\n\\x00binary report"
            archive_bytes = build_product_archive(stored.name, stored.files)
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                assert archive.read("report.pdf") == expected_pdf

            with pytest.raises(HTTPException) as invalid_file:
                await main.create_workspace_product(
                    WorkspaceProductCreate(
                        name="Unsafe upload",
                        agent_id=agent.id,
                        files={"../outside.txt": "must not be stored"},
                    ),
                    session=session,
                )
            assert invalid_file.value.status_code == 422

            with pytest.raises(HTTPException) as missing_agent:
                await main.create_workspace_product(
                    WorkspaceProductCreate(
                        name="Missing target",
                        agent_id="does-not-exist",
                        files={"notes.txt": "test"},
                    ),
                    session=session,
                )
            assert missing_agent.value.status_code == 404

        await engine.dispose()

    asyncio.run(scenario())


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
            assert listed[0].file_count == 2
            assert listed[0].file_metadata["index.html"].created_at
            assert listed[0].file_metadata["index.html"].updated_at

            detail = await main.get_workspace_product("product-test-1", session=session)
            assert detail.files["index.html"] == "<h1>Hello</h1>"
            assert detail.file_metadata["index.html"].created_at == listed[0].file_metadata["index.html"].created_at
            assert detail.files["src/app.js"] == "console.log('hello');"

            response = await main.download_workspace_product("product-test-1", session=session)
            archive_content = bytearray()
            async for chunk in response.body_iterator:
                archive_content.extend(chunk.encode() if isinstance(chunk, str) else chunk)

            with zipfile.ZipFile(io.BytesIO(bytes(archive_content))) as archive:
                assert archive.read("index.html").decode() == "<h1>Hello</h1>"
                assert archive.read("src/app.js").decode() == "console.log('hello');"

        await engine.dispose()

    asyncio.run(scenario())



def test_workspace_product_api_reads_legacy_products_over_the_write_file_limit():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        files = {
            f"src/module-{index:03d}.txt": f"module {index}"
            for index in range(MAX_PRODUCT_FILES + 1)
        }

        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(
                WorkspaceProduct(
                    id="legacy-large-product",
                    name="Legacy large product",
                    description="A saved product created before the current file-count limit.",
                    files=files,
                    created_by_agent_id="agent-test-1",
                    created_by_agent_name="Web builder",
                    run_id=None,
                )
            )
            await session.commit()

            listed = await main.list_workspace_products(session=session)
            assert len(listed) == 1
            assert listed[0].id == "legacy-large-product"
            assert listed[0].file_count == MAX_PRODUCT_FILES + 1
            assert len(listed[0].file_paths) == MAX_PRODUCT_FILES + 1

            detail = await main.get_workspace_product(
                "legacy-large-product",
                session=session,
            )
            assert len(detail.files) == MAX_PRODUCT_FILES + 1
            assert detail.files["src/module-100.txt"] == "module 100"

            response = await main.download_workspace_product(
                "legacy-large-product",
                session=session,
            )
            archive_content = bytearray()
            async for chunk in response.body_iterator:
                archive_content.extend(
                    chunk.encode() if isinstance(chunk, str) else chunk
                )

            with zipfile.ZipFile(io.BytesIO(bytes(archive_content))) as archive:
                assert len(archive.namelist()) == MAX_PRODUCT_FILES + 1
                assert archive.read("src/module-100.txt").decode() == "module 100"

        await engine.dispose()

    asyncio.run(scenario())



def test_workspace_product_file_rename_preserves_content_and_creation_timestamp():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            product = WorkspaceProduct(
                id="product-rename-test",
                name="Rename test",
                description="Test resource file rename.",
                files={
                    "index.html": "<h1>Hello</h1>",
                    "src/app.js": "console.log('hello');",
                },
                created_by_agent_id="agent-test-1",
                created_by_agent_name="Web builder",
                run_id=None,
            )
            product.file_metadata = {
                "index.html": {
                    "created_at": "2025-01-01T00:00:00+00:00",
                    "updated_at": "2025-02-01T00:00:00+00:00",
                },
                "src/app.js": {
                    "created_at": "2025-01-02T00:00:00+00:00",
                    "updated_at": "2025-02-02T00:00:00+00:00",
                },
            }
            session.add(product)
            await session.commit()

            renamed = await main.rename_workspace_product_file(
                "product-rename-test",
                WorkspaceProductFileRename(
                    old_path="index.html",
                    new_path="pages/home.html",
                ),
                session=session,
            )
            assert renamed.files == {
                "pages/home.html": "<h1>Hello</h1>",
                "src/app.js": "console.log('hello');",
            }
            assert "index.html" not in renamed.file_metadata
            assert renamed.file_metadata["pages/home.html"].created_at.isoformat() == "2025-01-01T00:00:00+00:00"
            assert renamed.file_metadata["pages/home.html"].updated_at.isoformat() != "2025-02-01T00:00:00+00:00"
            assert renamed.file_metadata["src/app.js"].created_at.isoformat() == "2025-01-02T00:00:00+00:00"

            with pytest.raises(HTTPException) as conflict:
                await main.rename_workspace_product_file(
                    "product-rename-test",
                    WorkspaceProductFileRename(
                        old_path="pages/home.html",
                        new_path="src/app.js",
                    ),
                    session=session,
                )
            assert conflict.value.status_code == 409

            with pytest.raises(HTTPException) as unsafe:
                await main.rename_workspace_product_file(
                    "product-rename-test",
                    WorkspaceProductFileRename(
                        old_path="pages/home.html",
                        new_path="../outside.txt",
                    ),
                    session=session,
                )
            assert unsafe.value.status_code == 422

        await engine.dispose()

    asyncio.run(scenario())


def test_workspace_product_file_delete_supports_removing_the_last_resource():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(
                WorkspaceProduct(
                    id="product-delete-test",
                    name="Delete test",
                    description="Test resource file deletion.",
                    files={
                        "index.html": "<h1>Delete me</h1>",
                        "src/app.js": "console.log('keep briefly');",
                    },
                    created_by_agent_id="agent-test-1",
                    created_by_agent_name="Web builder",
                    run_id=None,
                )
            )
            await session.commit()

            remaining = await main.delete_workspace_product_file(
                "product-delete-test",
                path="index.html",
                session=session,
            )
            assert remaining.files == {"src/app.js": "console.log('keep briefly');"}
            assert "index.html" not in remaining.file_metadata

            empty = await main.delete_workspace_product_file(
                "product-delete-test",
                path="src/app.js",
                session=session,
            )
            assert empty.files == {}
            assert empty.file_paths == []
            assert empty.file_count == 0
            assert empty.file_metadata == {}

            # An empty project remains readable and can still be downloaded as an empty ZIP.
            detail = await main.get_workspace_product("product-delete-test", session=session)
            assert detail.files == {}
            response = await main.download_workspace_product("product-delete-test", session=session)
            archive_content = bytearray()
            async for chunk in response.body_iterator:
                archive_content.extend(chunk.encode() if isinstance(chunk, str) else chunk)
            with zipfile.ZipFile(io.BytesIO(bytes(archive_content))) as archive:
                assert archive.namelist() == []

            with pytest.raises(HTTPException) as missing:
                await main.delete_workspace_product_file(
                    "product-delete-test",
                    path="missing.txt",
                    session=session,
                )
            assert missing.value.status_code == 404

        await engine.dispose()

    asyncio.run(scenario())



def test_workspace_product_bulk_delete_removes_selected_files_across_projects():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([
                WorkspaceProduct(
                    id="bulk-delete-project-a",
                    name="Project A",
                    files={
                        "index.html": "<h1>A</h1>",
                        "src/app.js": "console.log('A');",
                    },
                    created_by_agent_id="agent-a",
                    created_by_agent_name="Agent A",
                    run_id=None,
                ),
                WorkspaceProduct(
                    id="bulk-delete-project-b",
                    name="Project B",
                    files={
                        "README.md": "# B",
                        "src/main.py": "print('B')",
                    },
                    created_by_agent_id="agent-b",
                    created_by_agent_name="Agent B",
                    run_id=None,
                ),
            ])
            await session.commit()

            result = await main.bulk_delete_workspace_product_files(
                WorkspaceProductBulkFileDelete(resources=[
                    {"product_id": "bulk-delete-project-a", "path": "index.html"},
                    {"product_id": "bulk-delete-project-a", "path": "src/app.js"},
                    {"product_id": "bulk-delete-project-b", "path": "README.md"},
                ]),
                session=session,
            )

            assert result.deleted_count == 3
            products = {product.id: product for product in result.products}
            assert products["bulk-delete-project-a"].file_paths == []
            assert products["bulk-delete-project-a"].file_count == 0
            assert products["bulk-delete-project-b"].file_paths == ["src/main.py"]
            assert products["bulk-delete-project-b"].file_count == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_workspace_product_bulk_delete_is_atomic_when_one_resource_is_missing():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([
                WorkspaceProduct(
                    id="bulk-atomic-project-a",
                    name="Project A",
                    files={"index.html": "<h1>A</h1>"},
                    created_by_agent_id="agent-a",
                    created_by_agent_name="Agent A",
                    run_id=None,
                ),
                WorkspaceProduct(
                    id="bulk-atomic-project-b",
                    name="Project B",
                    files={"README.md": "# B"},
                    created_by_agent_id="agent-b",
                    created_by_agent_name="Agent B",
                    run_id=None,
                ),
            ])
            await session.commit()

            with pytest.raises(HTTPException) as missing:
                await main.bulk_delete_workspace_product_files(
                    WorkspaceProductBulkFileDelete(resources=[
                        {"product_id": "bulk-atomic-project-a", "path": "index.html"},
                        {"product_id": "bulk-atomic-project-b", "path": "missing.txt"},
                    ]),
                    session=session,
                )
            assert missing.value.status_code == 404
            assert (await session.get(WorkspaceProduct, "bulk-atomic-project-a")).files == {
                "index.html": "<h1>A</h1>"
            }
            assert (await session.get(WorkspaceProduct, "bulk-atomic-project-b")).files == {
                "README.md": "# B"
            }

        await engine.dispose()

    asyncio.run(scenario())


def test_workspace_product_bulk_delete_rejects_duplicate_targets():
    with pytest.raises(ValueError, match="only be selected once"):
        WorkspaceProductBulkFileDelete(resources=[
            {"product_id": "project-id", "path": "index.html"},
            {"product_id": "project-id", "path": "index.html"},
        ])
