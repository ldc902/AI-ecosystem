"""Explicit, revision-pinned handoffs from private products to selected workflow agents."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Agent, WorkspaceProduct, WorkspaceRepository, WorkspaceRepositoryFile
from app.products import (
    MAX_PRODUCT_FILES,
    MAX_PRODUCT_FILE_BYTES,
    MAX_PRODUCT_TOTAL_BYTES,
    decode_binary_product_file,
    is_binary_product_file,
    validate_product_description,
    validate_product_files,
    validate_product_name,
)

HANDOFF_MANIFEST_PATH = "__handoff__/manifest.json"
HANDOFF_MANIFEST_SOURCE_TYPE = "agent-product-handoff-manifest"
HANDOFF_FILE_SOURCE_TYPE = "agent-product-handoff-snapshot"
HANDOFF_SCHEMA = "agent-product-handoff-v1"


def _canonical_product_revision(files: dict[str, str]) -> str:
    canonical = json.dumps(
        {str(path): str(content) for path, content in files.items()},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _explicit_owner_authorization(
    query: str,
    *,
    product: WorkspaceProduct,
    recipients: list[Agent],
) -> None:
    """Require the owner's original task to name the product and every recipient."""
    task = " ".join(str(query or "").split())
    if not task:
        raise ValueError("A product handoff requires an explicit owner instruction in this run.")
    if re.search(
        r"\b(?:do not|don't|never|must not|should not|without)\b"
        r"[\w\s,:;./-]{0,100}\b(?:share|hand[- ]?off|handoff|copy|publish|grant access)\b",
        task,
        re.IGNORECASE,
    ):
        raise ValueError("The owner's instruction does not authorize sharing this product.")
    if not re.search(
        r"\b(?:share|hand[- ]?off|handoff|copy)\b[\w\s,:;./-]{0,120}\b(?:with|to)\b"
        r"|\b(?:grant|give)\b[\w\s,:;./-]{0,60}\baccess\b[\w\s,:;./-]{0,60}\bto\b",
        task,
        re.IGNORECASE,
    ):
        raise ValueError("The owner's original task must explicitly request a product handoff to named agents.")

    folded = task.casefold()
    product_references = [str(product.id or "").strip(), str(product.name or "").strip()]
    if not any(value and value.casefold() in folded for value in product_references):
        raise ValueError("The owner's instruction must identify the exact private product by ID or name.")
    for recipient in recipients:
        recipient_references = [
            str(recipient.id or "").strip(),
            str(recipient.name or "").strip(),
        ]
        if not any(
            value and (len(value) >= 3 or value == recipient.id) and value.casefold() in folded
            for value in recipient_references
        ):
            raise ValueError(
                f"The owner's instruction must identify selected recipient {recipient.name!r} by name or ID."
            )


async def create_product_handoff_snapshot(
    session: AsyncSession,
    *,
    agent: Agent,
    product: WorkspaceProduct,
    recipient_agent_ids: list[str],
    current_workflow_agent_ids: set[str],
    saved_enabled_workflow_agent_ids: set[str],
    owner_authorization_query: str,
    repository_name: str | None = None,
) -> dict:
    """Copy one agent-owned product revision into a read-only subset group repository."""
    product_id = str(getattr(product, "id", "") or "").strip()
    if not product_id:
        raise ValueError("Provide a saved private product to hand off.")
    product = await session.scalar(
        select(WorkspaceProduct)
        .where(WorkspaceProduct.id == product_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if product is None or product.created_by_agent_id != agent.id:
        raise ValueError("Agents may hand off only products in their own private warehouse.")

    raw_recipient_ids = recipient_agent_ids
    if not isinstance(raw_recipient_ids, list):
        raise ValueError("Provide an explicit list of selected recipient agent IDs.")
    recipient_ids = [str(value or "").strip() for value in raw_recipient_ids]
    if (
        not 1 <= len(recipient_ids) <= 10
        or any(not value or len(value) > 36 for value in recipient_ids)
        or len(recipient_ids) != len(set(recipient_ids))
        or agent.id in recipient_ids
    ):
        raise ValueError("Choose between one and ten distinct recipient agents, excluding the source agent.")

    current_ids = {str(value) for value in current_workflow_agent_ids}
    enabled_ids = {str(value) for value in saved_enabled_workflow_agent_ids}
    selected_ids = set(recipient_ids)
    if (
        agent.id not in current_ids
        or agent.id not in enabled_ids
        or not selected_ids.issubset(current_ids)
        or not selected_ids.issubset(enabled_ids)
    ):
        raise ValueError("Every handoff recipient must be enabled in both the saved workflow and this active run.")

    recipient_rows = list((await session.scalars(
        select(Agent).where(Agent.id.in_(recipient_ids)).order_by(Agent.id.asc())
    )).all())
    recipients_by_id = {item.id: item for item in recipient_rows}
    if set(recipients_by_id) != selected_ids or any(not item.enabled for item in recipient_rows):
        raise ValueError("A selected handoff recipient does not exist or is disabled.")
    recipients = [recipients_by_id[item] for item in recipient_ids]
    _explicit_owner_authorization(
        owner_authorization_query,
        product=product,
        recipients=recipients,
    )

    product_files = validate_product_files(
        product.files or {},
        enforce_file_count_limit=False,
        allow_empty=True,
    )
    if not product_files:
        raise ValueError("The private product has no files to hand off.")
    if HANDOFF_MANIFEST_PATH in product_files:
        raise ValueError("The private product uses a reserved path required for handoff provenance.")
    if len(product_files) + 1 > MAX_PRODUCT_FILES:
        raise ValueError(f"A handoff snapshot can contain at most {MAX_PRODUCT_FILES - 1} product files plus its manifest.")

    revision_sha256 = _canonical_product_revision(product_files)
    snapshot_files: list[tuple[str, bytes, str]] = []
    file_entries: list[dict] = []
    total_bytes = 0
    for path, content in sorted(product_files.items()):
        data = (
            decode_binary_product_file(content, path=path)
            if is_binary_product_file(content)
            else content.encode("utf-8")
        )
        if len(data) > MAX_PRODUCT_FILE_BYTES:
            raise ValueError(f"Product file {path!r} exceeds the handoff file-size limit.")
        total_bytes += len(data)
        mime_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        snapshot_files.append((path, data, mime_type))
        file_entries.append({
            "path": path,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "mime_type": mime_type,
        })

    snapshot_sha256 = hashlib.sha256(
        json.dumps(
            {item["path"]: item["sha256"] for item in file_entries},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    member_ids = [agent.id, *recipient_ids]
    handoff_key = hashlib.sha256(
        json.dumps(
            {
                "owner_agent_id": agent.id,
                "private_product_id": product.id,
                "revision_sha256": revision_sha256,
                "recipient_agent_ids": sorted(recipient_ids),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    # A retry in a later run reuses the same immutable copy for the same
    # product revision and exact recipient set, without exposing the private ID.
    prior_manifests = list((await session.scalars(
        select(WorkspaceRepositoryFile)
        .where(
            WorkspaceRepositoryFile.agent_id == agent.id,
            WorkspaceRepositoryFile.path == HANDOFF_MANIFEST_PATH,
            WorkspaceRepositoryFile.source_type == HANDOFF_MANIFEST_SOURCE_TYPE,
        )
        .order_by(WorkspaceRepositoryFile.created_at.desc())
        .limit(500)
    )).all())
    for prior in prior_manifests:
        try:
            prior_manifest = json.loads(bytes(prior.data or b"").decode("utf-8"))
        except (UnicodeDecodeError, TypeError, ValueError, json.JSONDecodeError):
            continue
        if prior_manifest.get("handoff_key") != handoff_key:
            continue
        prior_repository = await session.get(WorkspaceRepository, prior.repository_id)
        if (
            prior_repository is not None
            and prior_repository.scope == "group"
            and set(prior_repository.agent_ids or []) == set(member_ids)
        ):
            return {
                "status": "already_shared",
                "repository_id": prior_repository.id,
                "repository_name": prior_repository.name,
                "recipient_agent_ids": recipient_ids,
                "artifact_revision_sha256": revision_sha256,
                "snapshot_sha256": prior_manifest.get("snapshot_sha256"),
                "file_count": len(product_files),
                "read_only_snapshot": True,
                "idempotent_reuse": True,
            }

    manifest = {
        "schema": HANDOFF_SCHEMA,
        "fingerprint_algorithm": "sha256-canonical-json-v1",
        "artifact_revision_sha256": revision_sha256,
        "snapshot_sha256": snapshot_sha256,
        "file_count": len(product_files),
        "files": file_entries,
        "source_product_name": str(product.name or "")[:160],
        "source_agent_name": str(agent.name or "")[:120],
        "recipient_agent_names": [str(item.name or "")[:120] for item in recipients],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "handoff_key": handoff_key,
        "read_only": True,
    }
    manifest_content = json.dumps(
        manifest,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    manifest_data = manifest_content.encode("utf-8")
    if len(manifest_data) > MAX_PRODUCT_FILE_BYTES:
        raise ValueError("The generated handoff manifest exceeds the per-file limit.")
    total_bytes += len(manifest_data)
    if total_bytes > MAX_PRODUCT_TOTAL_BYTES:
        raise ValueError("The complete handoff snapshot exceeds the repository storage limit.")

    chosen_name = str(repository_name or f"{str(product.name or 'Product')[:150].rstrip()} handoff").strip()
    name = validate_product_name(chosen_name)
    description = validate_product_description(
        f"Read-only product handoff snapshot at revision {revision_sha256[:16]}. "
        f"Source agent: {agent.name}. Selected recipients: {', '.join(item.name for item in recipients)}."
    )
    repository = WorkspaceRepository(
        id=str(uuid4()),
        name=name,
        description=description,
        scope="group",
        agent_ids=member_ids,
    )
    session.add(repository)
    await session.flush()

    now = datetime.now(timezone.utc)
    for path, data, mime_type in snapshot_files:
        session.add(WorkspaceRepositoryFile(
            id=str(uuid4()),
            repository_id=repository.id,
            path=path,
            mime_type=mime_type,
            data=data,
            size_bytes=len(data),
            version_number=1,
            source_type=HANDOFF_FILE_SOURCE_TYPE,
            uploader_name=agent.name,
            agent_id=agent.id,
            agent_name=agent.name,
            created_at=now,
            updated_at=now,
        ))
    session.add(WorkspaceRepositoryFile(
        id=str(uuid4()),
        repository_id=repository.id,
        path=HANDOFF_MANIFEST_PATH,
        mime_type="application/json",
        data=manifest_data,
        size_bytes=len(manifest_data),
        version_number=1,
        source_type=HANDOFF_MANIFEST_SOURCE_TYPE,
        uploader_name=agent.name,
        agent_id=agent.id,
        agent_name=agent.name,
        created_at=now,
        updated_at=now,
    ))
    await session.flush()
    return {
        "status": "shared",
        "repository_id": repository.id,
        "repository_name": repository.name,
        "recipient_agent_ids": recipient_ids,
        "artifact_revision_sha256": revision_sha256,
        "snapshot_sha256": snapshot_sha256,
        "file_count": len(product_files),
        "read_only_snapshot": True,
        "idempotent_reuse": False,
        "message": (
            "A separate revision-pinned copy was created for the selected agents. "
            "The source product remains in the source agent's private warehouse. "
            "Recipients can read the shared snapshot and create their own private derivative; "
            "the shared snapshot itself cannot be edited."
        ),
    }


async def revoke_product_handoff_recipient(
    session: AsyncSession,
    *,
    actor: Agent,
    repository_id: str,
    recipient_agent_id: str,
    current_workflow_agent_ids: set[str],
    saved_enabled_workflow_agent_ids: set[str],
    owner_authorization_query: str,
) -> dict:
    """Revoke one recipient from a handoff, only when its source agent explicitly asks."""
    actor_id = str(getattr(actor, "id", "") or "").strip()
    repository_key = str(repository_id or "").strip()
    recipient_id = str(recipient_agent_id or "").strip()
    current_ids = {str(value) for value in current_workflow_agent_ids}
    enabled_ids = {str(value) for value in saved_enabled_workflow_agent_ids}
    if not actor_id or actor_id not in current_ids or actor_id not in enabled_ids:
        raise ValueError("Only an enabled source agent participating in the saved workflow may revoke a handoff recipient.")
    if not repository_key or len(repository_key) > 36:
        raise ValueError("Provide the exact handoff repository ID.")
    if not recipient_id or len(recipient_id) > 36 or recipient_id == actor_id:
        raise ValueError("Provide one recipient agent ID other than the source agent.")

    # Keep the same workflow -> repository lock order used by shared reads.
    repository = await session.scalar(
        select(WorkspaceRepository)
        .where(WorkspaceRepository.id == repository_key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if repository is None or repository.scope != "group":
        raise ValueError("The requested handoff repository does not exist or is not a group repository.")
    manifest_row = await session.scalar(
        select(WorkspaceRepositoryFile)
        .where(
            WorkspaceRepositoryFile.repository_id == repository.id,
            WorkspaceRepositoryFile.path == HANDOFF_MANIFEST_PATH,
            WorkspaceRepositoryFile.source_type == HANDOFF_MANIFEST_SOURCE_TYPE,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if manifest_row is None:
        raise ValueError("Recipient revocation is supported only for revision-pinned product handoff snapshots.")
    try:
        manifest = json.loads(bytes(manifest_row.data or b"").decode("utf-8"))
    except (UnicodeDecodeError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("The handoff provenance manifest is invalid; membership was not changed.") from exc
    if manifest.get("schema") != HANDOFF_SCHEMA or manifest.get("read_only") is not True:
        raise ValueError("The repository does not contain a valid immutable product handoff manifest.")

    source_agent_id = str(manifest_row.agent_id or "").strip()
    member_ids = [str(value) for value in (repository.agent_ids or [])]
    if source_agent_id != actor_id or actor_id not in member_ids:
        raise ValueError("Only the agent that created this handoff may revoke its recipients.")

    recipient = await session.get(Agent, recipient_id)
    if recipient is None:
        raise ValueError("The selected recipient agent does not exist.")
    task = " ".join(str(owner_authorization_query or "").split())
    if not task or re.search(
        r"\\b(?:do not|don't|never|must not|should not|without)\\b"
        r"[\\w\\s,:;./'’()-]{0,100}\\b(?:revoke|remove|withdraw)\\b",
        task,
        re.IGNORECASE,
    ):
        raise ValueError("The source agent's task does not authorize revoking handoff access.")
    if not re.search(
        r"\\b(?:revoke|remove|withdraw)\\b[\\w\\s,:;./'’()-]{0,140}\\b(?:access|membership|recipient)\\b"
        r"|\\b(?:access|membership|recipient)\\b[\\w\\s,:;./'’()-]{0,140}\\b(?:revoke|remove|withdraw)\\b",
        task,
        re.IGNORECASE,
    ):
        raise ValueError("The source agent's original task must explicitly request revoking a recipient's access.")
    folded = task.casefold()
    if not any(
        value and value.casefold() in folded
        for value in (repository.id, repository.name)
    ):
        raise ValueError("The source agent's task must identify the exact handoff repository by ID or name.")
    recipient_refs = [recipient.id, recipient.name]
    if not any(
        value and (len(value) >= 3 or value == recipient.id) and value.casefold() in folded
        for value in recipient_refs
    ):
        raise ValueError("The source agent's task must identify the exact recipient by name or ID.")

    if recipient_id not in member_ids:
        return {
            "status": "already_revoked",
            "repository_id": repository.id,
            "repository_name": repository.name,
            "recipient_agent_id": recipient_id,
            "read_only_snapshot": True,
            "membership_changed": False,
        }

    repository.agent_ids = [value for value in member_ids if value != recipient_id]
    repository.updated_at = datetime.now(timezone.utc)
    await session.flush()
    return {
        "status": "revoked",
        "repository_id": repository.id,
        "repository_name": repository.name,
        "recipient_agent_id": recipient_id,
        "remaining_member_agent_ids": list(repository.agent_ids),
        "read_only_snapshot": True,
        "membership_changed": True,
        "message": (
            f"Access for {recipient.name} was revoked from this handoff snapshot. "
            "The snapshot and the source agent's private product were not modified."
        ),
    }


async def is_product_handoff_snapshot(
    session: AsyncSession,
    *,
    repository_id: str,
) -> bool:
    """Detect the reserved provenance marker that makes a handoff repository immutable."""
    manifest = await session.scalar(
        select(WorkspaceRepositoryFile.id).where(
            WorkspaceRepositoryFile.repository_id == repository_id,
            WorkspaceRepositoryFile.path == HANDOFF_MANIFEST_PATH,
            WorkspaceRepositoryFile.source_type == HANDOFF_MANIFEST_SOURCE_TYPE,
        )
    )
    return manifest is not None
