"""Explicit model-provider preflight and bounded latency benchmark.

Run from the backend directory with:
    python -m app.provider_preflight [--agent-id AGENT_ID]
    python -m app.provider_preflight --agent-id AGENT_ID --warmup-runs 1 --runs 5

The default performs one tool-free model completion. Benchmark mode optionally
runs warm-ups, then reports latency statistics for measured completions. Both
modes are operator-invoked and excluded from the normal readiness route.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import math
import time
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import SessionLocal
from app.llm import LLMService, ProviderRuntime
from app.models import Agent, Provider
from app.security import decrypt_secret

logger = logging.getLogger(__name__)

PROBE_PROMPT = "Reply with exactly: ECOSYSTEM_PROVIDER_OK"
PROBE_SYSTEM_PROMPT = (
    "You are performing a one-request provider connectivity check. "
    "Return the requested marker exactly. Do not call tools or take external actions."
)
PROBE_MAX_TOKENS = 32


def _provider_prefix(model: str | None) -> str:
    return str(model or "").strip().split("/", 1)[0]


async def run_provider_preflight(
    session: AsyncSession,
    *,
    agent_id: str | None = None,
    llm_service: Any | None = None,
) -> dict[str, Any]:
    """Run one read-only model inference and return metadata without secrets."""
    normalized_agent_id = str(agent_id or "").strip() or None
    if normalized_agent_id:
        agent = await session.scalar(
            select(Agent).where(
                Agent.id == normalized_agent_id,
                Agent.enabled.is_(True),
            )
        )
        if agent is None:
            return {
                "status": "failed",
                "code": "agent_not_found_or_disabled",
                "message": "The requested agent does not exist or is disabled.",
            }
        agents = [agent]
    else:
        agents = list((await session.scalars(
            select(Agent)
            .where(Agent.enabled.is_(True))
            .order_by(Agent.id.asc())
        )).all())
        if not agents:
            return {
                "status": "failed",
                "code": "no_enabled_agent",
                "message": "Create or enable an agent before running the provider preflight.",
            }

    provider_rows = list((await session.scalars(
        select(Provider).where(Provider.enabled.is_(True))
    )).all())
    providers = {str(item.provider_type): item for item in provider_rows}

    agent = None
    provider_row = None
    for candidate in agents:
        candidate_provider = providers.get(_provider_prefix(candidate.model))
        if candidate_provider is not None:
            agent = candidate
            provider_row = candidate_provider
            break

    if agent is None or provider_row is None:
        selected = agents[0]
        return {
            "status": "failed",
            "code": "no_enabled_matching_provider",
            "agent_id": selected.id,
            "agent_name": selected.name,
            "model": selected.model,
            "provider_type": _provider_prefix(selected.model),
            "message": (
                "No enabled provider matches the selected agent's model prefix. "
                "Configure the matching provider and run the preflight again."
            ),
        }

    provider_type = str(provider_row.provider_type or "").strip().lower()
    is_ollama = provider_type.lower() == "ollama"
    api_key = None
    if provider_row.api_key_encrypted:
        try:
            api_key = decrypt_secret(provider_row.api_key_encrypted)
        except Exception as exc:
            logger.warning(
                "Provider preflight could not decrypt credentials for %s (%s)",
                provider_type,
                exc.__class__.__name__,
            )
            return {
                "status": "failed",
                "code": "provider_credential_unreadable",
                "agent_id": agent.id,
                "agent_name": agent.name,
                "model": agent.model,
                "provider_type": provider_type,
                "message": (
                    "The selected provider credential could not be decrypted. "
                    "Check ENCRYPTION_KEY and re-save the provider credential."
                ),
            }

    if is_ollama:
        if not str(provider_row.api_base or "").strip():
            return {
                "status": "failed",
                "code": "ollama_base_url_missing",
                "agent_id": agent.id,
                "agent_name": agent.name,
                "model": agent.model,
                "provider_type": provider_type,
                "message": "Set the Ollama provider API base URL before running the preflight.",
            }
    elif not api_key:
        return {
            "status": "failed",
            "code": "provider_credential_missing",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
            "provider_type": provider_type,
            "message": "The selected provider has no decryptable API credential.",
        }

    runtime = ProviderRuntime(
        provider_type=provider_type,
        api_base=provider_row.api_base,
        api_key=api_key,
        enabled=True,
    )
    service = llm_service or LLMService()
    started = time.perf_counter()
    try:
        response = await service.complete(
            agent=agent,
            provider=runtime,
            prompt=PROBE_PROMPT,
            context=[],
            max_tokens=PROBE_MAX_TOKENS,
            system_prompt_override=PROBE_SYSTEM_PROMPT,
        )
    except Exception as exc:
        logger.warning(
            "Provider preflight inference failed for %s (%s)",
            agent.model,
            exc.__class__.__name__,
        )
        return {
            "status": "failed",
            "code": "provider_inference_failed",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
            "provider_type": provider_type,
            "message": (
                "The provider did not complete the smoke-test request. Check its "
                "API base URL, credential, account quota, model availability, and "
                "application logs. No credential or raw provider response is shown."
            ),
        }

    elapsed_ms = round((time.perf_counter() - started) * 1000)
    output = str(response or "").strip()
    if not output:
        return {
            "status": "failed",
            "code": "empty_provider_response",
            "agent_id": agent.id,
            "agent_name": agent.name,
            "model": agent.model,
            "provider_type": provider_type,
            "message": "The provider returned no visible text for the smoke-test request.",
        }

    return {
        "status": "passed",
        "code": "provider_inference_succeeded",
        "agent_id": agent.id,
        "agent_name": agent.name,
        "model": agent.model,
        "provider_type": provider_type,
        "latency_ms": elapsed_ms,
        "marker_confirmed": "ECOSYSTEM_PROVIDER_OK" in output,
        "message": (
            "One tool-free model request completed successfully. This verifies the "
            "selected provider and model only; it does not validate every agent, "
            "connected tool, workflow, or production deployment."
        ),
    }



async def run_provider_preflight_benchmark(
    session: AsyncSession,
    *,
    agent_id: str | None = None,
    runs: int = 5,
    warmup_runs: int = 1,
    llm_service: Any | None = None,
) -> dict[str, Any]:
    """Measure repeated tool-free inference latency without changing stored data.

    Warm-up requests are reported separately and excluded from measured
    statistics. The function stops on the first failed request and never
    exposes a provider response or credential.
    """
    if type(runs) is not int or not 1 <= runs <= 20:
        raise ValueError("runs must be an integer from 1 to 20.")
    if type(warmup_runs) is not int or not 0 <= warmup_runs <= 5:
        raise ValueError("warmup_runs must be an integer from 0 to 5.")

    service = llm_service or LLMService()
    warmup_latencies: list[int] = []
    measured_latencies: list[int] = []
    measured_marker_confirmations: list[bool] = []

    for index in range(warmup_runs):
        result = await run_provider_preflight(
            session,
            agent_id=agent_id,
            llm_service=service,
        )
        if result.get("status") != "passed":
            return {
                "status": "failed",
                "code": result.get("code", "provider_benchmark_warmup_failed"),
                "phase": "warmup",
                "warmup_runs_requested": warmup_runs,
                "warmup_runs_completed": len(warmup_latencies),
                "measured_runs_requested": runs,
                "measured_runs_completed": 0,
                "warmup_latencies_ms": warmup_latencies,
                "measured_latencies_ms": measured_latencies,
                "last_result": result,
                "message": "A warm-up inference failed; measured benchmarking was not started.",
            }
        warmup_latencies.append(int(result["latency_ms"]))

    last_result: dict[str, Any] = {}
    for _ in range(runs):
        last_result = await run_provider_preflight(
            session,
            agent_id=agent_id,
            llm_service=service,
        )
        if last_result.get("status") != "passed":
            return {
                "status": "failed",
                "code": last_result.get("code", "provider_benchmark_measurement_failed"),
                "phase": "measurement",
                "agent_id": last_result.get("agent_id"),
                "agent_name": last_result.get("agent_name"),
                "model": last_result.get("model"),
                "provider_type": last_result.get("provider_type"),
                "warmup_runs_requested": warmup_runs,
                "warmup_runs_completed": len(warmup_latencies),
                "measured_runs_requested": runs,
                "measured_runs_completed": len(measured_latencies),
                "warmup_latencies_ms": warmup_latencies,
                "measured_latencies_ms": measured_latencies,
                "last_result": last_result,
                "message": "A measured inference failed; later samples were not attempted.",
            }
        measured_latencies.append(int(last_result["latency_ms"]))
        measured_marker_confirmations.append(bool(last_result.get("marker_confirmed")))

    ordered = sorted(measured_latencies)
    p95_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {
        "status": "passed",
        "code": "provider_benchmark_succeeded",
        "agent_id": last_result.get("agent_id"),
        "agent_name": last_result.get("agent_name"),
        "model": last_result.get("model"),
        "provider_type": last_result.get("provider_type"),
        "marker_confirmed": all(measured_marker_confirmations),
        "warmup_runs_completed": len(warmup_latencies),
        "warmup_latencies_ms": warmup_latencies,
        "measured_runs_completed": len(measured_latencies),
        "measured_latencies_ms": measured_latencies,
        "min_latency_ms": ordered[0],
        "median_latency_ms": median(ordered),
        "p95_latency_ms": ordered[p95_index],
        "max_latency_ms": ordered[-1],
        "message": (
            "All measured tool-free model requests completed. Warm-up samples are excluded "
            "from the statistics. Timing covers provider inference only; this command does "
            "not force model unload/reload, guarantee a cold start, or validate full agent tasks."
        ),
    }


async def _run_cli(
    agent_id: str | None,
    *,
    runs: int = 1,
    warmup_runs: int = 0,
) -> int:
    async with SessionLocal() as session:
        if runs == 1 and warmup_runs == 0:
            result = await run_provider_preflight(session, agent_id=agent_id)
        else:
            result = await run_provider_preflight_benchmark(
                session,
                agent_id=agent_id,
                runs=runs,
                warmup_runs=warmup_runs,
            )
    import json

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result.get("status") == "passed" else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run one provider check or a bounded repeated latency benchmark."
    )
    parser.add_argument(
        "--agent-id",
        help="Enabled agent to test. Without this option, the first enabled agent "
        "with a matching enabled provider is selected.",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=1,
        help="Measured inference requests (1-20); default preserves the single-request check.",
    )
    parser.add_argument(
        "--warmup-runs",
        type=int,
        default=0,
        help="Warm-up requests excluded from statistics (0-5); each still calls the provider.",
    )
    args = parser.parse_args()
    if not 1 <= args.runs <= 20:
        parser.error("--runs must be between 1 and 20.")
    if not 0 <= args.warmup_runs <= 5:
        parser.error("--warmup-runs must be between 0 and 5.")
    return asyncio.run(
        _run_cli(args.agent_id, runs=args.runs, warmup_runs=args.warmup_runs)
    )


if __name__ == "__main__":
    raise SystemExit(main())
