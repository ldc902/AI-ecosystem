- All items in this directive are mandatory for the system, but are not limited; they can be expanded, supplemented, or upgraded during system development (but not directly included in this directive).

- Setting rules that restrict the capabilities of agents requires prior approval and agreement before deployment.

1. Basic System Architecture

2.1. Data Repositories

- Each agent owns a private repository, accessible only to that agent. Data in the repository can be contributed by agents or users.

- Shared repository for all agents: allows all agents in the workflow to share and use data from the repository. Data in the repository can be contributed by agents or users.

- Shared repository for a group of agents in the workflow: allows a group of agents in the workflow to share and use data from the repository. The repository can be created automatically (by the agent) or manually (by the user). Data in each repository can be contributed by agents or users.

2.2. Tools Repository

- A place to store tools that users or agents have connected to.

2.1 Basic Project Requirements

- This is a real-world, large-scale project, not a demo; its construction and deployment require significant investment.

- The system architecture must integrate advanced, modern, and powerful technologies.

- The project's main objective revolves around making money: allowing the creation of agents, or agent processes, or allowing the creation of a self-sufficient, fully self-operating AI ecosystem with minimal human intervention. Both aim to meet all user requirements:
- Each agent must be able to operate independently and proactively when receiving a query.
- Each agent must be versatile, meaning it must be able to perform any task required, such as: analysis, evaluation, planning, strategy, investment, monetization, construction, business, design, creation, linking and connecting source code, software, plugins, documentation research, software creation, websites, games, services, images, films, videos, sending emails, etc.
- When an agent receives a query, it must first analyze, evaluate, plan, and strategize for the purpose, requirements, and problems of the query, and only then will the agent perform subsequent actions.
- Each agent remembers the context and query history of its flow and session.
- In a workflow, the (query, context, response, memory) of an agent will be added to the context of the agent (if any) immediately following it. It.

- Two forms of agent operation can coexist in a single workflow:

    - Agents operate independently.
    
    - Agents are connected to each other (via two nodes on each agent. The left node is input, the right node is output).

- Workflows have a mode (shared among agents in a workflow) that allows an agent to automatically create child agents to support the parent agent's operations (such as searching, analyzing, statistics, evaluation, approval, etc.). The parent agent will automatically assign tasks to its child agents by filling out a query for each child agent. The number of automatically created child agents is limited. The parent agent will create and adjust the constraints between the parent agent and its child agents. - There are two operating modes in a workflow:

    - Unsupervised mode (default): The workflow automatically stops as soon as the workflow stream ends and a result is returned.
    
    - Supervised mode: This is the main mode of the system. Agents in a workflow form an AI ecosystem. Results must be evaluated, checked, and approved by the agents (manually created by the user or automatically created by parent agents) before being sent to the user for approval. If the user agrees, the workflow stops. If the user disagrees, they will enter comments, the agent will analyze them, and return the results to the correct agent performing that role.

- Build an AI ecosystem using existing, established platforms, then develop only the capabilities that make the project unique (suggested technologies: langchain, langgraph, langsmith, OpenStack, n8n.io, railway.com, dify.ai, fal.ai, OpenHands, litellm.ai, claude, cloud, Higgsfield, aiven.io, elastic.co, redis.io, influxdata, arango.ai, graphql.org, infinityfree, etc...)
