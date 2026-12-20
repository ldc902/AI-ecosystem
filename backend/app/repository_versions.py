"""Bounded immutable file history for workspace and group-shared repositories."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    WorkspaceRepository,
    WorkspaceRepositoryFile,
    WorkspaceRepositoryFileVersion,
)
from app.products import MAX_PRODUCT_TOTAL_BYTES, validate_product_files


MAX_REPOSITORY_HISTORY_VERSIONS = 500
MAX_REPOSITORY_HISTORY_BYTES = MAX_PRODUCT_TOTAL_BYTES * 5
MAX_FILE_HISTORY_PAGE_SIZE = 50


def _safe_repository_path(path: object) -> str:
    candidate = str(path or "").strip()
    try:
        return next(iter(validate_product_files({candidate: ""})))
    except (ValueError, StopIteration) as exc:
        raise ValueError("Provide a safe relative POSIX path inside the shared repository.") from exc


async def next_repository_file_version(
    session: AsyncSession, *, repository_id: str, path: str
) -> int:
    safe_path = _safe_repository_path(path)
    # New live-file rows are sometimes pending in the session when callers
    # assign their first version. Do not autoflush them before required fields
    # (notably data) have been populated.
    with session.no_autoflush:
        latest = await session.scalar(
            select(func.max(WorkspaceRepositoryFileVersion.version_number)).where(
                WorkspaceRepositoryFileVersion.repository_id == repository_id,
                WorkspaceRepositoryFileVersion.path == safe_path,
            )
        )
    return int(latest or 0) + 1


async def archive_and_advance_repository_file(
    session: AsyncSession, file_item: WorkspaceRepositoryFile
) -> WorkspaceRepositoryFileVersion:
    """Archive the current bytes and metadata, then advance the live version."""
    snapshot = WorkspaceRepositoryFileVersion(
        id=str(uuid4()),
        repository_id=file_item.repository_id,
        path=file_item.path,
        version_number=max(1, int(file_item.version_number or 1)),
        mime_type=file_item.mime_type or "application/octet-stream",
        data=bytes(file_item.data or b""),
        size_bytes=len(file_item.data or b""),
        source_type=file_item.source_type or "upload",
        source_url=file_item.source_url,
        uploader_name=file_item.uploader_name or "Workspace user",
        agent_id=file_item.agent_id,
        agent_name=file_item.agent_name,
        created_at=datetime.now(timezone.utc),
    )
    session.add(snapshot)
    await session.flush()

    # Retention is bounded per repository by both count and raw bytes. Keep the
    # newest snapshots; deleting a repository cascades to its full history.
    retained = 0
    retained_bytes = 0
    versions = list((await session.scalars(
        select(WorkspaceRepositoryFileVersion)
        .where(WorkspaceRepositoryFileVersion.repository_id == file_item.repository_id)
        .order_by(
            WorkspaceRepositoryFileVersion.created_at.desc(),
            WorkspaceRepositoryFileVersion.version_number.desc(),
            WorkspaceRepositoryFileVersion.id.desc(),
        )
    )).all())
    for version in versions:
        item_size = max(0, int(version.size_bytes or 0))
        if (
            retained >= MAX_REPOSITORY_HISTORY_VERSIONS
            or retained_bytes + item_size > MAX_REPOSITORY_HISTORY_BYTES
        ):
            await session.delete(version)
            continue
        retained += 1
        retained_bytes += item_size

    file_item.version_number = max(1, int(file_item.version_number or 1)) + 1
    return snapshot


async def list_repository_file_versions(
    session: AsyncSession,
    *,
    repository_id: str,
    path: str,
    limit: int = 20,
) -> dict:
    safe_path = _safe_repository_path(path)
    if type(limit) is not int or not 1 <= limit <= MAX_FILE_HISTORY_PAGE_SIZE:
        raise ValueError(
            f"Version history limit must be an integer from 1 to {MAX_FILE_HISTORY_PAGE_SIZE}."
        )

    current = await session.scalar(
        select(WorkspaceRepositoryFile).where(
            WorkspaceRepositoryFile.repository_id == repository_id,
            WorkspaceRepositoryFile.path == safe_path,
        )
    )
    rows = list((await session.scalars(
        select(WorkspaceRepositoryFileVersion)
        .where(
            WorkspaceRepositoryFileVersion.repository_id == repository_id,
            WorkspaceRepositoryFileVersion.path == safe_path,
        )
        .order_by(
            WorkspaceRepositoryFileVersion.version_number.desc(),
            WorkspaceRepositoryFileVersion.created_at.desc(),
        )
        .limit(limit + 1)
    )).all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    current_info = None
    if current is not None:
        current_info = {
            "version_number": int(current.version_number or 1),
            "mime_type": current.mime_type,
            "size_bytes": int(current.size_bytes or 0),
            "source_type": current.source_type,
            "uploader_name": current.uploader_name,
            "agent_name": current.agent_name,
            "updated_at": current.updated_at.isoformat() if current.updated_at else None,
        }
    return {
        "status": "versions",
        "repository_id": repository_id,
        "path": safe_path,
        "current": current_info,
        "versions": [
            {
                "version_number": item.version_number,
                "mime_type": item.mime_type,
                "size_bytes": int(item.size_bytes or 0),
                "source_type": item.source_type,
                "uploader_name": item.uploader_name,
                "agent_name": item.agent_name,
                "archived_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in rows
        ],
        "has_more": has_more,
        "message": (
            "History lists archived versions only; read_file reads the current version. "
            "Retention is bounded, so older versions may be pruned."
        ),
    }


async def get_repository_file_version(
    session: AsyncSession,
    *,
    repository_id: str,
    path: str,
    version_number: int,
) -> WorkspaceRepositoryFileVersion | None:
    safe_path = _safe_repository_path(path)
    if type(version_number) is not int or version_number < 1:
        raise ValueError("Version number must be a positive integer.")
    return await session.scalar(
        select(WorkspaceRepositoryFileVersion).where(
            WorkspaceRepositoryFileVersion.repository_id == repository_id,
            WorkspaceRepositoryFileVersion.path == safe_path,
            WorkspaceRepositoryFileVersion.version_number == version_number,
        )
    )


async def restore_repository_file_version(
    session: AsyncSession,
    *,
    repository: WorkspaceRepository,
    path: str,
    version_number: int,
    agent_id: str,
    agent_name: str,
) -> WorkspaceRepositoryFile:
    """Restore an archived snapshot as a new live version without erasing history."""
    safe_path = _safe_repository_path(path)
    archived = await get_repository_file_version(
        session,
        repository_id=repository.id,
        path=safe_path,
        version_number=version_number,
    )
    if archived is None:
        raise ValueError("The requested archived repository file version was not found.")

    current = await session.scalar(
        select(WorkspaceRepositoryFile).where(
            WorkspaceRepositoryFile.repository_id == repository.id,
            WorkspaceRepositoryFile.path == safe_path,
        )
    )
    if current is None:
        next_number = await next_repository_file_version(
            session, repository_id=repository.id, path=safe_path
        )
        current = WorkspaceRepositoryFile(
            id=str(uuid4()),
            repository_id=repository.id,
            path=safe_path,
            created_at=datetime.now(timezone.utc),
        )
        session.add(current)
    else:
        await archive_and_advance_repository_file(session, current)
        next_number = int(current.version_number or 1)

    now = datetime.now(timezone.utc)
    current.version_number = next_number
    current.mime_type = archived.mime_type
    current.data = bytes(archived.data or b"")
    current.size_bytes = len(current.data)
    current.source_type = "agent-generated"
    current.source_url = archived.source_url
    current.uploader_name = str(agent_name or "Workflow agent")[:180]
    current.agent_id = agent_id
    current.agent_name = str(agent_name or "Workflow agent")[:120]
    current.updated_at = now
    repository.updated_at = now
    await session.flush()
    return current
