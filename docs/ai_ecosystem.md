1. Project Overview
- This is a real-world, large-scale project, not a demo project. Its development and deployment must be approached with substantial investment and resources
- The system architecture must integrate advanced, modern, and powerful technologies
- The system must enable the development of a self-sustaining, fully autonomous AI ecosystem that operates independently with minimal human intervention. The AI ecosystem's budget will be maintained by the agents themselves
2. System Architecture
2.1. Repositories
- Each agent owns 1 private repository, which can only be accessed and used by that agent itself. Data in the repository can be contributed by agents or users
- A shared repository for all agents: allows all agents in the workflow to share and use the data in the repository. Data in the repository can be contributed by agents or users
- A shared repository for a group of agents in the workflow: allows a group of agents in the workflow to share and use the data in the repository. The repository can be created automatically (by an agent) or manually (by a user). Data in each repository can be contributed by agents or users
3. Operating Principles
- Upon initialization, each agent must remember this directive ("https://github.com/ldc902/AI-ecosystem/blob/main/docs/ai_ecosystem.md")
- When an agent receives a query, it must first analyze, evaluate, and develop a plan, strategy, etc., for the purpose, requirements, problem, etc., of the query before proceeding with subsequent actions
- Each agent must retain the context and query history of its own workflow and working session
- Each agent must be capable of operating independently and proactively when receiving a query, and must be able to execute most tasks, including:
  - Analyzing, evaluating, and developing plans and strategies
  - Investing and building
  - Designing and creating
  - Writing code and integrating and connecting source code, software, and plugins
  - Researching documentation
  - Creating software, websites, games, services, images, films, videos, etc.
  - ...
- Within a workflow, the (query, context, response, memory) of an agent will be added to the context of the agent directly connected immediately after it (if any)
- Two forms of agent operation can coexist within a workflow:
- Agents operating independently.
- Agents connected to one another (through 2 nodes on each agent. The left node is the input, and the right node is the output)
- A workflow has a mode button (shared by all agents within the workflow) that allows an agent to automatically create child agents to support the parent agent's operations (such as searching, analyzing, compiling statistics, evaluating, approving, etc.). The number of child agents that can be created automatically is subject to a predefined limit. The parent agent is responsible for establishing, managing, and adjusting the connections and dependencies between itself and its child agents.
- There are 2 operating modes within a workflow:
- Unsupervised mode: the workflow automatically stops as soon as its execution flow ends and a result is returned
- Supervised mode: this is the system's primary operating mode, in which agents within a workflow form an AI ecosystem. The results must be evaluated, reviewed, and approved by agents (either manually created by the user or automatically created by parent agents) before being submitted to the user for approval. If the user approves, the workflow stops. If the user does not approve, the user provides feedback, and the agent analyzes it and returns the revised result to the appropriate agent responsible for that task
- The directives above are mandatory but do not constitute limitations. They can be extended, supplemented, or upgraded throughout the development of the AI ecosystem

- Suggested technologies: LangChain, LangGraph, LangSmith, OpenStack, n8n.io, Railway.com, Dify.ai, fal.ai, OpenHands, LiteLLM.ai, Claude, cloud services, etc.
