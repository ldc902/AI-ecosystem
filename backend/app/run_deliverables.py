"""Owner-downloadable evidence bundles for completed or partial agent runs."""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import hashlib
import json
import mimetypes
import re
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_session
from app.models import RunRecord, WorkspaceAsset, WorkspaceProduct
from app.products import (
    BINARY_PRODUCT_FILE_PREFIX,
    decode_binary_product_file,
    is_binary_product_file,
    product_revision_sha256,
    validate_product_files,
)


MAX_RUN_DELIVERABLE_ARCHIVE_BYTES = 128 * 1024 * 1024
router = APIRouter()


class RunDeliverablesArchiveTooLarge(ValueError):
    """Raised when a run export would exceed its explicit uncompressed size budget."""


def _safe_archive_segment(value: Any, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "")).strip("-._")
    return (cleaned[:100] or fallback)


def _isoformat(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
        default=str,
    ).encode("utf-8")


def build_run_deliverables_archive(
    run: RunRecord,
    products: list[WorkspaceProduct],
    assets: list[WorkspaceAsset],
) -> bytes:
    """Build one bounded ZIP containing run evidence and persisted run outputs.

    Connector credentials, raw tool-action arguments, execution checkpoints, and
    external asset URLs are deliberately excluded from the export.
    """
    buffer = BytesIO()
    archived_paths: set[str] = set()
    archived_files: list[dict[str, Any]] = []
    total_uncompressed_bytes = 0

    def write_entry(
        archive: ZipFile,
        path: str,
        content: bytes,
        *,
        kind: str,
        media_type: str,
    ) -> None:
        nonlocal total_uncompressed_bytes
        if (
            not path
            or path.startswith("/")
            or "\\" in path
            or any(part in {"", ".", ".."} for part in path.split("/"))
        ):
            raise ValueError("A generated archive path failed safety validation.")
        if path in archived_paths:
            raise ValueError("The run contains duplicate archive paths.")
        next_total = total_uncompressed_bytes + len(content)
        if next_total > MAX_RUN_DELIVERABLE_ARCHIVE_BYTES:
            raise RunDeliverablesArchiveTooLarge(
                "The run deliverables exceed the 128 MiB export limit. "
                "Download large products or media assets separately."
            )
        archived_paths.add(path)
        total_uncompressed_bytes = next_total
        archive.writestr(path, content)
        archived_files.append({
            "path": path,
            "kind": kind,
            "media_type": media_type,
            "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        })

    execution_trace = {
        "run": {
            "id": run.id,
            "status": run.status,
            "strategy": run.strategy,
            "created_at": _isoformat(run.created_at),
            "completed_at": _isoformat(run.completed_at),
        },
        "steps": [
            {
                "id": step.id,
                "agent_id": step.agent_id,
                "agent_name": step.agent_name,
                "model": step.model,
                "phase": step.phase,
                "status": step.status,
                "input_summary": step.input_summary,
                "execution_plan": step.execution_plan,
                "output": step.output,
                "duration_ms": step.duration_ms,
                "created_at": _isoformat(step.created_at),
            }
            for step in sorted(
                list(run.steps or []),
                key=lambda item: (str(item.created_at or ""), item.id),
            )
        ],
    }

    product_manifest: list[dict[str, Any]] = []
    asset_manifest: list[dict[str, Any]] = []

    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        readme = (
            "# Run deliverables\n\n"
            f"- Run ID: `{run.id}`\n"
            f"- Status at export: **{run.status}**\n"
            f"- Strategy: {run.strategy}\n\n"
            "This archive combines the recorded request and result, an execution trace, "
            "and source/media outputs durably associated with this run. A partial or failed "
            "run remains labelled with its recorded status. The manifest contains SHA-256 "
            "digests for every packaged evidence file. Each product also has a portable "
            "manifest with a stable source-revision fingerprint and per-file checksums.\n\n"
            "External media URLs are not embedded. Raw connector credentials, tool-action "
            "arguments, and resumable execution checkpoints are not exported.\n"
        ).encode("utf-8")
        write_entry(
            archive,
            "README.md",
            readme,
            kind="readme",
            media_type="text/markdown",
        )
        write_entry(
            archive,
            "run/request.md",
            str(run.prompt or "").encode("utf-8"),
            kind="run_request",
            media_type="text/markdown",
        )
        write_entry(
            archive,
            "run/result.md",
            str(run.result or "No final result was recorded.").encode("utf-8"),
            kind="run_result",
            media_type="text/markdown",
        )
        write_entry(
            archive,
            "run/execution-trace.json",
            _json_bytes(execution_trace),
            kind="execution_trace",
            media_type="application/json",
        )

        for product in sorted(products, key=lambda item: (item.created_at, item.id)):
            files = validate_product_files(
                product.files or {},
                enforce_file_count_limit=False,
                allow_empty=True,
            )
            product_id = _safe_archive_segment(product.id, "product")
            product_name = _safe_archive_segment(product.name, "product")
            base_path = f"products/{product_name}-{product_id[:12]}"
            packaged_paths: list[str] = []
            product_file_entries: list[dict[str, Any]] = []
            for relative_path, stored_content in sorted(files.items()):
                is_binary = is_binary_product_file(stored_content)
                content = (
                    decode_binary_product_file(stored_content, path=relative_path)
                    if is_binary
                    else stored_content.encode("utf-8")
                )
                archive_path = f"{base_path}/{relative_path}"
                media_type = mimetypes.guess_type(relative_path)[0] or "application/octet-stream"
                write_entry(
                    archive,
                    archive_path,
                    content,
                    kind="product_file",
                    media_type=media_type,
                )
                packaged_paths.append(archive_path)
                product_file_entries.append({
                    "path": relative_path,
                    "archive_path": archive_path,
                    "media_type": media_type,
                    "size_bytes": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "storage_encoding": (
                        "binary-base64-envelope" if is_binary else "utf-8-text"
                    ),
                })

            revision_sha256 = product_revision_sha256(files)
            product_manifest_path = (
                f"metadata/product-manifests/{product_id}.json"
            )
            portable_product_manifest = {
                "schema_version": 1,
                "bundle_type": "agent-workspace-product",
                "name": product.name,
                "description": product.description or "",
                "created_at": _isoformat(product.created_at),
                "updated_at": _isoformat(product.updated_at),
                "revision": {
                    "algorithm": "sha256-canonical-json-v1",
                    "sha256": revision_sha256,
                    "canonical_json": (
                        "UTF-8 JSON object with sorted keys, compact separators "
                        "(',', ':'), and unescaped Unicode."
                    ),
                    "file_value_representation": (
                        "Text files are UTF-8 strings. Binary files are represented "
                        "by the binary_storage_prefix followed by standard Base64 "
                        "of the original bytes."
                    ),
                    "binary_storage_prefix": BINARY_PRODUCT_FILE_PREFIX,
                },
                "files": product_file_entries,
            }
            write_entry(
                archive,
                product_manifest_path,
                _json_bytes(portable_product_manifest),
                kind="product_manifest",
                media_type="application/json",
            )

            product_manifest.append({
                "id": product.id,
                "name": product.name,
                "description": product.description or "",
                "created_by_agent_id": product.created_by_agent_id,
                "created_by_agent_name": product.created_by_agent_name,
                "created_at": _isoformat(product.created_at),
                "updated_at": _isoformat(product.updated_at),
                "revision_algorithm": "sha256-canonical-json-v1",
                "revision_sha256": revision_sha256,
                "manifest_path": product_manifest_path,
                "files": packaged_paths,
            })

        for asset in sorted(assets, key=lambda item: (item.created_at, item.id)):
            asset_record = {
                "id": asset.id,
                "name": asset.name,
                "media_type": asset.mime_type,
                "size_bytes": int(asset.size_bytes or 0),
                "created_by_agent_id": asset.agent_id,
                "created_by_agent_name": asset.agent_name,
                "integration_name": asset.integration_name,
                "created_at": _isoformat(asset.created_at),
                "content_included": False,
                "archive_path": None,
            }
            if asset.data:
                asset_id = _safe_archive_segment(asset.id, "asset")
                asset_name = _safe_archive_segment(asset.name, "media")
                archive_path = f"assets/{asset_id[:12]}-{asset_name}"
                write_entry(
                    archive,
                    archive_path,
                    bytes(asset.data),
                    kind="media_asset",
                    media_type=asset.mime_type or "application/octet-stream",
                )
                asset_record["content_included"] = True
                asset_record["archive_path"] = archive_path
                asset_record["size_bytes"] = len(asset.data)
            asset_manifest.append(asset_record)

        manifest = {
            "schema_version": 1,
            "bundle_type": "agent-run-deliverables",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "run": {
                "id": run.id,
                "status": run.status,
                "strategy": run.strategy,
                "created_at": _isoformat(run.created_at),
                "completed_at": _isoformat(run.completed_at),
                "request_file": "run/request.md",
                "result_file": "run/result.md",
                "execution_trace_file": "run/execution-trace.json",
            },
            "products": product_manifest,
            "assets": asset_manifest,
            "files": archived_files,
            "total_uncompressed_bytes": total_uncompressed_bytes,
        }
        manifest_bytes = _json_bytes(manifest)
        if total_uncompressed_bytes + len(manifest_bytes) > MAX_RUN_DELIVERABLE_ARCHIVE_BYTES:
            raise RunDeliverablesArchiveTooLarge(
                "The run deliverables exceed the 128 MiB export limit. "
                "Download large products or media assets separately."
            )
        archive.writestr("manifest.json", manifest_bytes)

    result = buffer.getvalue()
    if len(result) > MAX_RUN_DELIVERABLE_ARCHIVE_BYTES:
        raise RunDeliverablesArchiveTooLarge(
            "The compressed run archive exceeds the 128 MiB download limit."
        )
    return result


@router.get("/api/v1/runs/{run_id}/deliverables/archive")
async def download_run_deliverables_archive(
    run_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Download the request, result, execution evidence, and run-linked outputs."""
    run = await session.scalar(
        select(RunRecord)
        .options(selectinload(RunRecord.steps))
        .where(RunRecord.id == run_id)
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found.")

    products = list((await session.scalars(
        select(WorkspaceProduct)
        .where(WorkspaceProduct.run_id == run_id)
        .order_by(WorkspaceProduct.created_at, WorkspaceProduct.id)
    )).all())
    assets = list((await session.scalars(
        select(WorkspaceAsset)
        .where(WorkspaceAsset.run_id == run_id)
        .order_by(WorkspaceAsset.created_at, WorkspaceAsset.id)
    )).all())

    try:
        archive = build_run_deliverables_archive(run, products, assets)
    except RunDeliverablesArchiveTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    run_segment = _safe_archive_segment(run.id, "run")
    return StreamingResponse(
        BytesIO(archive),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="run-{run_segment}-deliverables.zip"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
