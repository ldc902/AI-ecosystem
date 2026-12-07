import asyncio
import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm import LLMService, ProviderRuntime
from app.models import Agent, AgentExecution, Provider, RunRecord
from app.schemas import RunCreate
from app.security import decrypt_secret


class AgentOrchestrator:
    def __init__(self, llm: LLMService | None = None, max_concurrent_calls: int = 4):
        self.llm = llm or LLMService()
        self._llm_semaphore = asyncio.Semaphore(max(1, max_concurrent_calls))

    async def execute(self, session: AsyncSession, request: RunCreate) -> RunRecord:
        query = select(Agent).where(Agent.enabled.is_(True)).order_by(Agent.created_at.asc())
        if request.agent_ids is not None:
            query = query.where(Agent.id.in_(request.agent_ids))

        fetched_agents = list((await session.scalars(query)).all())
        if not fetched_agents:
            raise ValueError("Create or enable at least one agent before starting a run.")

        if request.agent_ids is not None:
            by_id = {agent.id: agent for agent in fetched_agents}
            if set(by_id) != set(request.agent_ids):
                raise ValueError("One or more selected agents do not exist or are disabled.")
            # Preserve the caller's order: it defines the hand-off chain and synthesis chair.
            agents = [by_id[agent_id] for agent_id in request.agent_ids]
        else:
            agents = fetched_agents

        if len(agents) > 12:
            raise ValueError("A run can include at most 12 agents.")

        provider_types = {agent.model.split("/", 1)[0] for agent in agents}
        provider_rows = list(
            (
                await session.scalars(
                    select(Provider).where(
                        Provider.enabled.is_(True),
                        Provider.provider_type.in_(provider_types),
                    )
                )
            ).all()
        )
        providers: dict[str, ProviderRuntime] = {}
        for row in provider_rows:
            providers[row.provider_type] = ProviderRuntime(
                provider_type=row.provider_type,
                api_base=row.api_base,
                api_key=decrypt_secret(row.api_key_encrypted),
                enabled=row.enabled,
            )

        run = RunRecord(prompt=request.prompt, strategy=request.strategy, status="running")
        session.add(run)
        await session.commit()
        await session.refresh(run)

        def provider_for(agent: Agent) -> ProviderRuntime | None:
            return providers.get(agent.model.split("/", 1)[0])

        def summarize_input(actual_prompt: str, context: list[tuple[str, str]] | None) -> str:
            if not context:
                return actual_prompt[:2000]
            contributor_names = ", ".join(
                " ".join(str(name).split())[:48] or "Unnamed agent"
                for name, _ in context
            )
            context_note = f"[Prior context from: {contributor_names}]\\n"
            return (context_note + actual_prompt)[:2000]

        async def invoke(agent, phase, context=None, prompt=None, system_prompt=None):
            started = time.perf_counter()
            actual_prompt = prompt if prompt is not None else request.prompt
            try:
                async with self._llm_semaphore:
                    output = await self.llm.complete(
                        agent=agent,
                        provider=provider_for(agent),
                        prompt=actual_prompt,
                        context=context,
                        max_tokens=request.max_tokens,
                        system_prompt_override=system_prompt,
                    )
                step = AgentExecution(
                    run_id=run.id,
                    agent_id=agent.id,
                    agent_name=agent.name,
                    model=agent.model,
                    phase=phase,
                    status="completed",
                    input_summary=summarize_input(actual_prompt, context),
                    output=output,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
                return step, output
            except Exception as exc:
                step = AgentExecution(
                    run_id=run.id,
                    agent_id=agent.id,
                    agent_name=agent.name,
                    model=agent.model,
                    phase=phase,
                    status="failed",
                    input_summary=summarize_input(actual_prompt, context),
                    error=str(exc)[:500],
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
                return step, None

        def combine_outputs(outputs: list[tuple[str, str]]) -> str | None:
            if not outputs:
                return None
            return "\n\n".join(f"## {name}\n{output}" for name, output in outputs)

        steps: list[AgentExecution] = []
        outputs: list[tuple[str, str]] = []
        try:
            if request.strategy == "sequential":
                for agent in agents:
                    step, output = await invoke(agent, "work", list(outputs))
                    steps.append(step)
                    if output:
                        outputs.append((agent.name, output))
            else:
                results = await asyncio.gather(*(invoke(agent, "work") for agent in agents))
                for step, output in results:
                    steps.append(step)
                    if output:
                        outputs.append((step.agent_name, output))

            final_result = None
            if request.strategy == "consensus" and outputs:
                chair = agents[0]
                synthesis_prompt = (
                    "Produce one clear, evidence-aware answer to the original user request. "
                    "Compare the collaborating agents' conclusions, resolve disagreements, and call out "
                    "material uncertainty. Do not merely concatenate their answers.\n\nOriginal request:\n"
                    + request.prompt
                )
                synthesis_system = (
                    chair.system_prompt
                    + "\n\nYou are also the synthesis chair for a multi-agent team. "
                    "Evaluate each contribution independently and return a coherent final answer."
                )
                synthesis_step, synthesis = await invoke(
                    chair,
                    "synthesis",
                    context=outputs,
                    prompt=synthesis_prompt,
                    system_prompt=synthesis_system,
                )
                steps.append(synthesis_step)
                final_result = synthesis or combine_outputs(outputs)
            elif request.strategy == "sequential" and outputs:
                final_result = outputs[-1][1]
            elif outputs:
                final_result = combine_outputs(outputs)

            session.add_all(steps)
            run.result = final_result
            if not final_result:
                run.status = "failed"
            elif any(step.status == "failed" for step in steps):
                run.status = "partial"
            else:
                run.status = "completed"
            run.completed_at = datetime.now(timezone.utc)
            await session.commit()
        except asyncio.CancelledError:
            await self._mark_run_terminal(session, run.id, "cancelled")
            raise
        except Exception:
            await self._mark_run_terminal(session, run.id, "failed")
            raise

        await session.refresh(run, attribute_names=["steps"])
        return run

    @staticmethod
    async def _mark_run_terminal(session: AsyncSession, run_id: str, status: str) -> None:
        try:
            await session.rollback()
            persisted_run = await session.get(RunRecord, run_id)
            if persisted_run is not None:
                persisted_run.status = status
                persisted_run.completed_at = datetime.now(timezone.utc)
                await session.commit()
        except Exception:
            await session.rollback()
