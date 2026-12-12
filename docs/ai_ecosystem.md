- This is a real-world project, not a demo project; its development and deployment must receive substantial investment

- The agents in one workflow form an AI ecosystem

- The AI ecosystem is self-sustaining and fully autonomous, with minimal human intervention

- Each agent must be capable of operating independently and proactively upon receiving a query, and must be able to perform most tasks:
     + Be capable of planning and developing strategies
     + Be capable of investing and building
     + Be capable of designing and creating
     + Be capable of writing code, linking and connecting source code, software, and plugins
     + Be capable of researching documentation
     + Be capable of creating software, websites, games, services, images, films, videos,...
     + ...

- Within one workflow:
     + The (query, context, response) of one agent will be passed to the immediately following adjacent agent
     + Each agent can automatically create a new agent (proactively or passively (by the user or the immediately preceding adjacent agent))
     + Every agent remembers the context and conversation history of the workflow and working session

- Two forms of agent operation can coexist within one workflow:
     + One agent operating independently 
     + Agents linked together automatically (by agents) or manually (by humans)

- Each agent owns 1 private repository, which can only be accessed and used by that agent itself. The data in the repository may be contributed by agents or users

- A shared repository for all agents: allows all agents in the workflow to share and use data from the repository. The data in the repository may be contributed by agents or users

- A shared repository for a group of agents in the workflow: allows a group of agents in the workflow to share and use data from the repository. The repository can be created automatically (by an agent) or manually (by a user). The data in each repository may be contributed by agents or users

- The AI ecosystem's budget will be maintained by the agents

- The architecture of the AI ecosystem must integrate advanced, modern, and powerful technologies

- The directives above are mandatory but are not limiting; they can be expanded, supplemented, or upgraded during the development of the AI ecosystem

- Proposed technologies: langchain, langgraph, langsmith, OpenStack, n8n.io, cloud.dify.ai, railway.com, dify.ai, fal.ai, OpenHands, litellm.ai, claude, cloud...

## Plugin connection and authorization

Plugins connected by workspace users or agents are managed together in the **Tools** tab. A plugin connection is shared workspace inventory: users can inspect, configure, reconnect, and disconnect plugins, including plugins first discovered by an agent. When a user or an agent connects an OpenAPI plugin whose canonical endpoint is already in the Tools inventory, the existing connection is reused rather than creating a second inventory record.

A workspace connection does not authorize any agent to use the plugin. Authorization is stored separately for each agent and each plugin. A user connecting a plugin does not connect any agent; an agent connecting a plugin does not connect any other agent.

When an agent connects a plugin, basic permissions are enabled by default. Basic permissions are limited to operations classified as read-only (MCP read-only tools and OpenAPI GET/HEAD/OPTIONS operations). Important permissions, including write or side-effecting operations, remain disabled and are not added to that agent's allowlist.

The agent can use its already-granted basic operations without a popup. When it attempts an operation that is not yet granted, the workflow pauses before executing that operation and the Tools interface automatically opens a checkbox dialog for the requested capability. A user can approve that operation for this agent only, or deny it. Important/write permissions require the separate important-permissions checkbox; each external write action continues to require its own action-level approval. Approval adds only the selected operations to the requesting agent's existing grants and does not remove its basic permissions. Denial leaves existing basic/previously granted permissions intact, does not grant the requested operation, and ends the paused run without executing it.

The Tools navigation count uses canonical plugin identity (registry identity and/or normalized service endpoint) so a plugin connected by both a user and an agent is counted once.

