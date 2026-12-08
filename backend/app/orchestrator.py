import asyncio
import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.llm import LLMService, ProviderRuntime
from app.models import Agent, AgentExecution, Provider, RunRecord
from app.schemas import RunCreate
from app.security import decrypt_secret
from app.web_research import TavilyWebSearch, WebResearchResult, WebSource


class AgentOrchestrator:
    def __init__(
        self,
        llm: LLMService | None = None,
        max_concurrent_calls: int = 4,
        web_searcher: TavilyWebSearch | None = None,
    ):
        self.llm = llm or LLMService()
        self.web_searcher = web_searcher or TavilyWebSearch(settings.tavily_api_key)
        self._llm_semaphore = asyncio.Semaphore(max(1, max_concurrent_calls))
        self._web_semaphore = asyncio.Semaphore(max(1, min(max_concurrent_calls, 3)))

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

        def summarize_input(
            actual_prompt: str,
            context: list[tuple[str, str]] | None,
            web_evidence: list[WebSource] | None,
            web_search_status: str | None,
            web_queries: list[str],
            research_notes: list[str],
        ) -> str:
            parts: list[str] = []
            if request.web_search:
                parts.append(f"Agent research status: {web_search_status or 'No search was performed.'}")
                if web_queries:
                    parts.append("Agent-planned search queries:")
                    for index, query_text in enumerate(web_queries, start=1):
                        parts.append(f"{index}. {query_text[:500]}")
                if research_notes:
                    parts.append("Agent research decisions:")
                    for note in research_notes:
                        parts.append(f"- {note[:600]}")
                if web_evidence:
                    parts.append("Sources retrieved for this agent:")
                    for source in web_evidence:
                        parts.append(
                            f"- [{source.source_id}] {source.title[:120]} — {source.url[:350]}"
                        )
            else:
                parts.append("Web research: disabled for this run.")
            if context:
                contributor_names = ", ".join(
                    " ".join(str(name).split())[:48] or "Unnamed agent"
                    for name, _ in context
                )
                parts.append(f"Prior context from: {contributor_names}")
            parts.append("Agent task: " + actual_prompt[:1200])
            return "\n".join(parts)[:6000]

        web_sources_by_agent: dict[str, list[WebSource]] = {}

        def synthesis_sources(
            sources_by_agent: dict[str, list[WebSource]],
            limit: int = 24,
        ) -> list[WebSource]:
            # Round-robin across agents so the synthesis chair does not see
            # only the first agent's evidence when the team is large.
            selected: list[WebSource] = []
            seen_urls: set[str] = set()
            depth = max((len(items) for items in sources_by_agent.values()), default=0)
            for source_index in range(depth):
                for agent_sources in sources_by_agent.values():
                    if source_index >= len(agent_sources):
                        continue
                    source = agent_sources[source_index]
                    normalized_url = source.url.rstrip("/").lower()
                    if normalized_url in seen_urls:
                        continue
                    seen_urls.add(normalized_url)
                    selected.append(source)
                    if len(selected) >= limit:
                        return selected
            return selected

        def make_search_query(agent: Agent, actual_prompt: str) -> str:
            task_text = " ".join(str(actual_prompt).split())[:1000]
            specialist_focus = " ".join(
                part for part in (agent.role, agent.description or "") if part
            )
            specialist_focus = " ".join(specialist_focus.split())[:300]
            research_instructions = " ".join(
                str(getattr(agent, "research_instructions", "") or "").split()
            )[:300]
            query_parts = [task_text, f"Specialist research focus: {specialist_focus}"]
            if research_instructions:
                query_parts.append(f"Research guidance: {research_instructions}")
            return "\n".join(query_parts)[:1800]

        async def invoke(agent, phase, context=None, prompt=None, system_prompt=None):
            started = time.perf_counter()
            actual_prompt = prompt if prompt is not None else request.prompt
            web_evidence: list[WebSource] = []
            web_queries: list[str] = []
            research_notes: list[str] = []
            web_search_status: str | None = None

            if request.web_search and phase == "work":
                if not getattr(agent, "web_research_enabled", True):
                    web_search_status = "Web research is disabled in this agent's individual profile."
                else:
                    max_searches = max(
                        1,
                        min(4, int(getattr(agent, "max_research_searches", 1) or 1)),
                    )
                    total_credits = 0
                    planner = getattr(self.llm, "plan_research", None)
                    seen_urls: set[str] = set()

                    for search_index in range(max_searches):
                        query_text: str | None = None
                        if planner is None:
                            # Compatibility fallback for simple LLM adapters: one role-scoped search.
                            if search_index == 0:
                                query_text = make_search_query(agent, actual_prompt)
                            else:
                                break
                        else:
                            try:
                                async with self._llm_semaphore:
                                    decision = await planner(
                                        agent=agent,
                                        provider=provider_for(agent),
                                        prompt=actual_prompt,
                                        previous_queries=list(web_queries),
                                        web_evidence=list(web_evidence),
                                        context=context,
                                        max_tokens=512,
                                    )
                                decision_rationale = " ".join(
                                    str(getattr(decision, "rationale", "") or "").split()
                                )[:500]
                                decision_stops = bool(getattr(decision, "stop", False))
                                if decision_rationale:
                                    research_notes.append(
                                        ("Stop: " if decision_stops else "Continue: ")
                                        + decision_rationale
                                    )
                                if decision_stops:
                                    break
                                query_text = getattr(decision, "query", None)
                            except Exception:
                                if not web_queries:
                                    # Keep the task useful if the model cannot create its first plan.
                                    query_text = make_search_query(agent, actual_prompt)
                                    research_notes.append(
                                        "Used one deterministic fallback query because the model planner failed."
                                    )
                                    web_search_status = (
                                        "The agent's research planner failed; one bounded fallback search was used."
                                    )
                                else:
                                    web_search_status = (
                                        "The agent stopped its research loop after a planning error; "
                                        "previously retrieved evidence was retained."
                                    )
                                    break

                        query_text = " ".join(str(query_text or "").split())[:1800]
                        if not query_text or query_text.casefold() in {
                            item.casefold() for item in web_queries
                        }:
                            research_notes.append(
                                "Stopped because the planner produced an empty or repeated query."
                            )
                            break

                        web_queries.append(query_text)
                        try:
                            async with self._web_semaphore:
                                research_result = await self.web_searcher.search(
                                    query_text,
                                    source_prefix=f"{agent.name[:14]}-{agent.id[:8]}-R{search_index + 1}",
                                )
                        except Exception:
                            web_search_status = (
                                "The search provider failed during this agent's research loop; "
                                "previously retrieved evidence was retained."
                            )
                            break

                        if research_result.credits_used is not None:
                            total_credits += research_result.credits_used
                        for source in research_result.sources:
                            normalized_url = source.url.rstrip("/").lower()
                            if normalized_url not in seen_urls:
                                seen_urls.add(normalized_url)
                                web_evidence.append(source)
                                web_sources_by_agent.setdefault(agent.id, []).append(source)
                        if not research_result.sources:
                            web_search_status = research_result.error or (
                                "The search returned no usable sources; this agent stopped its research loop."
                            )
                            break

                    if web_evidence:
                        web_search_status = (
                            f"This agent independently planned {len(web_queries)} of {max_searches} allowed search iteration(s), "
                            f"retrieving {len(web_evidence)} distinct source(s) with Tavily"
                            + (f"; {total_credits} search credit(s) reported." if total_credits else ".")
                        )
                    elif web_queries and not web_search_status:
                        web_search_status = "The agent searched but no usable page content was retrieved."
                    elif not web_search_status:
                        web_search_status = "The agent decided that no web search was needed."

            elif request.web_search and phase == "synthesis":
                web_evidence = synthesis_sources(web_sources_by_agent)
                web_search_status = (
                    f"Synthesis is using {len(web_evidence)} source(s) gathered by the agents; "
                    "no additional search was run."
                )
            elif not request.web_search:
                web_search_status = "Web research was disabled for this run."

            try:
                async with self._llm_semaphore:
                    output = await self.llm.complete(
                        agent=agent,
                        provider=provider_for(agent),
                        prompt=actual_prompt,
                        context=context,
                        max_tokens=request.max_tokens,
                        system_prompt_override=system_prompt,
                        web_evidence=web_evidence or None,
                        web_search_status=web_search_status,
                    )
                step = AgentExecution(
                    run_id=run.id,
                    agent_id=agent.id,
                    agent_name=agent.name,
                    model=agent.model,
                    phase=phase,
                    status="completed",
                    input_summary=summarize_input(
                        actual_prompt, context, web_evidence, web_search_status, web_queries,
                        research_notes,
                    ),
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
                    input_summary=summarize_input(
                        actual_prompt, context, web_evidence, web_search_status, web_queries,
                        research_notes,
                    ),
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
