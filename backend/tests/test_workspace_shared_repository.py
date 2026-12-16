import asyncio
import base64
import json

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import (
    Agent,
    Base,
    IntegrationConnection,
    WorkflowDiagram,
    WorkspaceAsset,
    WorkspaceRepository,
    WorkspaceRepositoryFile,
    WorkspaceOAuthAccount,
)
from app.products import BINARY_PRODUCT_FILE_PREFIX
from app.orchestrator import AgentOrchestrator
from app.schemas import (
    RunCreate,
    WorkspaceRepositoryFilesUpload,
    WorkspaceRepositoryImport,
    WorkspaceGoogleDriveImport,
)


class WorkspaceRepositoryToolLLM:
    def __init__(self, calls_by_agent):
        self.calls_by_agent = calls_by_agent
        self.dispatched = set()
        self.calls = []

    async def complete_with_tools(self, **kwargs):
        agent_id = kwargs["agent"].id
        self.calls.append({
            "agent_id": agent_id,
            "context": list(kwargs.get("context") or []),
            "tool_history": json.loads(json.dumps(kwargs.get("tool_history") or [])),
        })
        calls = []
        if agent_id in self.calls_by_agent and agent_id not in self.dispatched:
            self.dispatched.add(agent_id)
            calls = [
                {
                    "id": f"workspace-repository-{agent_id}-{index}",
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
        answer = "Shared workspace repository operations completed."
        return {
            "tool_calls": [],
            "content": answer,
            "assistant_message": {"role": "assistant", "content": answer},
        }


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _agents(count=3):
    return [
        Agent(
            id=f"workspace-agent-{index}",
            name=f"Workspace Agent {index}",
            query="Use the shared workspace repository where appropriate.",
            model="openai/gpt-4o-mini",
            system_prompt="You are a workflow agent.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        for index in range(count)
    ]


def _diagram(agents):
    return WorkflowDiagram(
        id="workspace",
        node_ids=[agent.id for agent in agents],
        positions={},
        scales={},
        connections=[],
    )


def _results_for_agent(llm, agent_id):
    turns = [item for item in llm.calls if item["agent_id"] == agent_id]
    assert len(turns) >= 2
    return {
        item["tool_call_id"]: json.loads(item["content"])
        for item in turns[1]["tool_history"]
        if item.get("role") == "tool"
    }


def test_every_enabled_saved_workflow_agent_can_read_and_contribute_to_workspace_repository():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agents = _agents(3)
        repository_id = "workspace-shared-repo"
        calls = {
            agent.id: [
                {"operation": "list"},
                {
                    "operation": "read_file",
                    "repository_id": repository_id,
                    "path": "user-uploaded/brief.txt",
                },
                {
                    "operation": "write_file",
                    "repository_id": repository_id,
                    "path": f"agent-contributions/{agent.id}.md",
                    "content": f"# Contribution from {agent.name}",
                },
            ]
            for agent in agents
        }
        llm = WorkspaceRepositoryToolLLM(calls)

        async with sessions() as session:
            session.add_all([
                *agents,
                _diagram(agents),
                WorkspaceRepository(
                    id=repository_id,
                    name="Workspace shared repository",
                    description="Shared with every enabled saved-workflow agent.",
                    scope="workspace",
                    agent_ids=[],
                ),
                WorkspaceRepositoryFile(
                    id="user-brief",
                    repository_id=repository_id,
                    path="user-uploaded/brief.txt",
                    mime_type="text/plain",
                    data=b"User-provided source data.",
                    size_bytes=len(b"User-provided source data."),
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

            for agent in agents:
                results = _results_for_agent(llm, agent.id)
                listed = results[f"workspace-repository-{agent.id}-1"]["repositories"]
                workspace_item = next(
                    item for item in listed if item["repository_id"] == repository_id
                )
                assert workspace_item["scope"] == "workspace"
                assert agent.id in workspace_item["agent_ids"]
                assert (
                    results[f"workspace-repository-{agent.id}-2"]["content"]
                    == "User-provided source data."
                )
                assert results[f"workspace-repository-{agent.id}-3"]["status"] == "saved"

                first_turn = next(item for item in llm.calls if item["agent_id"] == agent.id)
                context_text = " ".join(value for _, value in first_turn["context"])
                assert "Workspace shared repository" in context_text
                assert repository_id in context_text

            files = list((await session.scalars(
                select(WorkspaceRepositoryFile).where(
                    WorkspaceRepositoryFile.repository_id == repository_id
                )
            )).all())
            by_path = {item.path: item for item in files}
            for agent in agents:
                item = by_path[f"agent-contributions/{agent.id}.md"]
                assert item.data == f"# Contribution from {agent.name}".encode()
                assert item.source_type == "agent-generated"
                assert item.agent_id == agent.id
                assert item.agent_name == agent.name
                assert item.uploader_name == agent.name

            user_file = by_path["user-uploaded/brief.txt"]
            assert user_file.source_type == "upload"
            assert user_file.uploader_name == "Workspace user"

        await engine.dispose()

    asyncio.run(scenario())


def test_workspace_repository_user_upload_binary_asset_share_and_external_import(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        pdf_bytes = b"%PDF-1.7\x00workspace-repository-pdf"
        generated_bytes = b"\x89PNG\r\n\x1a\nshared-generated-image"
        external_bytes = b"%PDF-1.7\x00downloaded-from-service"
        external_spec = {
            "openapi": "3.0.0",
            "info": {"title": "Drive-like files API", "version": "1.0.0"},
            "paths": {
                "/files/{fileId}/download": {
                    "get": {
                        "operationId": "downloadFile",
                        "summary": "Download a file",
                        "parameters": [
                            {
                                "name": "fileId",
                                "in": "path",
                                "required": True,
                                "schema": {"type": "string"},
                            }
                        ],
                        "responses": {"200": {"description": "File content"}},
                    }
                },
                "/files": {
                    "post": {
                        "operationId": "createFile",
                        "summary": "Create a file",
                        "requestBody": {
                            "required": True,
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        },
                        "responses": {"201": {"description": "Created"}},
                    }
                },
            },
        }
        integration = IntegrationConnection(
            id="drive-openapi",
            name="Drive file service",
            base_url="https://drive.example.test/v1",
            openapi_spec=external_spec,
            auth_type="bearer",
            credential_encrypted="encrypted-drive-token",
            enabled=True,
        )
        asset = WorkspaceAsset(
            id="workspace-generated-image",
            name="team-diagram.png",
            mime_type="image/png",
            data=generated_bytes,
            size_bytes=len(generated_bytes),
            source_url="https://media.example.test/team-diagram.png",
            agent_id="workspace-agent-0",
            agent_name="Workspace Agent 0",
            integration_name="Image generator",
        )

        async def fake_execute(integration_arg, operation, arguments, credential, **kwargs):
            assert integration_arg.id == integration.id
            assert operation["operation_id"] == "downloadFile"
            assert arguments == {"fileId": "drive-file-123"}
            assert credential == "decrypted-drive-token"
            assert kwargs == {"capture_binary": True, "max_file_bytes": main.MAX_PRODUCT_FILE_BYTES}
            return {
                "status_code": 200,
                "content_type": "application/pdf",
                "body": "Binary application/pdf response was captured.",
                "truncated": False,
                "file_content": {
                    "name": "quarterly-report.pdf",
                    "mimeType": "application/pdf",
                    "data": base64.b64encode(external_bytes).decode("ascii"),
                },
            }

        monkeypatch.setattr(main, "decrypt_secret", lambda _: "decrypted-drive-token")
        monkeypatch.setattr(main, "execute_openapi_operation", fake_execute)

        async with sessions() as session:
            session.add_all([integration, asset])
            await session.commit()

            repository = await main.get_workspace_shared_repository(session=session)
            assert repository.scope == "workspace"
            assert repository.agent_ids == []
            assert repository.file_count == 0

            uploaded = await main.upload_workspace_shared_repository_files(
                WorkspaceRepositoryFilesUpload(files={
                    "welcome.txt": "Shared by the workspace user.",
                    "user-uploaded/report.pdf": (
                        BINARY_PRODUCT_FILE_PREFIX
                        + base64.b64encode(pdf_bytes).decode("ascii")
                    ),
                }),
                session=session,
            )
            assert uploaded.file_count == 2
            assert next(item for item in uploaded.files if item.path == "welcome.txt").source_type == "upload"

            pdf_row = await session.scalar(select(WorkspaceRepositoryFile).where(
                WorkspaceRepositoryFile.repository_id == repository.id,
                WorkspaceRepositoryFile.path == "user-uploaded/report.pdf",
            ))
            assert pdf_row is not None
            assert pdf_row.data == pdf_bytes
            assert pdf_row.uploader_name == "Workspace user"

            download_response = await main.download_workspace_shared_repository_file(
                "user-uploaded/report.pdf",
                session=session,
            )
            downloaded = bytearray()
            async for chunk in download_response.body_iterator:
                downloaded.extend(chunk.encode() if isinstance(chunk, str) else chunk)
            assert bytes(downloaded) == pdf_bytes

            shared = await main.share_workspace_asset_to_shared_repository(
                asset.id,
                session=session,
            )
            generated_path = f"generated-media/{asset.id}/team-diagram.png"
            assert any(item.path == generated_path for item in shared.files)
            generated_row = await session.scalar(select(WorkspaceRepositoryFile).where(
                WorkspaceRepositoryFile.repository_id == repository.id,
                WorkspaceRepositoryFile.path == generated_path,
            ))
            assert generated_row is not None
            assert generated_row.data == generated_bytes
            assert generated_row.source_type == "agent-generated"
            assert generated_row.agent_id == asset.agent_id
            assert generated_row.agent_name == asset.agent_name

            imported = await main.import_workspace_repository_file_from_integration(
                WorkspaceRepositoryImport(
                    integration_id=integration.id,
                    operation_id="downloadFile",
                    path="external/quarterly-report.pdf",
                    arguments={"fileId": "drive-file-123"},
                ),
                session=session,
            )
            assert any(item.path == "external/quarterly-report.pdf" for item in imported.files)
            external_row = await session.scalar(select(WorkspaceRepositoryFile).where(
                WorkspaceRepositoryFile.repository_id == repository.id,
                WorkspaceRepositoryFile.path == "external/quarterly-report.pdf",
            ))
            assert external_row is not None
            assert external_row.data == external_bytes
            assert external_row.source_type == "external-service"
            assert external_row.source_url == "https://drive.example.test/v1/files/{fileId}/download"
            assert external_row.uploader_name == "Imported by workspace user from Drive file service"

            integration_view = main.integration_output(integration)
            assert integration_view.read_operations == [{
                "operation_id": "downloadFile",
                "method": "GET",
                "path": "/files/{fileId}/download",
                "summary": "Download a file",
            }]

            with pytest.raises(HTTPException) as unsafe_import:
                await main.import_workspace_repository_file_from_integration(
                    WorkspaceRepositoryImport(
                        integration_id=integration.id,
                        operation_id="createFile",
                        path="blocked.txt",
                        arguments={"body": {"name": "not-allowed"}},
                    ),
                    session=session,
                )
            assert unsafe_import.value.status_code == 403

        await engine.dispose()

    asyncio.run(scenario())


def test_google_drive_files_can_be_searched_and_copied_into_workspace_shared_repository(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        account = WorkspaceOAuthAccount(
            id="google",
            provider="google",
            account_subject="owner-subject",
            account_email="owner@example.com",
            granted_scopes=["https://www.googleapis.com/auth/drive.readonly"],
            credential_encrypted="encrypted-google-credentials",
        )
        docx_bytes = b"PK\\x03\\x04shared-google-doc"

        async def fake_search(session, selected_account, operation, arguments):
            assert selected_account.account_email == "owner@example.com"
            assert operation == "search_drive"
            assert arguments == {"query": "name contains 'Quarterly'", "limit": 10}
            return {
                "files": [{
                    "id": "DRIVE_FILE_123",
                    "name": "Quarterly plan",
                    "mimeType": "application/vnd.google-apps.document",
                    "modifiedTime": "2026-12-10T12:00:00Z",
                    "webViewLink": "https://drive.google.com/document/d/DRIVE_FILE_123/edit",
                }],
                "next_page_available": False,
            }

        async def fake_download(session, selected_account, file_id, *, max_bytes):
            assert selected_account.account_email == "owner@example.com"
            assert file_id == "DRIVE_FILE_123"
            assert max_bytes == main.MAX_PRODUCT_FILE_BYTES
            return {
                "file": {
                    "id": file_id,
                    "name": "Quarterly plan",
                    "mimeType": "application/vnd.google-apps.document",
                    "webViewLink": "https://drive.google.com/document/d/DRIVE_FILE_123/edit",
                },
                "filename": "Quarterly-plan.docx",
                "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "content": docx_bytes,
            }

        monkeypatch.setattr(main, "execute_google_workspace_operation", fake_search)
        monkeypatch.setattr(main, "download_google_drive_file", fake_download)

        async with sessions() as session:
            session.add(account)
            await session.commit()

            search = await main.search_google_drive_for_workspace_repository(
                query="Quarterly",
                limit=10,
                session=session,
            )
            assert search["files"][0]["importable"] is True
            assert search["files"][0]["import_extension"] == ".docx"
            assert search["files"][0]["web_view_link"].startswith("https://drive.google.com/")
            assert search["scope"].startswith("Drive read-only")

            imported = await main.import_google_drive_file_into_workspace_repository(
                WorkspaceGoogleDriveImport(
                    file_id="DRIVE_FILE_123",
                    path="google-drive/quarterly-plan.docx",
                ),
                session=session,
            )
            assert imported.file_count == 1
            item = next(file for file in imported.files if file.path == "google-drive/quarterly-plan.docx")
            assert item.source_type == "google-drive"
            assert item.source_url == "https://drive.google.com/document/d/DRIVE_FILE_123/edit"
            assert "owner@example.com" in item.uploader_name

            row = await session.scalar(select(WorkspaceRepositoryFile).where(
                WorkspaceRepositoryFile.repository_id == "workspace-shared-repo",
                WorkspaceRepositoryFile.path == "google-drive/quarterly-plan.docx",
            ))
            assert row is not None
            assert row.data == docx_bytes
            assert row.size_bytes == len(docx_bytes)
            assert row.mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

        await engine.dispose()

    asyncio.run(scenario())


def test_google_drive_repository_import_requires_drive_read_only_scope():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        account = WorkspaceOAuthAccount(
            id="google",
            provider="google",
            account_subject="owner-subject",
            account_email="owner@example.com",
            granted_scopes=[],
            credential_encrypted="encrypted-google-credentials",
        )
        async with sessions() as session:
            session.add(account)
            await session.commit()
            with pytest.raises(HTTPException) as denied:
                await main.search_google_drive_for_workspace_repository(session=session)
            assert denied.value.status_code == 403
        await engine.dispose()

    asyncio.run(scenario())



def test_workspace_shared_repository_initialization_is_idempotent():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            first = await main._get_or_create_workspace_shared_repository(session)
            await session.commit()
            second = await main._get_or_create_workspace_shared_repository(session)

            assert first.id == "workspace-shared-repo"
            assert second.id == first.id
            assert second.scope == "workspace"
            assert second.name == "Workspace shared repository"

        await engine.dispose()

    asyncio.run(scenario())


class _WorkspaceRepositoryInsertRaceSession:
    """Exercise the duplicate-key recovery branch without requiring two DB replicas."""

    def __init__(self, existing):
        self.existing = existing
        self.added = None
        self.savepoint_rolled_back = False
        self.lookup_statement = None

    async def get(self, model, repository_id):
        assert model is WorkspaceRepository
        assert repository_id == "workspace-shared-repo"
        return None

    def begin_nested(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, exception_type, exception, traceback):
        self.savepoint_rolled_back = exception_type is not None
        return False

    def add(self, repository):
        self.added = repository

    async def flush(self):
        from sqlalchemy.exc import IntegrityError

        raise IntegrityError(
            "INSERT INTO workspace_repositories",
            {},
            RuntimeError("duplicate primary key from concurrent initializer"),
        )

    async def scalar(self, statement):
        self.lookup_statement = statement
        return self.existing


def test_workspace_shared_repository_initialization_recovers_concurrent_insert():
    async def scenario():
        winner = WorkspaceRepository(
            id="workspace-shared-repo",
            name="Workspace shared repository",
            description="Created by the competing API worker.",
            scope="workspace",
            agent_ids=[],
        )
        session = _WorkspaceRepositoryInsertRaceSession(winner)

        recovered = await main._get_or_create_workspace_shared_repository(session)

        assert recovered is winner
        assert session.added.id == "workspace-shared-repo"
        assert session.savepoint_rolled_back is True
        assert session.lookup_statement is not None

    asyncio.run(scenario())


def test_workspace_shared_repository_id_collision_with_private_scope_is_rejected():
    async def scenario():
        conflicting = WorkspaceRepository(
            id="workspace-shared-repo",
            name="Unexpected private repository",
            description="The fixed singleton ID is already occupied.",
            scope="agent",
            owner_agent_id="other-agent",
            agent_ids=["other-agent"],
        )
        session = _WorkspaceRepositoryInsertRaceSession(conflicting)

        with pytest.raises(HTTPException) as issue:
            await main._get_or_create_workspace_shared_repository(session)

        assert issue.value.status_code == 409
        assert "already in use" in issue.value.detail
        assert session.savepoint_rolled_back is True

    asyncio.run(scenario())
