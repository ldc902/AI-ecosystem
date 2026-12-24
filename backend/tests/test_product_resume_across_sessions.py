import asyncio
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Agent, AgentMemoryEntry, AgentToolAction, Base, WorkspaceProduct
from app.orchestrator import AgentOrchestrator
from app.schemas import RunCreate


def _agent(agent_id: str, name: str) -> Agent:
    return Agent(
        id=agent_id,
        name=name,
        model="openai/gpt-4o-mini",
        system_prompt="You are a reliable autonomous specialist.",
        query="Handle the supplied task.",
    )


class CrossSessionProductResumeLLM:
    """Drive two separate agent runs to verify prior-receipt recovery and stale-check repair."""

    def __init__(self):
        self.phase = 1
        self.turn = 0
        self.initial_revision = None
        self.current_revision = None
        self.observed_receipt = None
        self.observed_history = None
        self.tool_names_by_phase = {1: [], 2: []}

    def begin_resume_run(self):
        self.phase = 2
        self.turn = 0

    @staticmethod
    def result(call_or_calls):
        calls = call_or_calls if isinstance(call_or_calls, list) else [call_or_calls]
        return {
            "tool_calls": calls,
            "assistant_message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": call["id"],
                    "type": "function",
                    "function": {
                        "name": call["name"],
                        "arguments": call["arguments"],
                    },
                } for call in calls],
            },
        }

    @staticmethod
    def outputs(kwargs):
        return [
            (item.get("tool_call_id"), json.loads(item["content"]))
            for item in kwargs.get("tool_history", [])
            if item.get("role") == "tool"
        ]

    @staticmethod
    def output_for(outputs, call_id):
        return next(payload for recorded_id, payload in outputs if recorded_id == call_id)

    async def complete_with_tools(self, **kwargs):
        self.turn += 1
        tool_names = {
            item["function"]["name"] for item in kwargs.get("tools", [])
        }
        self.tool_names_by_phase[self.phase].append(tool_names)
        outputs = self.outputs(kwargs)

        required_tools = {
            "search_agent_private_memory",
            "search_workflow_memory",
            "list_workspace_products",
            "create_or_update_workspace_product",
            "get_workspace_product_check_history",
            "run_workspace_product_check",
        }
        assert required_tools.issubset(tool_names)

        if self.phase == 1:
            if self.turn == 1:
                return self.result({
                    "id": "create-owned-resumable-widget",
                    "name": "create_or_update_workspace_product",
                    "arguments": json.dumps({
                        "name": "Resumable Widget",
                        "description": "A small JavaScript product used to verify cross-session recovery.",
                        "files": {
                            "app.js": "export const version = 'one';\nconsole.log(version);\n",
                            "README.md": "# Resumable Widget\n",
                        },
                    }),
                })

            if self.turn == 2:
                created = self.output_for(outputs, "create-owned-resumable-widget")
                assert created["success"] is True
                return self.result({
                    "id": "initial-resume-widget-check",
                    "name": "run_workspace_product_check",
                    "arguments": json.dumps({
                        "product_id": created["product_id"],
                        "action": "node_check",
                        "path": "app.js",
                    }),
                })

            if self.turn == 3:
                checked = self.output_for(outputs, "initial-resume-widget-check")
                assert checked["status"] == "passed"
                self.initial_revision = checked["artifact_revision_sha256"]
                return {
                    "tool_calls": [],
                    "content": "The initial widget revision was saved and its Node check passed.",
                    "assistant_message": {
                        "role": "assistant",
                        "content": "Initial product revision saved and verified.",
                    },
                }

            raise AssertionError(f"Unexpected initial-run turn: {self.turn}")

        if self.turn == 1:
            return self.result([
                {
                    "id": "find-prior-verification-receipt",
                    "name": "search_workflow_memory",
                    "arguments": json.dumps({
                        "query": "Resumable Widget product verification revision sha256 node_check",
                        "limit": 5,
                    }),
                },
                {
                    "id": "find-own-product-private-history",
                    "name": "search_agent_private_memory",
                    "arguments": json.dumps({
                        "query": "Resumable Widget",
                    }),
                },
                {
                    "id": "list-my-private-products",
                    "name": "list_workspace_products",
                    "arguments": json.dumps({"limit": 20}),
                },
            ])

        if self.turn == 2:
            search = self.output_for(outputs, "find-prior-verification-receipt")
            private = self.output_for(outputs, "find-own-product-private-history")
            listing = self.output_for(outputs, "list-my-private-products")
            assert search["match_count"] >= 1
            self.observed_receipt = json.dumps(search)
            assert self.initial_revision in self.observed_receipt
            assert private["found"] is True
            own_products = listing["products"]
            matching_products = [
                item for item in own_products if item["name"] == "Resumable Widget"
            ]
            assert len(matching_products) == 1
            assert all(item["created_by_agent"] == kwargs["agent"].name for item in own_products)
            product_id = matching_products[0]["id"]
            self.product_id = product_id
            matching_private_records = [
                item for item in private.get("product_records", [])
                if item.get("product_id") == product_id
            ]
            assert len(matching_private_records) == 1
            assert matching_private_records[0]["product_name"] == "Resumable Widget"
            assert matching_private_records[0]["revision_sha256"] == self.initial_revision
            assert "OUTSIDER_PRIVATE_MEMORY_SENTINEL" not in private["memory"]
            assert "outsider-private-widget" not in private["memory"]
            assert "outsider-private-widget" not in json.dumps(private.get("product_records", []))
            return self.result({
                "id": "revise-widget-in-resumed-session",
                "name": "create_or_update_workspace_product",
                "arguments": json.dumps({
                    "product_id": product_id,
                    "name": "Resumable Widget",
                    "description": "The revised widget after resuming work in a new session.",
                    "files": {
                        "app.js": (
                            "export const version = 'two';\n"
                            "export const label = 'resumed';\n"
                            "console.log(label);\n"
                        ),
                    },
                }),
            })

        if self.turn == 3:
            revised = self.output_for(outputs, "revise-widget-in-resumed-session")
            assert revised["success"] is True
            return self.result({
                "id": "inspect-prior-widget-checks",
                "name": "get_workspace_product_check_history",
                "arguments": json.dumps({"product_id": self.product_id, "limit": 20}),
            })

        if self.turn == 4:
            history = self.output_for(outputs, "inspect-prior-widget-checks")
            assert history["check_count"] == 1
            prior = history["checks"][0]
            assert prior["artifact_revision_sha256"] == self.initial_revision
            assert prior["matches_current_revision"] is False
            self.observed_history = history
            # Tool calls in a single batch are dispatched in order, so the
            # following history read observes the just-recorded check result.
            return self.result([
                {
                    "id": "rerun-stale-widget-check",
                    "name": "run_workspace_product_check",
                    "arguments": json.dumps({
                        "product_id": self.product_id,
                        "action": "node_check",
                        "path": "app.js",
                    }),
                },
                {
                    "id": "confirm-resumed-widget-check",
                    "name": "get_workspace_product_check_history",
                    "arguments": json.dumps({"product_id": self.product_id, "limit": 20}),
                },
            ])

        if self.turn == 5:
            checked = self.output_for(outputs, "rerun-stale-widget-check")
            history = self.output_for(outputs, "confirm-resumed-widget-check")
            assert checked["status"] == "passed"
            assert checked["artifact_revision_sha256"] != self.initial_revision
            self.current_revision = checked["artifact_revision_sha256"]
            assert history["check_count"] == 2
            matching = [
                item for item in history["checks"]
                if item["matches_current_revision"] is True
            ]
            stale = [
                item for item in history["checks"]
                if item["matches_current_revision"] is False
            ]
            assert len(matching) == 1
            assert len(stale) == 1
            assert matching[0]["result_status"] == "passed"
            assert stale[0]["result_status"] == "passed"
            assert matching[0]["artifact_revision_sha256"] == self.current_revision
            assert stale[0]["artifact_revision_sha256"] == self.initial_revision
            return {
                "tool_calls": [],
                "content": (
                    "I recovered the earlier verification receipt, found my own saved widget, "
                    "detected that the revised source made the prior check stale, and reran "
                    "the Node check successfully for the current revision."
                ),
                "assistant_message": {
                    "role": "assistant",
                    "content": "Resumed product was reverified successfully.",
                },
            }

        raise AssertionError(f"Unexpected resumed-run turn: {self.turn}")


def test_agent_resumes_own_product_across_sessions_and_reruns_stale_verification(monkeypatch):
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        owner = _agent("resume-owner", "Resume Owner")
        outsider = _agent("resume-outsider", "Other Agent")
        outsider_product = WorkspaceProduct(
            id="outsider-private-widget",
            name="Other Agent Private Widget",
            description="Must not appear in the owner's private product list.",
            files={"app.js": "console.log('private');\n"},
            created_by_agent_id=outsider.id,
            created_by_agent_name=outsider.name,
        )
        sandbox_calls = []

        async def fake_product_sandbox(files, action, path):
            sandbox_calls.append({
                "files": dict(files),
                "action": action,
                "path": path,
            })
            return {
                "status": "passed",
                "exit_code": 0,
                "stdout": "Node.js syntax check passed.",
                "stderr": "",
                "duration_ms": 7,
                "action": action,
            }

        monkeypatch.setattr(
            "app.orchestrator.run_product_sandbox",
            fake_product_sandbox,
        )
        llm = CrossSessionProductResumeLLM()

        async with sessions() as session:
            session.add_all([owner, outsider, outsider_product])
            session.add(AgentMemoryEntry(
                id="outsider-prior-private-memory",
                agent_id=outsider.id,
                session_id="outsider-old-session",
                task="Resume Resumable Widget from an unrelated agent.",
                context_summary="OUTSIDER_PRIVATE_MEMORY_SENTINEL product_id=outsider-private-widget",
                response="OUTSIDER_PRIVATE_MEMORY_SENTINEL",
                status="completed",
            ))
            session.add(AgentToolAction(
                id="outsider-private-product-action",
                agent_id=outsider.id,
                agent_name=outsider.name,
                integration_id="internal-products",
                integration_name="Internal product workspace",
                tool_name="create_or_update_workspace_product",
                operation_id="create_or_update_workspace_product",
                http_method="LOCAL",
                path="/api/v1/products/outsider-private-widget",
                arguments={
                    "product_id": "outsider-private-widget",
                    "name": "Resumable Widget",
                },
                result=json.dumps({
                    "success": True,
                    "product_id": "outsider-private-widget",
                    "name": "Resumable Widget",
                }),
                status="executed",
            ))
            await session.commit()

            initial_run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=[owner.id],
                    agent_queries={
                        owner.id: "Create a JavaScript product widget and test its saved source with a Node check."
                    },
                    connections=[],
                    session_id="widget-build-session",
                    operating_mode="unsupervised",
                    allow_auto_spawn=False,
                ),
            )
            assert initial_run.status == "completed", initial_run.result
            assert llm.turn == 3
            assert llm.initial_revision is not None

            llm.begin_resume_run()
            resumed_run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    agent_ids=[owner.id],
                    agent_queries={
                        owner.id: (
                            "Update my existing saved JavaScript product widget while resuming work in a new session. "
                            "Compare prior verification evidence with the current files, and rerun the Node check if stale."
                        )
                    },
                    connections=[],
                    session_id="widget-resume-session",
                    operating_mode="unsupervised",
                    allow_auto_spawn=False,
                ),
            )
            assert resumed_run.status == "completed", resumed_run.result
            assert llm.turn == 5
            assert llm.observed_receipt is not None
            assert llm.initial_revision in llm.observed_receipt
            assert llm.current_revision is not None
            assert llm.current_revision != llm.initial_revision

            product = await session.get(WorkspaceProduct, llm.product_id)
            assert product is not None
            assert product.created_by_agent_id == owner.id
            assert product.run_id == resumed_run.id
            assert "version = 'two'" in product.files["app.js"]
            assert "version = 'one'" not in product.files["app.js"]
            assert product.files["README.md"] == "# Resumable Widget\n"

            assert len(sandbox_calls) == 2
            assert "version = 'one'" in sandbox_calls[0]["files"]["app.js"]
            assert "version = 'two'" in sandbox_calls[1]["files"]["app.js"]

            checks = list((await session.scalars(
                select(AgentToolAction)
                .where(
                    AgentToolAction.agent_id == owner.id,
                    AgentToolAction.tool_name == "run_workspace_product_check",
                )
                .order_by(AgentToolAction.created_at.asc(), AgentToolAction.id.asc())
            )).all())
            assert len(checks) == 2
            assert all(item.status == "executed" for item in checks)
            saved_digests = [
                item.arguments["artifact_revision_sha256"] for item in checks
            ]
            assert saved_digests == [llm.initial_revision, llm.current_revision]

            outsider_visible = list((await session.scalars(
                select(WorkspaceProduct).where(
                    WorkspaceProduct.created_by_agent_id == owner.id
                )
            )).all())
            assert all(item.id != outsider_product.id for item in outsider_visible)

        await engine.dispose()

    asyncio.run(scenario())
