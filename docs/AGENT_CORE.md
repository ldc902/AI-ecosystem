# Agent core

The runtime extends the existing workflow orchestrator with three durable primitives:

- **Private working memory:** each agent stores a bounded history of its task, upstream context, result, and outcome. Only that agent's runtime loads those entries into later turns. Memory is keyed by agent and run so resumed executions update rather than duplicate the same entry.
- **Agent spawning:** an agent can create a downstream specialist using the current agent's model and bounded runtime defaults. The child is persisted, records its parent, and is automatically linked into the saved workflow and the active run's execution graph. Once its parent completes, the child executes in the same run with the parent's full answer/context handoff; spawned children can recursively create and schedule further specialists. The run checkpoint includes dynamically added agents and edges so a paused run can resume without losing the spawned work. There is no fixed application-level cap on the number of agents in a workflow or the number of specialists a parent can create; practical capacity depends on deployment compute, database, provider quotas, and configured resource budgets.
- **Budget ledger and usage metering:** the workspace owner sets an optional global ceiling and currency. Agents inspect the ledger, allocate funds among enabled agents, and record verified actual expenses. Model input/output tokens are recorded from provider-reported usage for research planning, tool turns, and final answers. Token counts are shown separately from currency; the system never invents a dollar price from token totals. Budget mutations are serialized against a seeded singleton ledger row, and expense idempotency keys make retries safe. A configured ceiling requires an allocation before an agent can record spend.

Existing orchestration continues to provide graph execution, per-agent research and tool use, complete upstream hand-offs, checkpoints/resume, private agent project warehouses, workspace-wide repositories, and subset group repositories. The existing LiteLLM, MCP/OpenAPI, sandbox, media, email, and GitHub adapters remain the execution and integration layer.

## Budget operations

GET /api/v1/budget returns the current ledger snapshot. PUT /api/v1/budget configures or changes the global ceiling (send total_limit: null for an unlimited ledger). GET /api/v1/budget/transactions lists recorded expenses. GET /api/v1/usage reports provider-reported input/output token totals by agent. All endpoints use the existing application authentication middleware.

Agents receive get_ecosystem_budget, allocate_agent_budget, and record_budget_expense tools in their tool catalog. The budget view includes per-agent and ecosystem token totals, allowing agents to compare workload and resource use. They must use verified actual charges rather than forecasts when recording expenses. A configured budget is a hard ledger limit; it does not create credentials or grant approval to spend money with an external service.

## Memory lifecycle

Memory is recalled automatically at the start of each agent invocation and saved when that invocation completes or fails. It is bounded to 12 records per agent and 6 records per recall. Deleting an agent cascades its private memory; deleting run history preserves the memory record while detaching its run reference.
