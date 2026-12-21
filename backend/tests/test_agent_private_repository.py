import asyncio
import base64
import json

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.agent_repository import (
    agent_private_repository_operation,
    get_or_create_agent_private_repository,
    read_repository_file_chunk,
)
from app.models import Agent, Base, WorkspaceRepository, WorkspaceRepositoryFile
from app.products import BINARY_PRODUCT_FILE_PREFIX
from app.schemas import WorkspaceRepositoryFilesUpload


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _agent(agent_id: str) -> Agent:
    return Agent(
        id=agent_id,
        name=f"Private Agent {agent_id}",
        query="Maintain private working files for this agent.",
        model="openai/gpt-4o-mini",
        system_prompt="You are a reliable autonomous workflow agent.",
        web_research_enabled=False,
        max_research_searches=1,
        research_instructions="",
    )


@pytest.mark.parametrize(
    "mime_type",
    ["application/problem+json", "application/atom+xml", "application/vnd.api+json"],
)
def test_repository_reader_preserves_structured_suffix_mime_types_as_text(mime_type):
    payload = b'{"ok": true}'
    item = WorkspaceRepositoryFile(
        id="structured-text",
        repository_id="repository",
        path="response.data",
        mime_type=mime_type,
        data=payload,
        size_bytes=len(payload),
        source_type="upload",
        uploader_name="Workspace user",
    )

    result = read_repository_file_chunk(item)

    assert result["status"] == "read"
    assert result["encoding"] == "utf-8"
    assert result["content"] == payload.decode("utf-8")
    assert result["complete"] is True


def test_repository_reader_treats_missing_mime_as_binary_even_for_utf8_payload():
    payload = b"legacy binary data that happens to be valid UTF-8"
    item = WorkspaceRepositoryFile(
        id="legacy-binary",
        repository_id="repository",
        path="payload.unknown",
        mime_type="",
        data=payload,
        size_bytes=len(payload),
        source_type="upload",
        uploader_name="Workspace user",
    )

    result = read_repository_file_chunk(item)

    assert result["status"] == "binary_chunk"
    assert result["encoding"] == "base64"
    assert base64.b64decode(result["content_base64"], validate=True) == payload
    assert result["complete"] is True


def test_agent_private_repository_isolated_and_supports_write_only_workspace_owner_uploads():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("private-owner")
        other = _agent("private-other")
        async with sessions() as session:
            session.add_all([owner, other])
            await session.commit()

            # The workspace owner can upload initial source files into an agent's
            # private repository without granting other agents access.
            payload = WorkspaceRepositoryFilesUpload(
                description="Reference materials for this agent's private research.",
                files={
                    "briefs/owner-upload.md": "# Confidential brief\nOwner-provided context.",
                    "binary/reference.bin": (
                        BINARY_PRODUCT_FILE_PREFIX
                        + base64.b64encode(b"\x00binary private source").decode("ascii")
                    ),
                    "handbook/team/README.md": "# Team handbook\nTeam guidance.",
                    "handbook/project/README.md": "# Project handbook\nProject guidance.",
                },
            )
            summary = await main.upload_agent_private_repository_files(
                owner.id, payload, session
            )
            assert summary.agent_id == owner.id
            assert summary.files_uploaded == 4
            assert summary.description_updated is True
            assert "Only that agent" in summary.message

            owner_repository = await get_or_create_agent_private_repository(
                session, agent_id=owner.id
            )
            assert owner_repository.owner_agent_id == owner.id
            assert owner_repository.scope == "agent"

            # Repeated initialization is idempotent: each agent has exactly one
            # private repository, even when accessed repeatedly.
            created_again = await agent_private_repository_operation(
                session, agent_id=owner.id, operation="create"
            )
            assert created_again["repository_id"] == owner_repository.id
            count = await session.scalar(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.scope == "agent",
                    WorkspaceRepository.owner_agent_id == owner.id,
                )
            )
            assert count.id == owner_repository.id

            read_result = await agent_private_repository_operation(
                session,
                agent_id=owner.id,
                operation="read_file",
                path="briefs/owner-upload.md",
            )
            assert read_result["status"] == "read"
            assert "Confidential brief" in read_result["content"]
            assert read_result["complete"] is True

            # Long UTF-8 text remains fully retrievable without splitting a
            # multibyte code point at a chunk boundary.
            large_text = ("漢字😀alpha\n" * 5000)
            large_bytes = large_text.encode("utf-8")
            await agent_private_repository_operation(
                session,
                agent_id=owner.id,
                operation="write_file",
                path="notes/large-unicode.txt",
                content=large_text,
            )
            first_text_chunk = await agent_private_repository_operation(
                session,
                agent_id=owner.id,
                operation="read_file",
                path="notes/large-unicode.txt",
                max_bytes=18000,
            )
            assert first_text_chunk["complete"] is False
            assert first_text_chunk["truncated"] is True
            assert first_text_chunk["bytes_returned"] <= 18000
            assert first_text_chunk["next_offset"] is not None
            text_chunks = [first_text_chunk["content"]]
            next_offset = first_text_chunk["next_offset"]
            while next_offset is not None:
                text_chunk = await agent_private_repository_operation(
                    session,
                    agent_id=owner.id,
                    operation="read_file",
                    path="notes/large-unicode.txt",
                    offset=next_offset,
                    max_bytes=18000,
                )
                assert text_chunk["bytes_returned"] <= 18000
                text_chunks.append(text_chunk["content"])
                next_offset = text_chunk["next_offset"]
            assert "".join(text_chunks) == large_text
            assert len("".join(text_chunks).encode("utf-8")) == len(large_bytes)

            with pytest.raises(ValueError, match="UTF-8 character boundary"):
                await agent_private_repository_operation(
                    session,
                    agent_id=owner.id,
                    operation="read_file",
                    path="notes/large-unicode.txt",
                    offset=1,
                )

            binary_source = b"\x00binary private source"
            binary_result = await agent_private_repository_operation(
                session,
                agent_id=owner.id,
                operation="read_file",
                path="binary/reference.bin",
                max_bytes=4,
            )
            assert binary_result["status"] == "binary_chunk"
            assert binary_result["encoding"] == "base64"
            assert binary_result["size_bytes"] == len(binary_source)
            assert base64.b64decode(binary_result["content_base64"]) == binary_source[:4]
            assert binary_result["bytes_returned"] == 4
            assert binary_result["next_offset"] == 4
            assert binary_result["complete"] is False

            binary_result_tail = await agent_private_repository_operation(
                session,
                agent_id=owner.id,
                operation="read_file",
                path="binary/reference.bin",
                offset=binary_result["next_offset"],
                max_bytes=100,
            )
            assert base64.b64decode(binary_result_tail["content_base64"]) == binary_source[4:]
            assert binary_result_tail["complete"] is True
            assert binary_result_tail["next_offset"] is None

            with pytest.raises(ValueError, match="offset"):
                await agent_private_repository_operation(
                    session,
                    agent_id=owner.id,
                    operation="read_file",
                    path="binary/reference.bin",
                    offset=len(binary_source) + 1,
                )

            # A second agent gets its own empty repository and cannot discover or
            # read the first agent's file by guessing its path.
            other_list = await agent_private_repository_operation(
                session, agent_id=other.id, operation="list"
            )
            assert other_list["owner_agent_id"] == other.id
            assert other_list["files"] == []
            assert other_list["repository_id"] != owner_repository.id
            with pytest.raises(ValueError, match="does not exist"):
                await agent_private_repository_operation(
                    session,
                    agent_id=other.id,
                    operation="read_file",
                    path="briefs/owner-upload.md",
                )

            # Workspace users may contribute but cannot inspect or retrieve
            # the agent-private file manifest or contents afterwards.
            with pytest.raises(main.HTTPException) as manifest_error:
                await main.get_agent_private_repository(owner.id)
            assert manifest_error.value.status_code == 403

            with pytest.raises(main.HTTPException) as download_error:
                await main.download_agent_private_repository_file(
                    owner.id, "briefs/owner-upload.md"
                )
            assert download_error.value.status_code == 403

            repositories = list((await session.scalars(
                select(WorkspaceRepository).where(WorkspaceRepository.scope == "agent")
            )).all())
            assert {item.owner_agent_id for item in repositories} == {owner.id, other.id}
            files = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == owner_repository.id
                )
            )).all())
            assert all(item.agent_id is None for item in files[:1]) or any(
                item.source_type == "upload" and item.uploader_name == "Workspace user"
                for item in files
            )

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_private_repository_description_can_be_updated_without_uploading_files():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("description-owner")
        async with sessions() as session:
            session.add(owner)
            await session.commit()

            initial = await main.upload_agent_private_repository_files(
                owner.id,
                WorkspaceRepositoryFilesUpload(
                    files={"references/guide.md": "Keep this file."},
                    description="Initial description.",
                ),
                session,
            )
            assert initial.files_uploaded == 1
            assert initial.description_updated is True

            updated = await main.upload_agent_private_repository_files(
                owner.id,
                WorkspaceRepositoryFilesUpload(
                    description="Updated description for the same private repository."
                ),
                session,
            )
            assert updated.files_uploaded == 0
            assert updated.description_updated is True
            repository = await get_or_create_agent_private_repository(
                session, agent_id=owner.id
            )
            assert repository.description == "Updated description for the same private repository."
            stored_files = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository.id
                )
            )).all())
            assert len(stored_files) == 1
            assert stored_files[0].path == "references/guide.md"

            # Older clients that omit description leave the saved value unchanged.
            unchanged = await main.upload_agent_private_repository_files(
                owner.id,
                WorkspaceRepositoryFilesUpload(
                    files={"references/extra.md": "Another reference."}
                ),
                session,
            )
            assert unchanged.files_uploaded == 1
            assert unchanged.description_updated is False
            assert repository.description == "Updated description for the same private repository."
            stored_files = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository.id
                )
            )).all())
            assert len(stored_files) == 2

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_private_repository_rejects_empty_upload_without_description():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("empty-upload-owner")
        async with sessions() as session:
            session.add(owner)
            await session.commit()

            with pytest.raises(main.HTTPException) as issue:
                await main.upload_agent_private_repository_files(
                    owner.id,
                    WorkspaceRepositoryFilesUpload(),
                    session,
                )
            assert issue.value.status_code == 422

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_private_repository_rejects_unsafe_paths_and_enforces_owner_scope():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        first, second = _agent("path-owner"), _agent("path-other")
        async with sessions() as session:
            session.add_all([first, second])
            await session.commit()

            with pytest.raises(ValueError, match="safe relative"):
                await agent_private_repository_operation(
                    session,
                    agent_id=first.id,
                    operation="write_file",
                    path="../escape.txt",
                    content="must not escape repository",
                )

            saved = await agent_private_repository_operation(
                session,
                agent_id=first.id,
                operation="write_file",
                path="notes/private.md",
                content="# Private\nOnly this agent should read it.",
            )
            assert saved["status"] == "saved"

            with pytest.raises(ValueError, match="does not exist"):
                await agent_private_repository_operation(
                    session,
                    agent_id=second.id,
                    operation="read_file",
                    path="notes/private.md",
                )

            deleted = await agent_private_repository_operation(
                session,
                agent_id=first.id,
                operation="delete_file",
                path="notes/private.md",
            )
            assert deleted["status"] == "deleted"

            repeated_delete = await agent_private_repository_operation(
                session,
                agent_id=first.id,
                operation="delete_file",
                path="notes/private.md",
            )
            assert repeated_delete["status"] == "not_found"

        await engine.dispose()

    asyncio.run(scenario())

class PrivateRepositoryToolLLM:
    def __init__(self):
        self.dispatched = False
        self.calls = []
        self.exposed_tools = []
        self.exposed_tool_schemas = []

    async def complete_with_tools(self, **kwargs):
        self.calls.append({
            "agent_id": kwargs["agent"].id,
            "context": list(kwargs.get("context") or []),
            "tool_history": json.loads(json.dumps(kwargs.get("tool_history") or [])),
        })
        self.exposed_tool_schemas = [
            item
            for item in (kwargs.get("tools") or [])
            if isinstance(item, dict)
        ]
        self.exposed_tools = [
            item.get("function", {}).get("name")
            for item in self.exposed_tool_schemas
        ]
        if not self.dispatched:
            self.dispatched = True
            tool_call = {
                "id": "private-repository-write-1",
                "name": "agent_private_repository_operation",
                "arguments": json.dumps({
                    "operation": "write_file",
                    "path": "deliverables/plan.md",
                    "content": "# Private plan\\nPersisted only in my own repository.",
                }),
            }
            return {
                "tool_calls": [tool_call],
                "assistant_message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": tool_call["id"],
                        "type": "function",
                        "function": {
                            "name": tool_call["name"],
                            "arguments": tool_call["arguments"],
                        },
                    }],
                },
            }

        answer = "The private deliverable has been saved."
        return {
            "tool_calls": [],
            "content": answer,
            "assistant_message": {"role": "assistant", "content": answer},
        }


def test_orchestrator_exposes_private_repository_tool_scoped_to_running_agent():
    from app.orchestrator import AgentOrchestrator
    from app.schemas import RunCreate

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _agent("tool-private-owner")
        llm = PrivateRepositoryToolLLM()
        async with sessions() as session:
            session.add(agent)
            await session.commit()

            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(agent_ids=[agent.id], connections=[]),
            )
            assert run.status == "completed", "\\n\\n".join(
                f"step={step.status}; input={step.input_summary}; output={step.output}; error={step.error}"
                for step in run.steps
            )
            assert len(run.steps) == 1
            assert run.steps[0].status == "completed"
            assert run.steps[0].execution_plan["verification"]["status"] == "unavailable"
            assert run.steps[0].execution_plan["verification"]["verified"] is False
            assert run.steps[0].execution_plan["verification"]["decision"] == "NOT_RUN"
            assert "agent_private_repository_operation" in llm.exposed_tools
            private_tool = next(
                item["function"]
                for item in llm.exposed_tool_schemas
                if item.get("function", {}).get("name") == "agent_private_repository_operation"
            )
            private_parameters = private_tool["parameters"]
            assert private_parameters.get("additionalProperties") is False
            assert not {
                "agent_id",
                "owner_agent_id",
                "repository_id",
                "target_agent_id",
            }.intersection(private_parameters.get("properties") or {})
            own_context = "\\n".join(
                value for _, value in llm.calls[0]["context"]
            )
            assert "Your own private file repository" in own_context
            assert "Existing files: 0" in own_context

            repository = await session.scalar(
                select(WorkspaceRepository).where(
                    WorkspaceRepository.scope == "agent",
                    WorkspaceRepository.owner_agent_id == agent.id,
                )
            )
            assert repository is not None
            file_item = await session.scalar(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository.id,
                    WorkspaceRepositoryFile.path == "deliverables/plan.md",
                )
            )
            assert file_item is not None
            assert file_item.data == b"# Private plan\\nPersisted only in my own repository."
            assert file_item.agent_id == agent.id
            assert file_item.agent_name == agent.name
            assert file_item.source_type == "agent-generated"

        await engine.dispose()

    asyncio.run(scenario())

def test_private_repository_tool_results_are_not_forwarded_to_adjacent_agents():
    from app.orchestrator import _tool_results_for_handoff

    private_content = "PRIVATE_SENTINEL: finance/acquisition-plan.md contents"
    history = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "private-read-1",
                "type": "function",
                "function": {
                    "name": "agent_private_repository_operation",
                    "arguments": json.dumps({
                        "operation": "read_file",
                        "path": "finance/acquisition-plan.md",
                    }),
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "private-read-1",
            "content": private_content,
        },
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "shared-read-1",
                "type": "function",
                "function": {
                    "name": "workspace_group_repository_operation",
                    "arguments": json.dumps({"operation": "list"}),
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "shared-read-1",
            "content": "SHARED_SENTINEL: subgroup/README.md",
        },
    ]

    # Raw tool transcripts stay within the originating agent, even when a
    # tool result came from a shared repository. Successors receive the agent's
    # distilled response and sanitized workflow memory instead.
    handoff_results = _tool_results_for_handoff(history)
    assert handoff_results == []
    assert private_content not in "\\n".join(handoff_results)
    assert "SHARED_SENTINEL: subgroup/README.md" not in "\\n".join(handoff_results)

    # Both private and shared raw results remain available in the originating
    # agent's own history and are not copied into an adjacent agent's context.
    assert any(message.get("content") == private_content for message in history)
    assert any(
        message.get("content") == "SHARED_SENTINEL: subgroup/README.md"
        for message in history
    )


def test_private_repository_first_use_recovers_a_concurrent_unique_owner_insert():
    from sqlalchemy.exc import IntegrityError

    class InsertRaceSession:
        def __init__(self, agent, winner):
            self.agent = agent
            self.winner = winner
            self.scalar_calls = 0
            self.inserted = None
            self.savepoint_rolled_back = False
            self.lookup_statements = []

        async def get(self, model, agent_id):
            assert model is Agent
            assert agent_id == self.agent.id
            return self.agent

        async def scalar(self, statement):
            self.lookup_statements.append(statement)
            self.scalar_calls += 1
            # The first lookup sees no repository. A competing transaction
            # wins the unique owner_agent_id insert before our savepoint flush.
            return None if self.scalar_calls == 1 else self.winner

        def begin_nested(self):
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, exception_type, exception, traceback):
            self.savepoint_rolled_back = exception_type is not None
            return False

        def add(self, repository):
            self.inserted = repository

        async def flush(self):
            raise IntegrityError(
                "INSERT INTO workspace_repositories",
                {},
                RuntimeError("duplicate owner_agent_id from concurrent first use"),
            )

    async def scenario():
        agent = _agent("private-first-use-race")
        winner = WorkspaceRepository(
            id="winning-private-repository",
            name="Private Agent private repository",
            description="Created by the competing first-use request.",
            scope="agent",
            owner_agent_id=agent.id,
            agent_ids=[agent.id],
        )
        session = InsertRaceSession(agent, winner)

        recovered = await get_or_create_agent_private_repository(
            session, agent_id=agent.id
        )

        assert recovered is winner
        assert session.inserted is not None
        assert session.inserted.scope == "agent"
        assert session.inserted.owner_agent_id == agent.id
        assert session.savepoint_rolled_back is True
        assert session.scalar_calls == 2
        assert len(session.lookup_statements) == 2

    asyncio.run(scenario())
