import asyncio
import base64
import json

import pytest

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import (
    Agent,
    Base,
    WorkflowDiagram,
    WorkspaceAsset,
    WorkspaceProduct,
    WorkspaceRepository,
    WorkspaceRepositoryFile,
    WorkspaceRepositoryFileVersion,
)
from app.orchestrator import AgentOrchestrator
from app.products import BINARY_PRODUCT_FILE_PREFIX
from app.schemas import RunCreate


class GroupRepositoryToolLLM:
    """Return a controlled sequence of group-repository tool calls per agent."""

    def __init__(self, calls_by_agent):
        self.calls_by_agent = calls_by_agent
        self.dispatched_agents = set()
        self.calls = []

    async def complete_with_tools(self, **kwargs):
        agent_id = kwargs["agent"].id
        self.calls.append({
            "agent_id": agent_id,
            "context": list(kwargs.get("context") or []),
            "tool_history": json.loads(json.dumps(kwargs.get("tool_history") or [])),
        })

        calls = []
        if agent_id in self.calls_by_agent and agent_id not in self.dispatched_agents:
            self.dispatched_agents.add(agent_id)
            calls = [
                {
                    "id": f"group-repository-{agent_id}-{index}",
                    "name": "workspace_group_repository_operation",
                    "arguments": json.dumps(arguments),
                }
                for index, arguments in enumerate(self.calls_by_agent[agent_id], start=1)
            ]

        if calls:
            return {
                "tool_calls": calls,
                "assistant_message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"],
                            },
                        }
                        for call in calls
                    ],
                },
            }

        answer = "Group repository operations have been checked."
        return {
            "tool_calls": [],
            "content": answer,
            "assistant_message": {"role": "assistant", "content": answer},
        }


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _workflow_agents(count=3):
    return [
        Agent(
            id=f"workflow-agent-{index}",
            name=f"Workflow Agent {index}",
            query="Collaborate using the shared workflow repository.",
            model="openai/gpt-4o-mini",
            system_prompt="You are a careful workflow agent.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        for index in range(count)
    ]


def _saved_workflow(agents):
    return WorkflowDiagram(
        id="workspace",
        node_ids=[agent.id for agent in agents],
        positions={},
        scales={},
        connections=[],
    )


def _tool_results(llm, agent_id):
    agent_turns = [call for call in llm.calls if call["agent_id"] == agent_id]
    assert len(agent_turns) >= 2, "Expected the model to receive tool results on a follow-up turn."
    return {
        message["tool_call_id"]: json.loads(message["content"])
        for message in agent_turns[1]["tool_history"]
        if message.get("role") == "tool"
    }


def test_agent_can_create_group_repository_and_attribute_initial_files():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        creator = agents[0]
        llm = GroupRepositoryToolLLM({
            creator.id: [{
                "operation": "create",
                "name": "Agent-created research group",
                "description": "Created from within the workflow.",
                "agent_ids": [agents[0].id, agents[1].id],
                "files": {"initial/brief.md": "# Initial brief\\nCreated by an agent."},
            }],
        })

        async with sessions() as session:
            session.add_all([*agents, _saved_workflow(agents)])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=[agent.id for agent in agents],
                    connections=[],
                ),
            )
            assert run.status == "completed"

            repository = await session.scalar(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.name == "Agent-created research group"
                )
            )
            assert repository is not None
            assert repository.scope == "group"
            assert repository.agent_ids == [agents[0].id, agents[1].id]

            file_item = await session.scalar(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository.id,
                    WorkspaceRepositoryFile.path == "initial/brief.md",
                )
            )
            assert file_item is not None
            assert file_item.data == b"# Initial brief\\nCreated by an agent."
            assert file_item.source_type == "agent-generated"
            assert file_item.agent_id == creator.id
            assert file_item.agent_name == creator.name
            assert file_item.uploader_name == creator.name

        await engine.dispose()

    asyncio.run(scenario())


def test_member_agent_can_list_read_write_and_share_project_files_and_assets():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        member, asset_member, non_member = agents
        repository_id = "shared-group-1"
        uploaded_bytes = b"Workspace user's original brief."
        pdf_bytes = b"%PDF-1.7\\x00private-project-binary"
        image_bytes = b"\\x89PNG\\r\\n\\x1a\\nmember-generated-image"
        private_pdf = (
            BINARY_PRODUCT_FILE_PREFIX
            + base64.b64encode(pdf_bytes).decode("ascii")
        )
        member_product_id = "private-product-member"
        other_product_id = "private-product-other"
        member_asset_id = "asset-from-member"
        non_member_asset_id = "asset-from-non-member"

        llm = GroupRepositoryToolLLM({
            member.id: [
                {"operation": "list"},
                {
                    "operation": "read_file",
                    "repository_id": repository_id,
                    "path": "brief.txt",
                },
                {
                    "operation": "write_file",
                    "repository_id": repository_id,
                    "path": "outputs/analysis.md",
                    "content": "# Agent analysis\\nShared with the group.",
                },
                {
                    "operation": "share_product_file",
                    "repository_id": repository_id,
                    "product_id": member_product_id,
                    "path": "docs/appendix.pdf",
                },
                {
                    "operation": "share_asset",
                    "repository_id": repository_id,
                    "asset_id": member_asset_id,
                },
                {
                    "operation": "share_product_file",
                    "repository_id": repository_id,
                    "product_id": other_product_id,
                    "path": "secret.txt",
                },
                {
                    "operation": "share_asset",
                    "repository_id": repository_id,
                    "asset_id": non_member_asset_id,
                },
            ],
        })

        async with sessions() as session:
            session.add_all([
                *agents,
                _saved_workflow(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Member research group",
                    description="A group shared by the first two agents.",
                    scope="group",
                    agent_ids=[member.id, asset_member.id],
                ),
                WorkspaceRepositoryFile(
                    id="uploaded-brief",
                    repository_id=repository_id,
                    path="brief.txt",
                    mime_type="text/plain",
                    data=uploaded_bytes,
                    size_bytes=len(uploaded_bytes),
                    source_type="upload",
                    uploader_name="Workspace user",
                ),
                WorkspaceProduct(
                    id=member_product_id,
                    name="Member private project",
                    description="Private source files owned by the caller.",
                    files={"docs/appendix.pdf": private_pdf},
                    created_by_agent_id=member.id,
                    created_by_agent_name=member.name,
                ),
                WorkspaceProduct(
                    id=other_product_id,
                    name="Another agent's private project",
                    description="Must not be copied by the caller.",
                    files={"secret.txt": "confidential"},
                    created_by_agent_id=asset_member.id,
                    created_by_agent_name=asset_member.name,
                ),
                WorkspaceAsset(
                    id=member_asset_id,
                    name="member-image.png",
                    mime_type="image/png",
                    data=image_bytes,
                    size_bytes=len(image_bytes),
                    source_url="https://assets.example/member-image.png",
                    agent_id=asset_member.id,
                    agent_name=asset_member.name,
                    integration_name="Test image service",
                ),
                WorkspaceAsset(
                    id=non_member_asset_id,
                    name="non-member-image.png",
                    mime_type="image/png",
                    data=b"non-member-image",
                    size_bytes=len(b"non-member-image"),
                    agent_id=non_member.id,
                    agent_name=non_member.name,
                    integration_name="Test image service",
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=[agent.id for agent in agents],
                    connections=[],
                ),
            )
            assert run.status == "partial"  # Two deliberately rejected cross-agent sharing attempts.

            results = _tool_results(llm, member.id)
            listed_ids = {
                item["repository_id"]
                for item in results["group-repository-" + member.id + "-1"]["repositories"]
            }
            assert repository_id in listed_ids
            assert "workspace-shared-repo" in listed_ids
            assert results["group-repository-" + member.id + "-2"]["content"] == uploaded_bytes.decode("utf-8")
            assert results["group-repository-" + member.id + "-3"]["status"] == "saved"
            assert results["group-repository-" + member.id + "-4"]["status"] == "shared"
            assert results["group-repository-" + member.id + "-5"]["status"] == "shared"
            assert "different or unassigned agent warehouse" in results["group-repository-" + member.id + "-6"]["error"].lower()
            assert "permitted workflow" in results["group-repository-" + member.id + "-7"]["error"].lower()

            rows = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository_id
                )
            )).all())
            files_by_path = {item.path: item for item in rows}

            # User-uploaded provenance is retained after agent access.
            assert files_by_path["brief.txt"].data == uploaded_bytes
            assert files_by_path["brief.txt"].source_type == "upload"
            assert files_by_path["brief.txt"].uploader_name == "Workspace user"

            # Agent-created text and copied private binary files retain agent attribution.
            written = files_by_path["outputs/analysis.md"]
            assert written.data == b"# Agent analysis\\nShared with the group."
            assert written.source_type == "agent-generated"
            assert written.agent_id == member.id
            assert written.agent_name == member.name
            assert written.uploader_name == member.name

            copied_pdf = files_by_path["docs/appendix.pdf"]
            assert copied_pdf.data == pdf_bytes
            assert copied_pdf.mime_type == "application/pdf"
            assert copied_pdf.source_type == "agent-generated"
            assert copied_pdf.agent_id == member.id
            assert copied_pdf.agent_name == member.name

            shared_asset_path = f"generated-media/{member_asset_id}/member-image.png"
            shared_asset = files_by_path[shared_asset_path]
            assert shared_asset.data == image_bytes
            assert shared_asset.mime_type == "image/png"
            assert shared_asset.source_type == "agent-generated"
            # The copied media preserves its original creator, not the agent that shared it.
            assert shared_asset.agent_id == asset_member.id
            assert shared_asset.agent_name == asset_member.name
            assert shared_asset.uploader_name == asset_member.name

            # A failed attempt to copy another member's private project did not leak its file.
            assert "secret.txt" not in files_by_path
            assert not any("non-member-image.png" in path for path in files_by_path)

            # A non-member does not receive repository membership context.
            non_member_calls = [
                call for call in llm.calls if call["agent_id"] == non_member.id
            ]
            assert non_member_calls
            non_member_context = " ".join(
                value for _, value in non_member_calls[0]["context"]
            )
            assert "Restricted group" not in non_member_context
            assert "Workspace shared repository" in non_member_context

        await engine.dispose()

    asyncio.run(scenario())


def test_non_member_agent_cannot_discover_read_or_write_a_group_repository():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        non_member = agents[2]
        repository_id = "restricted-group"
        original_bytes = b"member-only content"

        llm = GroupRepositoryToolLLM({
            non_member.id: [
                {"operation": "list"},
                {
                    "operation": "read_file",
                    "repository_id": repository_id,
                    "path": "private.txt",
                },
                {
                    "operation": "write_file",
                    "repository_id": repository_id,
                    "path": "injected.txt",
                    "content": "This must not be saved.",
                },
                {
                    "operation": "search",
                    "repository_id": repository_id,
                    "query": "member-only content",
                },
            ],
        })

        async with sessions() as session:
            session.add_all([
                *agents,
                _saved_workflow(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Restricted group",
                    description="Only the first two agents are members.",
                    scope="group",
                    agent_ids=[agents[0].id, agents[1].id],
                ),
                WorkspaceRepositoryFile(
                    id="restricted-file",
                    repository_id=repository_id,
                    path="private.txt",
                    mime_type="text/plain",
                    data=original_bytes,
                    size_bytes=len(original_bytes),
                    source_type="agent-generated",
                    agent_id=agents[0].id,
                    agent_name=agents[0].name,
                    uploader_name=agents[0].name,
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[non_member.id], connections=[]),
            )
            assert run.status == "partial"  # Read and write attempts are intentionally denied.

            results = _tool_results(llm, non_member.id)
            listed_repositories = results["group-repository-" + non_member.id + "-1"]["repositories"]
            assert any(item["repository_id"] == "workspace-shared-repo" for item in listed_repositories)
            assert not any(item["repository_id"] == repository_id for item in listed_repositories)
            assert "not a member" in results["group-repository-" + non_member.id + "-2"]["error"].lower()
            assert "not a member" in results["group-repository-" + non_member.id + "-3"]["error"].lower()
            assert "not a member" in results["group-repository-" + non_member.id + "-4"]["error"].lower()

            rows = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository_id
                )
            )).all())
            assert len(rows) == 1
            assert rows[0].path == "private.txt"
            assert rows[0].data == original_bytes

        await engine.dispose()

    asyncio.run(scenario())



def test_member_agent_can_resume_large_shared_text_and_binary_file_reads():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        member = agents[0]
        repository_id = "shared-large-read"
        large_text = "漢字😀alpha\n" * 3000
        large_text_bytes = large_text.encode("utf-8")
        binary_bytes = bytes(range(256)) * 100
        utf8_looking_binary = b"ASCII bytes stored as binary." * 1500
        read_calls = [
            {
                "operation": "read_file",
                "repository_id": repository_id,
                "path": "docs/large-unicode.md",
                "offset": offset,
                "max_bytes": 18000,
            }
            for offset in (0, 18000, 36000)
        ]
        read_calls.extend([
            {
                "operation": "read_file",
                "repository_id": repository_id,
                "path": "assets/reference.bin",
                "offset": offset,
                "max_bytes": 12000,
            }
            for offset in (0, 12000, 24000)
        ])
        read_calls.extend([
            {
                "operation": "read_file",
                "repository_id": repository_id,
                "path": "assets/utf8-looking-binary.bin",
                "offset": offset,
                "max_bytes": 12000,
            }
            for offset in (0, 12000, 24000, 36000)
        ])
        llm = GroupRepositoryToolLLM({member.id: read_calls})

        async with sessions() as session:
            session.add_all([
                *agents,
                _saved_workflow(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Shared large-read repository",
                    description="A group repository used to test resumable reads.",
                    scope="group",
                    agent_ids=[agents[0].id, agents[1].id],
                ),
                WorkspaceRepositoryFile(
                    id="shared-large-text",
                    repository_id=repository_id,
                    path="docs/large-unicode.md",
                    mime_type="text/markdown",
                    data=large_text_bytes,
                    size_bytes=len(large_text_bytes),
                    source_type="upload",
                    uploader_name="Workspace user",
                ),
                WorkspaceRepositoryFile(
                    id="shared-large-binary",
                    repository_id=repository_id,
                    path="assets/reference.bin",
                    mime_type="application/octet-stream",
                    data=binary_bytes,
                    size_bytes=len(binary_bytes),
                    source_type="upload",
                    uploader_name="Workspace user",
                ),
                WorkspaceRepositoryFile(
                    id="shared-utf8-binary",
                    repository_id=repository_id,
                    path="assets/utf8-looking-binary.bin",
                    mime_type="application/octet-stream",
                    data=utf8_looking_binary,
                    size_bytes=len(utf8_looking_binary),
                    source_type="upload",
                    uploader_name="Workspace user",
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[member.id], connections=[]),
            )
            assert run.status == "completed"

            results = _tool_results(llm, member.id)
            text_chunks = [
                results[f"group-repository-{member.id}-{index}"]
                for index in (1, 2, 3)
            ]
            assert [item["offset"] for item in text_chunks] == [0, 18000, 36000]
            assert all(item["status"] == "read" for item in text_chunks)
            assert all(item["bytes_returned"] <= 18000 for item in text_chunks)
            assert [item["next_offset"] for item in text_chunks] == [18000, 36000, None]
            assert [item["complete"] for item in text_chunks] == [False, False, True]
            assert "".join(item["content"] for item in text_chunks) == large_text
            assert sum(item["bytes_returned"] for item in text_chunks) == len(large_text_bytes)

            binary_chunks = [
                results[f"group-repository-{member.id}-{index}"]
                for index in (4, 5, 6)
            ]
            assert all(item["status"] == "binary_chunk" for item in binary_chunks)
            assert all(item["encoding"] == "base64" for item in binary_chunks)
            assert all(item["bytes_returned"] <= 12000 for item in binary_chunks)
            assert [item["next_offset"] for item in binary_chunks] == [12000, 24000, None]
            assert [item["complete"] for item in binary_chunks] == [False, False, True]
            decoded_binary = b"".join(
                base64.b64decode(item["content_base64"], validate=True)
                for item in binary_chunks
            )
            assert decoded_binary == binary_bytes

            utf8_binary_chunks = [
                results[f"group-repository-{member.id}-{index}"]
                for index in (7, 8, 9, 10)
            ]
            assert all(item["status"] == "binary_chunk" for item in utf8_binary_chunks)
            assert all(item["encoding"] == "base64" for item in utf8_binary_chunks)
            assert [item["next_offset"] for item in utf8_binary_chunks] == [12000, 24000, 36000, None]
            decoded_utf8_binary = b"".join(
                base64.b64decode(item["content_base64"], validate=True)
                for item in utf8_binary_chunks
            )
            assert decoded_utf8_binary == utf8_looking_binary

        await engine.dispose()

    asyncio.run(scenario())


def test_stale_group_membership_cannot_read_or_write_after_agent_leaves_saved_workflow():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        stale_member = agents[2]
        repository_id = "stale-group-membership"
        original_bytes = b"current workflow members only"
        llm = GroupRepositoryToolLLM({
            stale_member.id: [
                {"operation": "list"},
                {
                    "operation": "read_file",
                    "repository_id": repository_id,
                    "path": "private.txt",
                },
                {
                    "operation": "write_file",
                    "repository_id": repository_id,
                    "path": "injected.txt",
                    "content": "This stale member must not write.",
                },
            ],
        })

        async with sessions() as session:
            session.add_all([
                *agents,
                WorkflowDiagram(
                    id="workspace",
                    node_ids=[agents[0].id, agents[1].id],
                    positions={},
                    scales={},
                    connections=[],
                ),
                WorkspaceRepository(
                    id=repository_id,
                    name="Former member repository",
                    description="The third agent was removed from the saved workflow.",
                    scope="group",
                    agent_ids=[agent.id for agent in agents],
                ),
                WorkspaceRepositoryFile(
                    id="stale-member-file",
                    repository_id=repository_id,
                    path="private.txt",
                    mime_type="text/plain",
                    data=original_bytes,
                    size_bytes=len(original_bytes),
                    source_type="agent-generated",
                    agent_id=agents[0].id,
                    agent_name=agents[0].name,
                    uploader_name=agents[0].name,
                ),
            ])
            await session.commit()

            # The stale agent is explicitly present in this run and still appears
            # in the repository's old membership list, but is no longer a member
            # of the saved workflow. Neither condition may restore its access.
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[stale_member.id], connections=[]),
            )
            assert run.status == "partial"

            results = _tool_results(llm, stale_member.id)
            listed = results["group-repository-" + stale_member.id + "-1"]["repositories"]
            assert not any(item["repository_id"] == repository_id for item in listed)
            assert "not a member" in results["group-repository-" + stale_member.id + "-2"]["error"].lower()
            assert "not a member" in results["group-repository-" + stale_member.id + "-3"]["error"].lower()

            rows = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository_id
                )
            )).all())
            assert len(rows) == 1
            assert rows[0].path == "private.txt"
            assert rows[0].data == original_bytes

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize("revocation_mode", ["removed", "disabled"])
def test_group_repository_access_rechecks_membership_after_saved_workflow_changes_mid_run(revocation_mode, tmp_path):
    async def scenario():
        database_path = tmp_path / f"repository-revocation-{revocation_mode}.db"
        engine = create_async_engine(f"sqlite+aiosqlite:///{database_path}")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        member = agents[0]
        repository_id = "membership-revoked-during-run"

        class RevokingGroupRepositoryToolLLM(GroupRepositoryToolLLM):
            async def complete_with_tools(self, **kwargs):
                agent_id = kwargs["agent"].id
                if agent_id == member.id and agent_id not in self.dispatched_agents:
                    self.calls.append({
                        "agent_id": agent_id,
                        "context": list(kwargs.get("context") or []),
                        "tool_history": json.loads(json.dumps(kwargs.get("tool_history") or [])),
                    })
                    self.dispatched_agents.add(agent_id)
                    return {
                        "tool_calls": [{
                            "id": "group-list-before-revoke",
                            "name": "workspace_group_repository_operation",
                            "arguments": json.dumps({"operation": "list"}),
                        }],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": "group-list-before-revoke",
                                "type": "function",
                                "function": {
                                    "name": "workspace_group_repository_operation",
                                    "arguments": json.dumps({"operation": "list"}),
                                },
                            }],
                        },
                    }
                if agent_id == member.id and len([
                    call for call in self.calls if call["agent_id"] == agent_id
                ]) == 1:
                    # Simulate an owner revoking membership after the agent's
                    # first repository operation populated its SQLAlchemy identity map.
                    async with sessions() as admin_session:
                        diagram = await admin_session.get(WorkflowDiagram, "workspace")
                        if revocation_mode == "removed":
                            diagram.node_ids = [agents[1].id, agents[2].id]
                        else:
                            revoked_agent = await admin_session.get(Agent, member.id)
                            revoked_agent.enabled = False
                        await admin_session.commit()
                    calls = [
                        {
                            "id": "group-read-after-revoke",
                            "operation": "read_file",
                            "repository_id": repository_id,
                            "path": "private.txt",
                        },
                        {
                            "id": "group-write-after-revoke",
                            "operation": "write_file",
                            "repository_id": repository_id,
                            "path": "injected.txt",
                            "content": "must not be written",
                        },
                    ]
                    self.calls.append({
                        "agent_id": agent_id,
                        "context": list(kwargs.get("context") or []),
                        "tool_history": json.loads(json.dumps(kwargs.get("tool_history") or [])),
                    })
                    return {
                        "tool_calls": [{
                            "id": f"group-revoked-{index}",
                            "name": "workspace_group_repository_operation",
                            "arguments": json.dumps({
                                key: value for key, value in call.items() if key != "id"
                            }),
                        } for index, call in enumerate(calls, start=1)],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": f"group-revoked-{index}",
                                "type": "function",
                                "function": {
                                    "name": "workspace_group_repository_operation",
                                    "arguments": json.dumps({
                                        key: value for key, value in call.items() if key != "id"
                                    }),
                                },
                            } for index, call in enumerate(calls, start=1)],
                        },
                    }
                self.calls.append({
                    "agent_id": agent_id,
                    "context": list(kwargs.get("context") or []),
                    "tool_history": json.loads(json.dumps(kwargs.get("tool_history") or [])),
                })
                return {
                    "tool_calls": [],
                    "content": "Repository membership was revalidated.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "Repository membership was revalidated.",
                    },
                }

        llm = RevokingGroupRepositoryToolLLM({})
        original_bytes = b"only current saved members may read this"
        async with sessions() as session:
            session.add_all([
                *agents,
                _saved_workflow(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Revocable group repository",
                    description="Membership must be checked at each operation.",
                    scope="group",
                    agent_ids=[agent.id for agent in agents],
                ),
                WorkspaceRepositoryFile(
                    id="revocable-group-file",
                    repository_id=repository_id,
                    path="private.txt",
                    mime_type="text/plain",
                    data=original_bytes,
                    size_bytes=len(original_bytes),
                    source_type="agent-generated",
                    agent_id=agents[1].id,
                    agent_name=agents[1].name,
                    uploader_name=agents[1].name,
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id for agent in agents], connections=[]),
            )
            assert run.status in {"completed", "partial"}
            tool_messages = [
                message
                for call in llm.calls if call["agent_id"] == member.id
                for message in call["tool_history"]
                if message.get("role") == "tool"
            ]
            errors = [json.loads(message["content"]).get("error", "") for message in tool_messages]
            assert sum("not a member" in error.lower() for error in errors) >= 2

            rows = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository_id
                )
            )).all())
            assert len(rows) == 1
            assert rows[0].path == "private.txt"
            assert rows[0].data == original_bytes

        await engine.dispose()

    asyncio.run(scenario())



def test_group_repository_direct_operations_require_saved_workflow_membership():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        stale_member = agents[0]
        repository_id = "stale-workflow-membership"
        original_bytes = b"must remain private"

        llm = GroupRepositoryToolLLM({
            stale_member.id: [
                {
                    "operation": "read_file",
                    "repository_id": repository_id,
                    "path": "private.txt",
                },
                {
                    "operation": "write_file",
                    "repository_id": repository_id,
                    "path": "injected.txt",
                    "content": "must not be written",
                },
            ],
        })

        async with sessions() as session:
            saved_workflow = _saved_workflow(agents)
            # The repository still lists this agent, and the current run includes
            # it, but it has been removed from the persisted workflow.
            saved_workflow.node_ids = [agents[1].id, agents[2].id]
            session.add_all([
                *agents,
                saved_workflow,
                WorkspaceRepository(
                    id=repository_id,
                    name="Former member repository",
                    description="Membership was revoked in the saved workflow.",
                    scope="group",
                    agent_ids=[stale_member.id, agents[1].id],
                ),
                WorkspaceRepositoryFile(
                    id="stale-membership-file",
                    repository_id=repository_id,
                    path="private.txt",
                    mime_type="text/plain",
                    data=original_bytes,
                    size_bytes=len(original_bytes),
                    source_type="agent-generated",
                    agent_id=agents[1].id,
                    agent_name=agents[1].name,
                    uploader_name=agents[1].name,
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id for agent in agents], connections=[]),
            )
            assert run.status == "partial"

            results = _tool_results(llm, stale_member.id)
            assert "not a member" in results[
                "group-repository-" + stale_member.id + "-1"
            ]["error"].lower()
            assert "not a member" in results[
                "group-repository-" + stale_member.id + "-2"
            ]["error"].lower()

            rows = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository_id
                )
            )).all())
            assert len(rows) == 1
            assert rows[0].path == "private.txt"
            assert rows[0].data == original_bytes

        await engine.dispose()

    asyncio.run(scenario())


def test_group_repository_authorization_refreshes_cached_membership_before_read():
    from app.orchestrator import _authorize_shared_repository_for_agent

    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        member, sibling, excluded = agents
        repository_id = "cached-group-membership"
        async with sessions() as session:
            session.add_all([
                *agents,
                _saved_workflow(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Parent-managed team",
                    description="Membership may change while a run session remains alive.",
                    scope="group",
                    agent_ids=[member.id, sibling.id],
                ),
            ])
            await session.commit()

        async with sessions() as run_session:
            cached = await run_session.get(WorkspaceRepository, repository_id)
            assert cached is not None
            assert member.id in cached.agent_ids
            await run_session.commit()

            async with sessions() as admin_session:
                repository = await admin_session.get(
                    WorkspaceRepository,
                    repository_id,
                )
                repository.agent_ids = [sibling.id]
                await admin_session.commit()

            # The same identity-map object still contains the old membership.
            assert member.id in cached.agent_ids
            with pytest.raises(ValueError, match="not a member"):
                await _authorize_shared_repository_for_agent(
                    run_session,
                    repository_id=repository_id,
                    agent_id=member.id,
                    current_workflow_agent_ids={
                        member.id,
                        sibling.id,
                        excluded.id,
                    },
                )
            assert member.id not in cached.agent_ids

        await engine.dispose()

    asyncio.run(scenario())


def test_member_agent_can_search_shared_group_repository_text_with_attribution():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        member, teammate, excluded = agents
        repository_id = "group-search-repository"
        text_content = (
            "# Project notes\n"
            "The first trial measured retention only.\n"
            "The conversion model improved after the onboarding experiment.\n"
            "A later note discusses unrelated infrastructure.\n"
        )
        binary_content = b"\x00\x01\x02private binary bytes"
        llm = GroupRepositoryToolLLM({
            member.id: [{
                "operation": "search",
                "repository_id": repository_id,
                "query": "conversion model",
                "result_limit": 5,
            }],
        })

        async with sessions() as session:
            session.add_all([
                *agents,
                _saved_workflow(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Product research group",
                    description="Shared notes for two agents.",
                    scope="group",
                    agent_ids=[member.id, teammate.id],
                ),
                WorkspaceRepositoryFile(
                    id="search-text-file",
                    repository_id=repository_id,
                    path="research/experiments.md",
                    mime_type="text/markdown",
                    data=text_content.encode("utf-8"),
                    size_bytes=len(text_content.encode("utf-8")),
                    source_type="agent-generated",
                    agent_id=teammate.id,
                    agent_name=teammate.name,
                    uploader_name=teammate.name,
                ),
                WorkspaceRepositoryFile(
                    id="search-binary-file",
                    repository_id=repository_id,
                    path="research/dump.bin",
                    mime_type="application/octet-stream",
                    data=binary_content,
                    size_bytes=len(binary_content),
                    source_type="upload",
                    uploader_name="Workspace user",
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id for agent in agents], connections=[]),
            )
            assert run.status == "completed"
            results = _tool_results(llm, member.id)
            result = results["group-repository-" + member.id + "-1"]

            assert result["status"] == "searched"
            assert result["repository_id"] == repository_id
            assert result["searched_files"] == 2
            assert result["searched_text_files"] == 1
            assert result["skipped_binary_files"] == 1
            assert result["total_matches"] == 1
            assert result["matches"][0]["path"] == "research/experiments.md"
            assert result["matches"][0]["match_type"] == "content"
            assert result["matches"][0]["line_number"] == 3
            assert "conversion model improved" in result["matches"][0]["snippet"]
            assert result["matches"][0]["agent_name"] == teammate.name
            assert "binary files" in result["message"].casefold()

        await engine.dispose()

    asyncio.run(scenario())


def test_member_agent_can_inspect_read_restore_and_delete_shared_file_versions():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        member, teammate, excluded = agents
        repository_id = "group-version-repository"
        llm = GroupRepositoryToolLLM({
            member.id: [
                {
                    "operation": "write_file",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                    "content": "# Version two\nUpdated by the agent.",
                },
                {
                    "operation": "list_versions",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                },
                {
                    "operation": "read_version",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                    "version": 1,
                },
                {
                    "operation": "restore_version",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                    "version": 1,
                },
                {
                    "operation": "read_file",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                },
                {
                    "operation": "delete_file",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                },
                {
                    "operation": "list_versions",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                },
                {
                    "operation": "restore_version",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                    "version": 1,
                },
                {
                    "operation": "read_file",
                    "repository_id": repository_id,
                    "path": "reports/brief.md",
                },
            ],
        })
        original = b"# Version one\nOriginal owner-approved brief."
        async with sessions() as session:
            session.add_all([
                *agents,
                _saved_workflow(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Versioned research group",
                    description="A shared repository with retained file history.",
                    scope="group",
                    agent_ids=[member.id, teammate.id],
                ),
                WorkspaceRepositoryFile(
                    id="versioned-brief",
                    repository_id=repository_id,
                    path="reports/brief.md",
                    mime_type="text/markdown",
                    data=original,
                    size_bytes=len(original),
                    version_number=1,
                    source_type="upload",
                    uploader_name="Workspace user",
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id for agent in agents], connections=[]),
            )
            assert run.status == "completed"
            results = _tool_results(llm, member.id)
            listed = results["group-repository-" + member.id + "-2"]
            assert listed["current"]["version_number"] == 2
            assert [item["version_number"] for item in listed["versions"]] == [1]
            assert listed["versions"][0]["uploader_name"] == "Workspace user"

            historical = results["group-repository-" + member.id + "-3"]
            assert historical["version_number"] == 1
            assert historical["content"] == original.decode("utf-8")
            restored = results["group-repository-" + member.id + "-4"]
            assert restored["status"] == "restored"
            assert restored["version_number"] == 3
            current = results["group-repository-" + member.id + "-5"]
            assert current["content"] == original.decode("utf-8")

            deleted = results["group-repository-" + member.id + "-6"]
            assert deleted["status"] == "deleted"
            after_delete = results["group-repository-" + member.id + "-7"]
            assert after_delete["current"] is None
            assert {item["version_number"] for item in after_delete["versions"]} == {1, 2, 3}
            restored_after_delete = results["group-repository-" + member.id + "-8"]
            assert restored_after_delete["status"] == "restored"
            assert restored_after_delete["version_number"] == 4
            recovered_after_delete = results["group-repository-" + member.id + "-9"]
            assert recovered_after_delete["content"] == original.decode("utf-8")

            live_after_recovery = await session.scalar(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository_id,
                    WorkspaceRepositoryFile.path == "reports/brief.md",
                )
            )
            assert live_after_recovery is not None
            assert live_after_recovery.version_number == 4
            assert live_after_recovery.data == original
            archived = list((await session.scalars(
                select(WorkspaceRepositoryFileVersion).where(
                    WorkspaceRepositoryFileVersion.repository_id == repository_id,
                    WorkspaceRepositoryFileVersion.path == "reports/brief.md",
                ).order_by(WorkspaceRepositoryFileVersion.version_number.asc())
            )).all())
            assert [(item.version_number, item.data) for item in archived] == [
                (1, original),
                (2, b"# Version two\nUpdated by the agent."),
                (3, original),
            ]

        await engine.dispose()

    asyncio.run(scenario())


def test_non_member_agent_cannot_inspect_read_restore_or_delete_group_file_versions():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _workflow_agents(3)
        non_member = agents[2]
        repository_id = "restricted-version-repository"
        original_bytes = b"member-only content"
        llm = GroupRepositoryToolLLM({
            non_member.id: [
                {
                    "operation": "list_versions",
                    "repository_id": repository_id,
                    "path": "private.txt",
                },
                {
                    "operation": "read_version",
                    "repository_id": repository_id,
                    "path": "private.txt",
                    "version": 1,
                },
                {
                    "operation": "restore_version",
                    "repository_id": repository_id,
                    "path": "private.txt",
                    "version": 1,
                },
                {
                    "operation": "delete_file",
                    "repository_id": repository_id,
                    "path": "private.txt",
                },
            ],
        })

        async with sessions() as session:
            session.add_all([
                *agents,
                _saved_workflow(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Restricted group",
                    description="History is restricted with the current file.",
                    scope="group",
                    agent_ids=[agents[0].id, agents[1].id],
                ),
                WorkspaceRepositoryFile(
                    id="restricted-version-file",
                    repository_id=repository_id,
                    path="private.txt",
                    mime_type="text/plain",
                    data=original_bytes,
                    size_bytes=len(original_bytes),
                    version_number=2,
                    source_type="agent-generated",
                    agent_id=agents[0].id,
                    agent_name=agents[0].name,
                    uploader_name=agents[0].name,
                ),
                WorkspaceRepositoryFileVersion(
                    id="restricted-version-1",
                    repository_id=repository_id,
                    path="private.txt",
                    version_number=1,
                    mime_type="text/plain",
                    data=b"older member-only content",
                    size_bytes=len(b"older member-only content"),
                    source_type="upload",
                    uploader_name="Workspace user",
                ),
            ])
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[non_member.id], connections=[]),
            )
            assert run.status == "partial"
            results = _tool_results(llm, non_member.id)
            for index in range(1, 5):
                error = results[f"group-repository-{non_member.id}-{index}"]["error"]
                assert "not a member" in error.lower()

            file_item = await session.get(WorkspaceRepositoryFile, "restricted-version-file")
            assert file_item is not None
            assert file_item.data == original_bytes
            assert file_item.version_number == 2
            archived = await session.get(WorkspaceRepositoryFileVersion, "restricted-version-1")
            assert archived is not None
            assert archived.data == b"older member-only content"

        await engine.dispose()

    asyncio.run(scenario())
