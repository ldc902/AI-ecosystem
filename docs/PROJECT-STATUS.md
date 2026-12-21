# Project status — 2026-12-21

## Working baseline

- Working branch: `eco44`.
- Branch origin: `main` at commit `1f651e366f965f7bf3f6db3fb6b3c4321a549695`.
- The branch was created directly from that main head.
- The latest main CI run visible during review was run `50702743177` for commit `1f651e366f965f7bf3f6db3fb6b3c4321a549695`; it completed successfully on 2026-12-21.
- The main head includes 64 Alembic revision files and a large backend test suite. The repository's latest main commit removed the former `docs/PROGRESS.md`; this file is the new single current-state snapshot, not a restoration of the deleted historical log.

## Current implementation state

| Area | State | Notes |
|---|---|---|
| General-purpose agent kernel | Implemented | Universal operating contract, capability discovery, mandatory planning, structured plans and evidence-based verification. |
| Workflow graph/orchestrator | Implemented | DAG execution, independent source nodes, upstream handoffs, resumable checkpoints and execution leases. |
| Core agents and delegation | Implemented | Parent/child specialist lifecycle, bounded spawning, dependency-aware work units, private child memory and repositories. |
| Session and workflow memory | Implemented | Private agent memory and participant-scoped workflow memory, bounded relevance-based recall and history. |
| Data repositories | Implemented | Agent-private, group, workspace and user-shared scopes, plus shared-file version history. |
| Monetization workflow | Implemented | Opportunity discovery/assessment, owner-qualified proposal preparation, exact-draft approval, manual submission handoff, delivery/invoice tracking and signed, idempotent verified-payout ledger. |
| Tools repository | Implemented | MCP/OpenAPI/native integrations with per-agent read/write operation grants. |
| Supervised review | Implemented | Independent reviewer, revision routing, reviewer retry and explicit user approval. |
| Runtime deployment | Implemented in Compose | PostgreSQL, API, frontend, sandbox, browser proxy/worker and optional Ollama profile. |
| Operator visibility | Added on `eco44` | Readiness endpoint reports migration status and safe counts for agents, providers, tools and repositories. |

## Work completed on eco44

1. Added an operational kernel-readiness service and `GET /api/v1/readiness`. It checks the live database connection and compares the applied Alembic revision set with the checkout's actual migration heads.
2. The readiness response reports whether the service is healthy and whether agent execution is configured. It includes sanitized counts for enabled agents, configured model providers, connected integrations, private/shared repositories, and workflow mode/auto-spawn state. It does not reveal secrets, prompts, URLs or repository contents.
3. Added unit coverage for stale migrations, missing agent/provider configuration, full subsystem reporting, unknown workflow modes and database failure.
4. Added a root quick-start README and an architecture/owner-requirement map. The owner directive was preserved.
5. Added `eco44` to the CI push-branch matrix so future pushes on this branch receive the repository's full affected-component validation.

## Remaining before production operation

- Configure real model-provider credentials or a local Ollama model.
- Configure the required external MCP/OpenAPI/OAuth services and per-agent operation grants.
- Set strong production secrets, HTTPS/reverse-proxy policy, exact CORS origins and durable backup/restore procedures.
- Run the full CI workflow on `eco44` and perform environment-specific end-to-end checks with real integrations.
- Confirm resource sizing, concurrency, queue recovery and operational monitoring under representative workloads.

## Documentation hygiene

The former progress log was already deleted on `main` before this branch was created. No historical progress files were carried forward or duplicated. Current project status is recorded only in this file; the owner's instruction file remains intact.
