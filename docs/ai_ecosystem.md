# AI Ecosystem requirements

This is the canonical entry point for the AI Ecosystem requirements referenced by the repository's public project documentation.

The requirements are defined by the following normative documents and must be read together:

1. **Owner requirements and product objectives:** [Direct instructions from the owner](direct-instructions-from-the-owner.md). These cover the large-scale autonomous ecosystem, general-purpose independent agents, planning before action, session context and handoffs, connected and independent workflow nodes, bounded child-agent delegation, supervised and unsupervised modes, and private, workspace-wide, and group-scoped repositories plus the connected-tool repository.
2. **Kernel and runtime acceptance contract:** [Agent core](AGENT_CORE.md). This specifies implementation-level behavior, security boundaries, memory isolation and recall, planning and verification, workflow review/routing, agent spawning and graph safety, repository authorization and chunking, integrations/discovery, budgets and metering, recurring objectives, external-action authorization/recovery, and the eco32/eco33/eco34 kernel invariants.

Both documents are normative. The owner requirements define the product outcomes; the agent-core contract defines the concrete runtime guarantees and regression expectations used to implement those outcomes. New implementation requirements should be added to the detailed agent-core contract rather than copied into this index, so the source of truth stays maintainable and does not silently diverge.

## Development acceptance rule

A feature is not complete merely because an agent prompt describes it. The runtime must enforce the applicable behavior, persistence and permission boundaries must be checked at the operation that uses them, failure paths must be explicit and fail closed, and regression tests must cover the expected behavior. Changes to the agent kernel must preserve the existing workflow, integration, privacy, authorization, recovery, and metering contracts.

The eco34 runtime contract explicitly fails closed when a provider-backed agent adapter lacks the mandatory independent verification capability.
