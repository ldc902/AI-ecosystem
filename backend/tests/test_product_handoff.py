import asyncio
import hashlib
import json

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import (
    Agent,
    Base,
    WorkflowDiagram,
    WorkspaceProduct,
    WorkspaceRepository,
    WorkspaceRepositoryFile,
)
from app.product_handoff import (
    HANDOFF_MANIFEST_PATH,
    HANDOFF_MANIFEST_SOURCE_TYPE,
    create_product_handoff_snapshot,
    is_product_handoff_snapshot,
)
from app.orchestrator import _authorize_shared_repository_for_agent
from app.schemas import WorkspaceRepositoryFilesUpload


def _agent(agent_id: str, name: str) -> Agent:
    return Agent(
        id=agent_id,
        name=name,
        query="Work independently on assigned product tasks.",
        model="openai/gpt-4o-mini",
        system_prompt="You are a reliable, versatile workflow agent.",
        web_research_enabled=False,
        max_research_searches=1,
        research_instructions="",
        enabled=True,
    )


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _handoff_args(owner, product, recipient, outsider, query):
    return {
        "agent": owner,
        "product": product,
        "recipient_agent_ids": [recipient.id],
        "current_workflow_agent_ids": {owner.id, recipient.id, outsider.id},
        "saved_enabled_workflow_agent_ids": {owner.id, recipient.id, outsider.id},
        "owner_authorization_query": query,
    }


def test_product_handoff_creates_a_revision_pinned_subset_snapshot_and_keeps_source_private():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("handoff-owner", "Agent Alpha")
        recipient = _agent("handoff-recipient", "Agent Beta")
        outsider = _agent("handoff-outsider", "Agent Gamma")
        original_files = {
            "README.md": "# Market Research Kit\nPrivate source version one.\n",
            "src/app.js": "export const version = 'one';\n",
        }
        product = WorkspaceProduct(
            id="private-market-research-kit",
            name="Market Research Kit",
            description="The source remains private to Agent Alpha.",
            files=dict(original_files),
            created_by_agent_id=owner.id,
            created_by_agent_name=owner.name,
        )
        query = (
            "Build the Market Research Kit and explicitly share a read-only snapshot "
            "with Agent Beta only."
        )

        async with sessions() as session:
            session.add_all([
                owner,
                recipient,
                outsider,
                product,
                WorkflowDiagram(
                    id="workspace",
                    node_ids=[owner.id, recipient.id, outsider.id],
                ),
            ])
            await session.commit()

            result = await create_product_handoff_snapshot(
                session,
                **_handoff_args(owner, product, recipient, outsider, query),
            )
            assert result["status"] == "shared"
            assert result["read_only_snapshot"] is True
            assert result["idempotent_reuse"] is False
            assert result["recipient_agent_ids"] == [recipient.id]

            repository = await session.get(WorkspaceRepository, result["repository_id"])
            assert repository is not None
            assert repository.scope == "group"
            assert repository.agent_ids == [owner.id, recipient.id]
            assert outsider.id not in repository.agent_ids
            assert await is_product_handoff_snapshot(
                session, repository_id=repository.id
            )

            rows = list((await session.scalars(
                select(WorkspaceRepositoryFile)
                .where(WorkspaceRepositoryFile.repository_id == repository.id)
                .order_by(WorkspaceRepositoryFile.path.asc())
            )).all())
            by_path = {item.path: item for item in rows}
            assert set(by_path) == {
                "README.md",
                "src/app.js",
                HANDOFF_MANIFEST_PATH,
            }
            assert by_path["README.md"].data.decode("utf-8") == original_files["README.md"]
            assert by_path["src/app.js"].data.decode("utf-8") == original_files["src/app.js"]

            manifest_row = by_path[HANDOFF_MANIFEST_PATH]
            assert manifest_row.source_type == HANDOFF_MANIFEST_SOURCE_TYPE
            manifest = json.loads(manifest_row.data.decode("utf-8"))
            assert manifest["schema"] == "agent-product-handoff-v1"
            assert manifest["read_only"] is True
            assert manifest["source_product_name"] == product.name
            assert manifest["artifact_revision_sha256"] == hashlib.sha256(
                json.dumps(
                    original_files,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
            ).hexdigest()
            assert manifest["file_count"] == 2
            for entry in manifest["files"]:
                assert entry["sha256"] == hashlib.sha256(
                    by_path[entry["path"]].data
                ).hexdigest()
            assert product.files == original_files
            assert "private_product_id" not in manifest

            # The intended successor can use the shared repository ACL.
            authorized = await _authorize_shared_repository_for_agent(
                session,
                repository_id=repository.id,
                agent_id=recipient.id,
                current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
            )
            assert authorized.id == repository.id

            # An active workflow participant who was not selected still cannot access it.
            with pytest.raises(ValueError, match="not a member"):
                await _authorize_shared_repository_for_agent(
                    session,
                    repository_id=repository.id,
                    agent_id=outsider.id,
                    current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                )

            # A repeated handoff of the same exact revision to the same recipients
            # reuses the existing copy rather than creating a mutable duplicate.
            repeated = await create_product_handoff_snapshot(
                session,
                **_handoff_args(owner, product, recipient, outsider, query),
            )
            assert repeated["status"] == "already_shared"
            assert repeated["repository_id"] == repository.id
            assert repeated["idempotent_reuse"] is True

            # Workspace upload routes cannot mutate the pinned snapshot either.
            with pytest.raises(main.HTTPException) as blocked:
                await main.upload_shared_group_repository_files(
                    repository.id,
                    WorkspaceRepositoryFilesUpload(
                        files={"README.md": "# Attempted overwrite\n"}
                    ),
                    session,
                )
            assert blocked.value.status_code == 409
            assert by_path["README.md"].data.decode("utf-8") == original_files["README.md"]

            # Editing the original creates a new immutable snapshot; the first
            # handoff remains pinned to its exact original bytes and digest.
            revised_files = {
                **original_files,
                "src/app.js": "export const version = 'two';\\n",
            }
            product.files = revised_files
            await session.flush()
            revised = await create_product_handoff_snapshot(
                session,
                **_handoff_args(owner, product, recipient, outsider, query),
            )
            assert revised["status"] == "shared"
            assert revised["repository_id"] != repository.id
            assert revised["artifact_revision_sha256"] != result["artifact_revision_sha256"]

            old_source_file = await session.scalar(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository.id,
                    WorkspaceRepositoryFile.path == "src/app.js",
                )
            )
            new_source_file = await session.scalar(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == revised["repository_id"],
                    WorkspaceRepositoryFile.path == "src/app.js",
                )
            )
            assert old_source_file.data.decode("utf-8") == original_files["src/app.js"]
            assert new_source_file.data.decode("utf-8") == revised_files["src/app.js"]

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "query",
    [
        "Build the Market Research Kit for Agent Beta.",
        "Do not share the Market Research Kit with Agent Beta.",
        "Share the Market Research Kit with Agent Gamma.",
        "Share another product with Agent Beta.",
    ],
)
def test_product_handoff_requires_original_owner_intent_exact_product_and_named_recipient(query):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("auth-owner", "Agent Alpha")
        recipient = _agent("auth-recipient", "Agent Beta")
        outsider = _agent("auth-outsider", "Agent Gamma")
        product = WorkspaceProduct(
            id="auth-private-product",
            name="Market Research Kit",
            description="A private test product.",
            files={"README.md": "# Private product\n"},
            created_by_agent_id=owner.id,
            created_by_agent_name=owner.name,
        )

        async with sessions() as session:
            session.add_all([owner, recipient, outsider, product])
            await session.commit()
            with pytest.raises(ValueError, match="owner|instruction|authorize|identify"):
                await create_product_handoff_snapshot(
                    session,
                    **_handoff_args(owner, product, recipient, outsider, query),
                )
            repositories = list((await session.scalars(
                select(WorkspaceRepository).where(WorkspaceRepository.scope == "group")
            )).all())
            assert repositories == []

        await engine.dispose()

    asyncio.run(scenario())


def test_product_handoff_rejects_cross_agent_source_and_recipients_outside_active_workflow():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("scope-owner", "Agent Alpha")
        recipient = _agent("scope-recipient", "Agent Beta")
        outsider = _agent("scope-outsider", "Agent Gamma")
        product = WorkspaceProduct(
            id="scope-private-product",
            name="Market Research Kit",
            description="Owned by another agent.",
            files={"README.md": "# Private product\n"},
            created_by_agent_id=outsider.id,
            created_by_agent_name=outsider.name,
        )
        query = "Share the Market Research Kit with Agent Beta."

        async with sessions() as session:
            session.add_all([owner, recipient, outsider, product])
            await session.commit()

            with pytest.raises(ValueError, match="own private warehouse"):
                await create_product_handoff_snapshot(
                    session,
                    **_handoff_args(owner, product, recipient, outsider, query),
                )

            product.created_by_agent_id = owner.id
            await session.flush()
            with pytest.raises(ValueError, match="active run"):
                await create_product_handoff_snapshot(
                    session,
                    agent=owner,
                    product=product,
                    recipient_agent_ids=[outsider.id],
                    current_workflow_agent_ids={owner.id, recipient.id},
                    saved_enabled_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                    owner_authorization_query=(
                        "Share the Market Research Kit with Agent Gamma."
                    ),
                )
            assert list((await session.scalars(
                select(WorkspaceRepository).where(WorkspaceRepository.scope == "group")
            )).all()) == []

        await engine.dispose()

    asyncio.run(scenario())
