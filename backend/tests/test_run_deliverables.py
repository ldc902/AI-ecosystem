import asyncio
import base64
import hashlib
import io
import json
import zipfile

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import run_deliverables
from app.models import (
    AgentExecution,
    Base,
    RunRecord,
    WorkspaceAsset,
    WorkspaceProduct,
)
from app.products import BINARY_PRODUCT_FILE_PREFIX, product_revision_sha256


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def _response_bytes(response) -> bytes:
    chunks = bytearray()
    async for chunk in response.body_iterator:
        chunks.extend(chunk.encode() if isinstance(chunk, str) else chunk)
    return bytes(chunks)


def test_run_deliverables_archive_contains_provenance_trace_products_and_media():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        image_bytes = b"\x89PNG\r\n\x1a\ncreated-image"
        pdf_bytes = b"%PDF-1.7 generated-report"
        async with sessions() as session:
            run = RunRecord(
                id="run-deliverables-1",
                prompt="Create and verify a small website and preview image.",
                strategy="workflow",
                status="completed",
                result="The website and preview image were created and checked.",
            )
            run.steps = [
                AgentExecution(
                    id="step-deliverables-1",
                    run_id=run.id,
                    agent_id="agent-builder",
                    agent_name="Builder",
                    model="openai/test-model",
                    phase="work",
                    status="completed",
                    input_summary="Build the website and preview.",
                    execution_plan={"acceptance_checks": ["Build succeeds", "Preview exists"]},
                    output="Build completed successfully.",
                    duration_ms=125,
                )
            ]
            session.add_all([
                run,
                WorkspaceProduct(
                    id="product-deliverables-1",
                    name="Generated website",
                    description="A small generated website.",
                    files={
                        "index.html": "<h1>Ready</h1>",
                        "reports/preview.pdf": (
                            BINARY_PRODUCT_FILE_PREFIX
                            + base64.b64encode(pdf_bytes).decode("ascii")
                        ),
                    },
                    created_by_agent_id="agent-builder",
                    created_by_agent_name="Builder",
                    run_id=run.id,
                ),
                WorkspaceAsset(
                    id="asset-deliverables-1",
                    name="preview.png",
                    mime_type="image/png",
                    data=image_bytes,
                    source_url="https://cdn.example.test/image.png?signature=must-not-export",
                    size_bytes=len(image_bytes),
                    run_id=run.id,
                    agent_id="agent-builder",
                    agent_name="Builder",
                    integration_name="Image generator",
                ),
                WorkspaceProduct(
                    id="product-other-run",
                    name="Unrelated output",
                    files={"notes.md": "Not part of this run."},
                    run_id="another-run",
                ),
                WorkspaceAsset(
                    id="asset-other-run",
                    name="other.png",
                    mime_type="image/png",
                    data=b"other",
                    size_bytes=5,
                    run_id="another-run",
                ),
            ])
            await session.commit()

            response = await run_deliverables.download_run_deliverables_archive(
                run.id,
                session=session,
            )
            assert response.media_type == "application/zip"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert "run-deliverables-1-deliverables.zip" in response.headers["Content-Disposition"]

            archive_bytes = await _response_bytes(response)
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                assert archive.testzip() is None
                names = set(archive.namelist())
                assert "README.md" in names
                assert "run/request.md" in names
                assert "run/result.md" in names
                assert "run/execution-trace.json" in names
                assert "manifest.json" in names
                assert any(name.endswith("/index.html") for name in names)
                assert any(name.endswith("/preview.pdf") for name in names)
                assert any(name.endswith("-preview.png") for name in names)
                assert not any("Unrelated" in name or "other.png" in name for name in names)

                assert archive.read("run/request.md").decode() == run.prompt
                assert archive.read("run/result.md").decode() == run.result
                assert archive.read(next(name for name in names if name.endswith("/index.html"))).decode() == "<h1>Ready</h1>"
                assert archive.read(next(name for name in names if name.endswith("/preview.pdf"))) == pdf_bytes
                assert archive.read(next(name for name in names if name.endswith("-preview.png"))) == image_bytes

                trace = json.loads(archive.read("run/execution-trace.json"))
                assert trace["steps"][0]["agent_id"] == "agent-builder"
                assert trace["steps"][0]["execution_plan"]["acceptance_checks"] == [
                    "Build succeeds",
                    "Preview exists",
                ]
                manifest = json.loads(archive.read("manifest.json"))
                assert manifest["run"]["status"] == "completed"
                assert len(manifest["products"]) == 1
                assert len(manifest["assets"]) == 1
                assert manifest["assets"][0]["content_included"] is True

                exported_product = manifest["products"][0]
                assert exported_product["revision_algorithm"] == "sha256-canonical-json-v1"
                expected_revision = product_revision_sha256({
                    "index.html": "<h1>Ready</h1>",
                    "reports/preview.pdf": (
                        BINARY_PRODUCT_FILE_PREFIX
                        + base64.b64encode(pdf_bytes).decode("ascii")
                    ),
                })
                assert exported_product["revision_sha256"] == expected_revision
                portable_manifest = json.loads(
                    archive.read(exported_product["manifest_path"])
                )
                assert portable_manifest["revision"]["sha256"] == expected_revision
                assert portable_manifest["revision"]["binary_storage_prefix"] == (
                    BINARY_PRODUCT_FILE_PREFIX
                )

                reconstructed_product = {}
                for entry in portable_manifest["files"]:
                    raw_file = archive.read(entry["archive_path"])
                    if entry["storage_encoding"] == "binary-base64-envelope":
                        reconstructed_product[entry["path"]] = (
                            BINARY_PRODUCT_FILE_PREFIX
                            + base64.b64encode(raw_file).decode("ascii")
                        )
                    else:
                        reconstructed_product[entry["path"]] = raw_file.decode("utf-8")
                    assert len(raw_file) == entry["size_bytes"]
                    assert hashlib.sha256(raw_file).hexdigest() == entry["sha256"]
                assert product_revision_sha256(reconstructed_product) == expected_revision

                for entry in manifest["files"]:
                    contents = archive.read(entry["path"])
                    assert len(contents) == entry["size_bytes"]
                    assert hashlib.sha256(contents).hexdigest() == entry["sha256"]

                full_archive_text = b"".join(
                    archive.read(name) for name in archive.namelist()
                )
                assert b"must-not-export" not in full_archive_text
                assert b"source_url" not in full_archive_text

        await engine.dispose()

    asyncio.run(scenario())


def test_run_deliverables_archive_returns_not_found_and_rejects_unsafe_legacy_product_paths(
    monkeypatch,
):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            with pytest.raises(HTTPException) as missing:
                await run_deliverables.download_run_deliverables_archive(
                    "missing-run",
                    session=session,
                )
            assert missing.value.status_code == 404

            session.add(RunRecord(
                id="run-with-invalid-output",
                prompt="Review this stored result.",
                strategy="workflow",
                status="completed",
                result="Result",
            ))
            session.add(WorkspaceProduct(
                id="invalid-legacy-product",
                name="Invalid legacy output",
                files={"../outside.txt": "must not be archived"},
                run_id="run-with-invalid-output",
            ))
            await session.commit()

            with pytest.raises(HTTPException) as invalid:
                await run_deliverables.download_run_deliverables_archive(
                    "run-with-invalid-output",
                    session=session,
                )
            assert invalid.value.status_code == 422
            assert "path" in str(invalid.value.detail).lower() or "paths" in str(invalid.value.detail).lower()

        await engine.dispose()

    asyncio.run(scenario())


def test_run_deliverables_archive_enforces_uncompressed_size_budget(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(RunRecord(
                id="run-too-large",
                prompt="Build a file.",
                strategy="workflow",
                status="completed",
                result="Large result",
            ))
            session.add(WorkspaceProduct(
                id="large-product",
                name="Large product",
                files={"large.txt": "x" * 1024},
                run_id="run-too-large",
            ))
            await session.commit()

            monkeypatch.setattr(
                run_deliverables,
                "MAX_RUN_DELIVERABLE_ARCHIVE_BYTES",
                512,
            )
            with pytest.raises(HTTPException) as too_large:
                await run_deliverables.download_run_deliverables_archive(
                    "run-too-large",
                    session=session,
                )
            assert too_large.value.status_code == 413
            assert "export limit" in str(too_large.value.detail).lower()

        await engine.dispose()

    asyncio.run(scenario())
