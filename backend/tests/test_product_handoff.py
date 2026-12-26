import asyncio
import hashlib
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import (
    Agent,
    AgentToolAction,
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
    revoke_product_handoff_recipient,
)
from app.orchestrator import (
    _authorize_shared_repository_for_agent,
    _current_saved_enabled_workflow_agent_ids,
    _list_shared_repositories_for_agent,
)
from app.products import MAX_PRODUCT_FILES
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

class _ProductHandoffOrchestratorLLM:
    def __init__(self, *, owner_id: str, product_id: str, recipient_id: str):
        self.owner_id = owner_id
        self.product_id = product_id
        self.recipient_id = recipient_id
        self.owner_tool_sent = False
        self.owner_result_verified = False
        self.tool_schemas = []

    @staticmethod
    def _tool_call(call_id: str, name: str, arguments: dict):
        encoded = json.dumps(arguments)
        return {
            "tool_calls": [{
                "id": call_id,
                "name": name,
                "arguments": encoded,
            }],
            "assistant_message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": encoded,
                    },
                }],
            },
        }

    async def complete_with_tools(self, **kwargs):
        agent = kwargs["agent"]
        tools = list(kwargs.get("tools") or [])
        self.tool_schemas.append({
            "agent_id": agent.id,
            "tools": tools,
        })
        if agent.id != self.owner_id:
            return {
                "tool_calls": [],
                "assistant_message": {
                    "role": "assistant",
                    "content": "No independent write was requested.",
                },
            }

        definition = next(
            item["function"]
            for item in tools
            if item["function"]["name"] == "workspace_group_repository_operation"
        )
        operation_schema = definition["parameters"]["properties"]["operation"]
        assert "handoff_product_snapshot" in operation_schema["enum"]
        assert "revoke_handoff_recipient" in operation_schema["enum"]
        assert "recipient_agent_ids" in definition["parameters"]["properties"]
        assert "recipient_agent_id" in definition["parameters"]["properties"]

        if not self.owner_tool_sent:
            self.owner_tool_sent = True
            return self._tool_call(
                "explicit-product-handoff",
                "workspace_group_repository_operation",
                {
                    "operation": "handoff_product_snapshot",
                    "product_id": self.product_id,
                    "recipient_agent_ids": [self.recipient_id],
                },
            )

        outputs = [
            json.loads(item["content"])
            for item in kwargs.get("tool_history", [])
            if item.get("role") == "tool"
        ]
        handoffs = [
            item for item in outputs
            if item.get("status") in {"shared", "already_shared"}
        ]
        assert len(handoffs) == 1
        self.owner_result_verified = True
        return {
            "tool_calls": [],
            "assistant_message": {
                "role": "assistant",
                "content": "The exact product snapshot was shared with the named successor.",
            },
        }



class _RecipientHandoffContinuationLLM:
    def __init__(self, *, recipient_id: str, repository_id: str):
        self.recipient_id = recipient_id
        self.repository_id = repository_id
        self.read_verified = False
        self.derivative_verified = False
        self.turn = 0

    @staticmethod
    def tool_call(call_id: str, name: str, arguments: dict):
        encoded = json.dumps(arguments)
        return {
            "tool_calls": [{"id": call_id, "name": name, "arguments": encoded}],
            "assistant_message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": encoded},
                }],
            },
        }

    async def complete_with_tools(self, **kwargs):
        assert kwargs["agent"].id == self.recipient_id
        self.turn += 1
        context = kwargs.get("context") or []
        shared_context = "\n".join(
            str(value)
            for name, value in context
            if name == "Shared workflow repositories"
        )
        assert self.repository_id in shared_context
        tools = {
            item["function"]["name"]
            for item in kwargs.get("tools") or []
        }
        assert "workspace_group_repository_operation" in tools
        assert "create_or_update_workspace_product" in tools
        tool_outputs = [
            json.loads(item["content"])
            for item in kwargs.get("tool_history", [])
            if item.get("role") == "tool"
        ]

        if self.turn == 1:
            return self.tool_call(
                "recipient-read-pinned-handoff",
                "workspace_group_repository_operation",
                {
                    "operation": "read_file",
                    "repository_id": self.repository_id,
                    "path": "src/app.js",
                    "offset": 0,
                    "max_bytes": 12000,
                },
            )

        if self.turn == 2:
            reads = [
                item for item in tool_outputs
                if item.get("status") == "read"
                and item.get("path") == "src/app.js"
            ]
            assert len(reads) == 1
            assert reads[0]["source_type"] == "agent-product-handoff-snapshot"
            assert reads[0]["complete"] is True
            self.read_verified = True
            return self.tool_call(
                "recipient-create-private-derivative",
                "create_or_update_workspace_product",
                {
                    "name": "Agent Beta - Independent Market Research Derivative",
                    "description": "A separate private product derived from the explicitly shared handoff snapshot.",
                    "files": {
                        "src/app.js": reads[0]["content"],
                        "HANDOFF.md": (
                            "This derivative was created by the recipient agent from "
                            "an immutable shared handoff snapshot. It is independent "
                            "of the source owner's private product and the shared snapshot."
                        ),
                    },
                },
            )

        products = [
            item for item in tool_outputs
            if item.get("success") is True and item.get("product_id")
        ]
        assert len(products) == 1
        self.derivative_verified = True
        return {
            "tool_calls": [],
            "assistant_message": {
                "role": "assistant",
                "content": "I read the shared revision-pinned source and saved a separate private derivative in my own warehouse.",
            },
        }


def test_product_handoff_runs_through_orchestrator_and_records_agent_audit():
    from app.orchestrator import AgentOrchestrator
    from app.schemas import RunCreate

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("orchestrator-owner", "Agent Alpha")
        recipient = _agent("orchestrator-recipient", "Agent Beta")
        product = WorkspaceProduct(
            id="orchestrator-private-product",
            name="Market Research Kit",
            description="A private product to hand off through the workflow tool.",
            files={
                "README.md": "# Market Research Kit\\n",
                "src/app.js": "export const handoffReady = true;\\n",
            },
            created_by_agent_id=owner.id,
            created_by_agent_name=owner.name,
        )
        query = "Share the Market Research Kit with Agent Beta."
        llm = _ProductHandoffOrchestratorLLM(
            owner_id=owner.id,
            product_id=product.id,
            recipient_id=recipient.id,
        )

        async with sessions() as session:
            session.add_all([
                owner,
                recipient,
                product,
                WorkflowDiagram(
                    id="workspace",
                    node_ids=[owner.id, recipient.id],
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=[owner.id, recipient.id],
                    agent_queries={
                        owner.id: query,
                        recipient.id: "Inspect the available work and continue independently.",
                    },
                    connections=[],
                    session_id="product-handoff-orchestration",
                    operating_mode="unsupervised",
                    allow_auto_spawn=False,
                ),
            )
            assert run.status == "completed", run.result
            assert llm.owner_result_verified is True
            assert any(
                item["agent_id"] == owner.id
                for item in llm.tool_schemas
            )
            assert any(
                item["agent_id"] == recipient.id
                for item in llm.tool_schemas
            )

            repositories = list((await session.scalars(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.scope == "group"
                )
            )).all())
            assert len(repositories) == 1
            repository = repositories[0]
            assert repository.agent_ids == [owner.id, recipient.id]

            audit = list((await session.scalars(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.agent_id == owner.id,
                    AgentToolAction.tool_name == "workspace_group_repository_operation",
                    AgentToolAction.operation_id == "handoff_product_snapshot",
                )
            )).all())
            assert len(audit) == 1
            assert audit[0].status == "executed"
            audit_arguments = audit[0].arguments
            assert audit_arguments["product_id"] == product.id
            assert audit_arguments["recipient_agent_ids"] == [recipient.id]
            audit_result = json.loads(audit[0].result)
            assert audit_result["status"] == "shared"
            assert audit_result["repository_id"] == repository.id
            assert audit_result["read_only_snapshot"] is True

            # The source still belongs exclusively to the owner. The recipient
            # gets membership in the snapshot, not ownership of the original.
            saved_product = await session.get(WorkspaceProduct, product.id)
            assert saved_product.created_by_agent_id == owner.id
            assert saved_product.files["src/app.js"] == "export const handoffReady = true;\\n"

            # A later run containing only the selected successor can still
            # discover and read the snapshot from saved workflow membership.
            recipient_llm = _RecipientHandoffContinuationLLM(
                recipient_id=recipient.id,
                repository_id=repository.id,
            )
            recipient_query = (
                "Create a new private software product derivative from the shared "
                "Market Research Kit handoff. Read the shared source file, then save "
                "an independent product in your own private warehouse."
            )
            recipient_run = await AgentOrchestrator(recipient_llm).execute(
                session,
                RunCreate(
                    agent_ids=[recipient.id],
                    agent_queries={recipient.id: recipient_query},
                    connections=[],
                    session_id="product-handoff-recipient-continuation",
                    operating_mode="unsupervised",
                    allow_auto_spawn=False,
                ),
            )
            assert recipient_run.status == "completed", recipient_run.result
            assert recipient_llm.read_verified is True
            assert recipient_llm.derivative_verified is True

            derivative = await session.scalar(
                select(WorkspaceProduct).where(
                    WorkspaceProduct.created_by_agent_id == recipient.id,
                    WorkspaceProduct.run_id == recipient_run.id,
                )
            )
            assert derivative is not None
            assert derivative.id != product.id
            assert derivative.files["src/app.js"] == saved_product.files["src/app.js"]
            assert "immutable shared handoff snapshot" in derivative.files["HANDOFF.md"]
            assert derivative.created_by_agent_id == recipient.id

            # Recipient work cannot mutate either the original private source or
            # the published shared snapshot.
            await session.refresh(saved_product)
            assert saved_product.created_by_agent_id == owner.id
            shared_file = await session.scalar(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository.id,
                    WorkspaceRepositoryFile.path == "src/app.js",
                )
            )
            assert shared_file.data.decode("utf-8") == saved_product.files["src/app.js"]

        await engine.dispose()

    asyncio.run(scenario())

def test_handoff_call_replay_fingerprint_is_bound_to_prior_source_revision():
    from app.orchestrator import (
        _completed_tool_call_results,
        _tool_call_fingerprint,
    )

    tool_name = "workspace_group_repository_operation"
    arguments = {
        "operation": "handoff_product_snapshot",
        "product_id": "private-product",
        "recipient_agent_ids": ["successor-agent"],
    }
    first_revision = "a" * 64
    later_revision = "b" * 64
    history = [
        {
            "role": "assistant",
            "tool_calls": [{
                "id": "handoff-revision-one",
                "type": "function",
                "function": {
                    "name": tool_name,
                    "arguments": json.dumps(arguments),
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "handoff-revision-one",
            "content": json.dumps({
                "status": "shared",
                "artifact_revision_sha256": first_revision,
            }),
        },
    ]

    completed = _completed_tool_call_results(history)
    first_fingerprint = _tool_call_fingerprint(
        tool_name,
        {**arguments, "_artifact_revision_sha256": first_revision},
    )
    later_fingerprint = _tool_call_fingerprint(
        tool_name,
        {**arguments, "_artifact_revision_sha256": later_revision},
    )

    assert first_fingerprint in completed
    assert later_fingerprint not in completed


def test_product_handoff_recipient_revocation_is_owner_authorized_and_preserves_snapshot():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("revoke-owner", "Agent Alpha")
        recipient = _agent("revoke-recipient", "Agent Beta")
        outsider = _agent("revoke-outsider", "Agent Gamma")
        original_files = {"README.md": "# Shared handoff\\nExact immutable bytes.\\n"}
        product = WorkspaceProduct(
            id="revoke-private-product",
            name="Market Research Kit",
            description="Private source remains with its owner.",
            files=dict(original_files),
            created_by_agent_id=owner.id,
            created_by_agent_name=owner.name,
        )
        share_query = "Build the Market Research Kit and explicitly share a read-only snapshot with Agent Beta only."
        revoke_query = "Please revoke Agent Beta's access to the Market Research Kit handoff."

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

            created = await create_product_handoff_snapshot(
                session,
                **_handoff_args(owner, product, recipient, outsider, share_query),
            )
            repository_id = created["repository_id"]
            snapshot_file = await session.scalar(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository_id,
                    WorkspaceRepositoryFile.path == "README.md",
                )
            )
            original_snapshot_bytes = bytes(snapshot_file.data)

            # A request that only preserves access is not a revocation instruction.
            with pytest.raises(ValueError, match="explicitly request|authorize"):
                await revoke_product_handoff_recipient(
                    session,
                    actor=owner,
                    repository_id=repository_id,
                    recipient_agent_id=recipient.id,
                    current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                    saved_enabled_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                    owner_authorization_query=(
                        "Keep Agent Beta's access to the Market Research Kit handoff."
                    ),
                )
            assert (await session.get(WorkspaceRepository, repository_id)).agent_ids == [
                owner.id,
                recipient.id,
            ]

            # A selected recipient cannot revoke another member's access.
            with pytest.raises(ValueError, match="created this handoff"):
                await revoke_product_handoff_recipient(
                    session,
                    actor=recipient,
                    repository_id=repository_id,
                    recipient_agent_id=outsider.id,
                    current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                    saved_enabled_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                    owner_authorization_query=(
                        "Please revoke Agent Gamma's access to the Market Research Kit handoff."
                    ),
                )

            revoked = await revoke_product_handoff_recipient(
                session,
                actor=owner,
                repository_id=repository_id,
                recipient_agent_id=recipient.id,
                current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                saved_enabled_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                owner_authorization_query=revoke_query,
            )
            assert revoked["status"] == "revoked"
            assert revoked["membership_changed"] is True
            repository = await session.get(WorkspaceRepository, repository_id)
            assert repository.agent_ids == [owner.id]

            # Revocation is enforced by the same ACL used for reads, including
            # for a new run where the former recipient remains in the workflow.
            with pytest.raises(ValueError, match="not a member"):
                await _authorize_shared_repository_for_agent(
                    session,
                    repository_id=repository_id,
                    agent_id=recipient.id,
                    current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                )
            with pytest.raises(ValueError, match="not a member"):
                await _authorize_shared_repository_for_agent(
                    session,
                    repository_id=repository_id,
                    agent_id=outsider.id,
                    current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                )
            authorized_owner = await _authorize_shared_repository_for_agent(
                session,
                repository_id=repository_id,
                agent_id=owner.id,
                current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
            )
            assert authorized_owner.id == repository_id

            repeated = await revoke_product_handoff_recipient(
                session,
                actor=owner,
                repository_id=repository_id,
                recipient_agent_id=recipient.id,
                current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                saved_enabled_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                owner_authorization_query=revoke_query,
            )
            assert repeated["status"] == "already_revoked"
            assert repeated["membership_changed"] is False
            await session.refresh(snapshot_file)
            assert bytes(snapshot_file.data) == original_snapshot_bytes
            assert await is_product_handoff_snapshot(
                session, repository_id=repository_id
            )
            saved_product = await session.get(WorkspaceProduct, product.id)
            assert saved_product.files == original_files
            assert saved_product.created_by_agent_id == owner.id

        await engine.dispose()

    asyncio.run(scenario())




def test_handoff_accepts_maximum_manifest_bounded_file_count_and_rejects_one_more():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("handoff-bounds-owner", "Agent Alpha")
        recipient = _agent("handoff-bounds-recipient", "Agent Beta")
        outsider = _agent("handoff-bounds-outsider", "Agent Gamma")
        valid_files = {
            f"src/module_{index:03d}.txt": f"module-{index}-" + ("x" * 20_000)
            for index in range(MAX_PRODUCT_FILES - 1)
        }
        valid_product = WorkspaceProduct(
            id="handoff-max-file-count-product",
            name="Maximum File Count Kit",
            description="A valid handoff with the maximum source-file count.",
            files=valid_files,
            created_by_agent_id=owner.id,
            created_by_agent_name=owner.name,
        )
        invalid_files = {
            f"src/overflow_{index:03d}.txt": "x"
            for index in range(MAX_PRODUCT_FILES)
        }
        invalid_product = WorkspaceProduct(
            id="handoff-overflow-file-count-product",
            name="Overflow File Count Kit",
            description="This handoff cannot fit its required manifest.",
            files=invalid_files,
            created_by_agent_id=owner.id,
            created_by_agent_name=owner.name,
        )

        async with sessions() as session:
            session.add_all([
                owner, recipient, outsider, valid_product, invalid_product,
            ])
            await session.commit()

            valid_query = (
                "Share the Maximum File Count Kit with Agent Beta as a "
                "read-only product handoff."
            )
            result = await create_product_handoff_snapshot(
                session,
                **_handoff_args(owner, valid_product, recipient, outsider, valid_query),
            )
            assert result["status"] == "shared"
            assert result["file_count"] == MAX_PRODUCT_FILES - 1

            repository_files = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == result["repository_id"]
                )
            )).all())
            assert len(repository_files) == MAX_PRODUCT_FILES
            manifest_row = next(
                row for row in repository_files
                if row.path == HANDOFF_MANIFEST_PATH
            )
            manifest = json.loads(bytes(manifest_row.data).decode("utf-8"))
            assert manifest["file_count"] == MAX_PRODUCT_FILES - 1
            assert len(manifest["files"]) == MAX_PRODUCT_FILES - 1
            assert sum(int(row.size_bytes or 0) for row in repository_files) <= 3_000_000

            for entry in manifest["files"]:
                row = next(item for item in repository_files if item.path == entry["path"])
                assert row.size_bytes == entry["size_bytes"]
                assert hashlib.sha256(bytes(row.data)).hexdigest() == entry["sha256"]

            invalid_query = (
                "Share the Overflow File Count Kit with Agent Beta as a "
                "read-only product handoff."
            )
            with pytest.raises(ValueError, match="at most"):
                await create_product_handoff_snapshot(
                    session,
                    agent=owner,
                    product=invalid_product,
                    recipient_agent_ids=[recipient.id],
                    current_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                    saved_enabled_workflow_agent_ids={owner.id, recipient.id, outsider.id},
                    owner_authorization_query=invalid_query,
                )

            handoff_manifests = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.agent_id == owner.id,
                    WorkspaceRepositoryFile.path == HANDOFF_MANIFEST_PATH,
                    WorkspaceRepositoryFile.source_type == HANDOFF_MANIFEST_SOURCE_TYPE,
                )
            )).all())
            assert len(handoff_manifests) == 1

        await engine.dispose()

    asyncio.run(scenario())

def test_removed_workflow_member_cannot_resume_access_to_an_earlier_handoff():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("resume-membership-owner", "Agent Alpha")
        recipient = _agent("resume-membership-recipient", "Agent Beta")
        remaining = _agent("resume-membership-remaining", "Agent Gamma")
        product = WorkspaceProduct(
            id="resume-membership-product",
            name="Membership Recovery Kit",
            description="Private source used for resumed membership test.",
            files={"README.md": "# Membership recovery\n"},
            created_by_agent_id=owner.id,
            created_by_agent_name=owner.name,
        )
        query = (
            "Create the Membership Recovery Kit and share a read-only snapshot "
            "with Agent Beta and Agent Gamma."
        )

        async with sessions() as session:
            diagram = WorkflowDiagram(
                id="workspace",
                node_ids=[owner.id, recipient.id, remaining.id],
            )
            session.add_all([owner, recipient, remaining, product, diagram])
            await session.commit()

            handoff_args = _handoff_args(
                owner, product, recipient, remaining, query
            )
            handoff_args["recipient_agent_ids"] = [recipient.id, remaining.id]
            handoff = await create_product_handoff_snapshot(
                session,
                **handoff_args,
            )
            repository_id = handoff["repository_id"]
            assert repository_id

            # Simulate the owner editing the saved workflow while a paused run
            # still carries the old participant list in its checkpoint.
            diagram.node_ids = [owner.id, remaining.id]
            await session.flush()
            await session.commit()

        async with sessions() as session:
            # The resumed run's in-memory request still includes Agent Beta.
            stale_checkpoint_agent_ids = {
                owner.id,
                recipient.id,
                remaining.id,
            }
            saved_enabled_agent_ids = await _current_saved_enabled_workflow_agent_ids(session)
            assert recipient.id not in saved_enabled_agent_ids

            visible, more = await _list_shared_repositories_for_agent(
                session,
                agent_id=recipient.id,
                saved_workflow_agent_ids=saved_enabled_agent_ids,
                current_workflow_agent_ids=stale_checkpoint_agent_ids,
            )
            assert visible == []
            assert more is False

            with pytest.raises(ValueError, match="not a member"):
                await _authorize_shared_repository_for_agent(
                    session,
                    repository_id=repository_id,
                    agent_id=recipient.id,
                    current_workflow_agent_ids=stale_checkpoint_agent_ids,
                )

            # The source owner and still-selected member keep their access.
            assert (
                await _authorize_shared_repository_for_agent(
                    session,
                    repository_id=repository_id,
                    agent_id=owner.id,
                    current_workflow_agent_ids=stale_checkpoint_agent_ids,
                )
            ).id == repository_id
            assert (
                await _authorize_shared_repository_for_agent(
                    session,
                    repository_id=repository_id,
                    agent_id=remaining.id,
                    current_workflow_agent_ids=stale_checkpoint_agent_ids,
                )
            ).id == repository_id

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.skipif(
    not os.getenv("CI_POSTGRES_TEST_URL"),
    reason="Concurrent handoff serialization requires the CI PostgreSQL test database.",
)
def test_concurrent_identical_handoffs_publish_one_snapshot():
    async def scenario():
        engine = create_async_engine(
            os.environ["CI_POSTGRES_TEST_URL"],
            pool_size=5,
            max_overflow=0,
        )
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner_id = str(uuid4())
        recipient_id = str(uuid4())
        outsider_id = str(uuid4())
        product_id = str(uuid4())
        owner = _agent(owner_id, f"Concurrent Source {owner_id[:8]}")
        recipient = _agent(recipient_id, f"Concurrent Recipient {recipient_id[:8]}")
        outsider = _agent(outsider_id, f"Concurrent Other {outsider_id[:8]}")
        product = WorkspaceProduct(
            id=product_id,
            name=f"Concurrent Publication Kit {product_id[:8]}",
            description="One source revision shared concurrently.",
            files={
                "README.md": "# Concurrent publication\n",
                "src/app.py": "def ready():\n    return True\n",
            },
            created_by_agent_id=owner.id,
            created_by_agent_name=owner.name,
        )
        query = (
            f"Build the {product.name} and share a read-only "
            f"snapshot with {recipient.name} only."
        )
        async with sessions() as session:
            session.add_all([owner, recipient, outsider, product])
            await session.commit()

        arrivals = 0
        start_together = asyncio.Event()

        async def publish_once():
            nonlocal arrivals
            async with sessions() as session:
                async with session.begin():
                    arrivals += 1
                    if arrivals == 2:
                        start_together.set()
                    await start_together.wait()
                    return await create_product_handoff_snapshot(
                        session,
                        agent=owner,
                        product=product,
                        recipient_agent_ids=[recipient.id],
                        current_workflow_agent_ids={
                            owner.id, recipient.id, outsider.id,
                        },
                        saved_enabled_workflow_agent_ids={
                            owner.id, recipient.id, outsider.id,
                        },
                        owner_authorization_query=query,
                    )

        first, second = await asyncio.wait_for(
            asyncio.gather(publish_once(), publish_once()),
            timeout=45,
        )
        assert first["repository_id"] == second["repository_id"]
        assert {first["status"], second["status"]} == {
            "shared", "already_shared",
        }
        assert sorted([first["idempotent_reuse"], second["idempotent_reuse"]]) == [
            False, True,
        ]

        async with sessions() as session:
            manifest_rows = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.agent_id == owner.id,
                    WorkspaceRepositoryFile.path == HANDOFF_MANIFEST_PATH,
                    WorkspaceRepositoryFile.source_type == HANDOFF_MANIFEST_SOURCE_TYPE,
                )
            )).all())
            assert len(manifest_rows) == 1
            manifest_row = manifest_rows[0]
            saved_repository = await session.get(
                WorkspaceRepository, manifest_row.repository_id
            )
            manifest = json.loads(bytes(manifest_row.data).decode("utf-8"))
            assert saved_repository is not None
            assert saved_repository.id == first["repository_id"]
            assert set(saved_repository.agent_ids) == {owner.id, recipient.id}
            assert manifest["artifact_revision_sha256"] == first["artifact_revision_sha256"]
            assert manifest["snapshot_sha256"] == first["snapshot_sha256"]

        async with sessions() as session:
            await session.execute(
                delete(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == first["repository_id"]
                )
            )
            await session.execute(
                delete(WorkspaceRepository).where(
                    WorkspaceRepository.id == first["repository_id"]
                )
            )
            await session.execute(
                delete(WorkspaceProduct).where(WorkspaceProduct.id == product.id)
            )
            await session.execute(
                delete(Agent).where(Agent.id.in_([owner.id, recipient.id, outsider.id]))
            )
            await session.commit()
        await engine.dispose()

    asyncio.run(scenario())
