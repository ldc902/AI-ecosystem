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

- Shared plugin and service access:
     + Plugins and external services connected by users or agents belong to one workspace-wide connection inventory and are displayed together in the single Tools tab. The interface must not split the inventory into manual-connection and agent-managed sections
     + A workspace connection is created once and is available to users and every agent. A user or agent must not need to connect the same service a second time
     + A plugin connected by both a user and an agent is one logical connection and is counted once
     + All agents receive basic/read capabilities by default. Sensitive or mutating operations are disabled until the workspace owner authorizes them
     + When an agent needs an ungranted sensitive operation, the system must show the owner an authorization dialog before any external side effect. The owner can approve only that action, save the operation permission for that agent, grant all write operations for that agent on that plugin, or deny the request
     + Plugin permissions are independently configurable for each agent. A permission granted to one agent must not silently authorize another agent
     + Connections and credentials are shared at workspace scope; operation permissions remain scoped to the individual agent and plugin

