export type Provider = {
  id: string;
  provider_type: string;
  name: string;
  api_base: string | null;
  enabled: boolean;
  has_api_key: boolean;
  created_at: string;
};


export type IntegrationAccess = {
  id: string;
  integration_id: string;
  agent_id: string;
  agent_name: string;
  allowed_operations: string[];
  allow_write: boolean;
  require_approval: boolean;
  enabled: boolean;
};

export type IntegrationAccessRequest = {
  id: string;
  integration_id: string;
  agent_id: string;
  agent_name: string;
  requested_operations: string[];
  requested_write: boolean;
  rationale: string;
  status: "pending" | "granted" | "denied";
  created_at: string;
  resolved_at: string | null;
};

export type IntegrationConnection = {
  id: string;
  name: string;
  base_url: string;
  connector_type: "openapi" | "mcp" | "oauth";
  remote_url: string | null;
  registry_name: string | null;
  registry_version: string | null;
  connection_status: string;
  auth_type: "none" | "bearer" | "api_key";
  credential_header: string;
  credential_prefix: string;
  allow_private_network: boolean;
  enabled: boolean;
  has_credential: boolean;
  operation_ids: string[];
  tool_count: number;
  connection_source: "user" | "agent";
  created_by_agent_id: string | null;
  created_by_agent_name: string | null;
  oauth_provider: "github" | "google" | null;
  user_has_access: boolean;
  source_integration_ids: string[];
  connection_sources: Array<"user" | "agent">;
  source_operations: Array<{ integration_id: string; operation_ids: string[] }>;
  read_operations: Array<{
    operation_id: string;
    method: string;
    path: string;
    summary: string;
  }>;
  accesses: IntegrationAccess[];
  access_requests: IntegrationAccessRequest[];
  created_at: string;
  last_connected_at: string | null;
};

export type GoogleOAuthStatus = {
  configured: boolean;
  connected: boolean;
  account_email: string | null;
  scopes: string[];
  connected_at: string | null;
};

export type GoogleDriveFile = {
  id: string;
  name: string;
  mime_type: string;
  modified_time: string | null;
  web_view_link: string | null;
  size_bytes: number;
  importable: boolean;
  import_extension: string;
};

export type ServiceNotification = {
  id: string;
  service: string;
  run_id: string | null;
  title: string;
  message: string;
  status: string;
  login_path: string;
  created_at: string;
  resolved_at: string | null;
};

export type ToolAction = {
  id: string;
  run_id: string | null;
  agent_id: string | null;
  agent_name: string;
  integration_id: string;
  integration_name: string;
  tool_name: string;
  operation_id: string;
  http_method: string;
  path: string;
  arguments: Record<string, unknown>;
  status: string;
  result: string | null;
  error: string | null;
  approval_note: string | null;
  created_at: string;
  completed_at: string | null;
};

export type WorkspaceAssetSummary = {
  id: string;
  name: string;
  mime_type: string;
  size_bytes: number;
  run_id: string | null;
  agent_id: string | null;
  agent_name: string;
  integration_name: string;
  created_at: string;
  has_binary: boolean;
  source_url: string | null;
};

export type WorkspaceProductFileMetadata = {
  created_at: string;
  updated_at: string;
};

export type WorkspaceProductSummary = {
  id: string;
  name: string;
  description: string;
  file_count: number;
  file_paths: string[];
  file_metadata: Record<string, WorkspaceProductFileMetadata>;
  created_by_agent_id: string | null;
  created_by_agent_name: string;
  run_id: string | null;
  git_remote_repository: string | null;
  git_remote_branch: string | null;
  git_remote_sha: string | null;
  git_auto_push_enabled: boolean;
  git_auto_draft_pr_enabled: boolean;
  created_at: string;
  updated_at: string;
};

export type WorkspaceProductDetail = WorkspaceProductSummary & {
  files: Record<string, string>;
};

export type WorkspaceRepositoryFile = {
  path: string;
  mime_type: string;
  size_bytes: number;
  source_type: string;
  source_url: string | null;
  uploader_name: string;
  agent_id: string | null;
  agent_name: string | null;
  created_at: string;
  updated_at: string;
};

export type WorkspaceRepositorySummary = {
  id: string;
  name: string;
  description: string;
  scope: string;
  agent_ids: string[];
  file_count: number;
  total_bytes: number;
  files: WorkspaceRepositoryFile[];
  created_at: string;
  updated_at: string;
};

export type WorkspaceAgentConfiguration = {
  id: string;
  common_context: string;
  updated_at: string;
};

export type Agent = {
  id: string;
  name: string;
  description: string;
  query: string;
  model: string;
  system_prompt: string;
  max_tokens: number;
  web_research_enabled: boolean;
  max_research_searches: number;
  research_instructions: string;
  config: { agent: string };
  enabled: boolean;
  created_at: string;
};

export type AgentExecution = {
  id: string;
  agent_id: string | null;
  agent_name: string;
  model: string;
  phase: string;
  status: string;
  input_summary: string;
  output: string | null;
  error: string | null;
  duration_ms: number;
  created_at: string;
};

export type WorkflowConnection = {
  source_id: string;
  target_id: string;
};

export type WorkflowDiagram = {
  node_ids: string[];
  positions: Record<string, { x: number; y: number }>;
  scales: Record<string, number>;
  connections: WorkflowConnection[];
  updated_at: string | null;
};

export type WorkflowDiagramUpdate = Omit<WorkflowDiagram, "updated_at">;

export type AgentRunHistoryDeleteResult = {
  agent_id: string;
  deleted_executions: number;
  deleted_tool_actions: number;
  deleted_runs: number;
  preserved_shared_runs: number;
  preserved_active_runs: number;
  preserved_pending_tool_actions: number;
};

export type AgentRunHistoryDeleteAllResult = {
  agents_included: number;
  deleted_executions: number;
  deleted_tool_actions: number;
  deleted_runs: number;
  preserved_active_runs: number;
  preserved_pending_tool_actions: number;
};

export type AgentAutonomySchedule = {
  id: string;
  name: string;
  workflow_request: {
    agent_ids: string[];
    connections: WorkflowConnection[] | null;
    max_tokens?: number;
  };
  interval_seconds: number;
  max_runs: number;
  runs_started: number;
  max_consecutive_failures: number;
  consecutive_failures: number;
  enabled: boolean;
  next_run_at: string;
  last_run_at: string | null;
  last_run_id: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
};

export type Run = {
  id: string;
  prompt: string;
  strategy: string;
  status: string;
  result: string | null;
  created_at: string;
  completed_at: string | null;
  steps: AgentExecution[];
};

export type Capabilities = {
  web_search_configured: boolean;
  web_search_provider: string;
};

export type Metrics = {
  providers: number;
  configured_providers: number;
  agents: number;
  runs: number;
};

const TOKEN_KEY = "ai-ecosystem-app-key";

export function saveAppKey(value: string) {
  if (value.trim()) sessionStorage.setItem(TOKEN_KEY, value.trim());
  else sessionStorage.removeItem(TOKEN_KEY);
}

export function getAppKey() {
  return sessionStorage.getItem(TOKEN_KEY) ?? "";
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const token = getAppKey();
  if (token) headers.set("Authorization", "Bearer " + token);

  const response = await fetch("/api/v1" + path, { ...init, headers });
  if (!response.ok) {
    const requestLabel = (init.method || "GET").toUpperCase() + " /api/v1" + path + " failed (" + response.status + ")";
    let message = requestLabel;
    try {
      const body = await response.json();
      const detail = body?.detail;
      if (typeof detail === "string") message = requestLabel + ": " + detail;
      else if (Array.isArray(detail)) {
        const validation = detail.map((item) => {
          const field = Array.isArray(item.loc) ? item.loc.filter((part: unknown) => part !== "body").join(".") : "";
          return field ? field + ": " + item.msg : item.msg;
        }).join(" ");
        if (validation) message = requestLabel + ": " + validation;
      } else if (typeof body?.message === "string") {
        message = requestLabel + ": " + body.message;
      }
    } catch {
      // Keep the method, endpoint and HTTP status as the diagnostic when the response is not JSON.
    }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string; database: string; service: string; version: string }>("/health"),
  authStatus: () => request<{ required: boolean }>("/auth/status"),
  checkApplicationKey: () => request<{ authenticated: boolean }>("/auth/check"),
  capabilities: () => request<Capabilities>("/capabilities"),
  metrics: () => request<Metrics>("/metrics"),
  agentConfiguration: () => request<WorkspaceAgentConfiguration>("/agent-configuration"),
  updateAgentConfiguration: (body: { common_context: string }) =>
    request<WorkspaceAgentConfiguration>("/agent-configuration", {
      method: "PUT",
      body: JSON.stringify(body)
    }),
  providers: () => request<Provider[]>("/providers"),
  providerApiKey: (id: string) => request<{ api_key: string }>("/providers/" + id + "/api-key"),
  updateProvider: (id: string, body: { api_base?: string | null; api_key?: string; clear_api_key?: boolean; enabled?: boolean }) =>
    request<Provider>("/providers/" + id, { method: "PUT", body: JSON.stringify(body) }),
  createProvider: (body: { name: string; api_base?: string | null; api_key?: string }) =>
    request<Provider>("/providers", { method: "POST", body: JSON.stringify(body) }),
  deleteProvider: (id: string) => request<void>("/providers/" + id, { method: "DELETE" }),

  integrations: () => request<IntegrationConnection[]>("/integrations"),
  googleOAuthStatus: () => request<GoogleOAuthStatus>("/oauth/google/status"),
  disconnectGoogleOAuth: () => request<{ disconnected: boolean; provider_revoked: boolean }>("/oauth/google", { method: "DELETE" }),
  createIntegration: (body: {
    name: string;
    base_url: string;
    openapi_spec?: Record<string, unknown>;
    openapi_url?: string;
    auth_type: "none" | "bearer" | "api_key";
    credential?: string;
    credential_header?: string;
    credential_prefix?: string;
    allow_private_network?: boolean;
  }) => request<IntegrationConnection>("/integrations", { method: "POST", body: JSON.stringify(body) }),
  reconnectIntegrationCredential: (id: string, body: {
    auth_type: "bearer" | "api_key";
    credential: string;
    credential_header?: string;
    credential_prefix?: string;
  }) => request<IntegrationConnection>("/integrations/" + encodeURIComponent(id) + "/credential", {
    method: "PUT",
    body: JSON.stringify(body)
  }),
  deleteIntegration: (id: string) => request<void>("/integrations/" + id, { method: "DELETE" }),
  setIntegrationAccess: (integrationId: string, agentId: string, body: {
    allowed_operations: string[];
    allow_write: boolean;
    require_approval: boolean;
    enabled: boolean;
  }) => request<IntegrationAccess>("/integrations/" + integrationId + "/agents/" + agentId, { method: "PUT", body: JSON.stringify(body) }),
  approveIntegrationAccessRequest: (integrationId: string, requestId: string, body: {
    allowed_operations: string[];
    allow_write: boolean;
    require_approval: boolean;
  }) => request<IntegrationAccess>("/integrations/" + encodeURIComponent(integrationId) + "/access-requests/" + encodeURIComponent(requestId) + "/approve", {
    method: "POST",
    body: JSON.stringify(body)
  }),
  denyIntegrationAccessRequest: (integrationId: string, requestId: string) =>
    request<IntegrationAccessRequest>("/integrations/" + encodeURIComponent(integrationId) + "/access-requests/" + encodeURIComponent(requestId) + "/deny", {
      method: "POST"
    }),
  pendingToolActions: () => request<ToolAction[]>("/tool-actions/pending"),
  serviceNotifications: () => request<ServiceNotification[]>("/service-notifications"),
  dismissServiceNotification: (id: string) =>
    request<ServiceNotification>("/service-notifications/" + encodeURIComponent(id) + "/dismiss", { method: "POST" }),
  decideToolAction: (id: string, approved: boolean, note = "") =>
    request<ToolAction>("/tool-actions/" + id + "/decision", { method: "POST", body: JSON.stringify({ approved, note }) }),
  agents: () => request<Agent[]>("/agents"),
  workflowDiagram: () => request<WorkflowDiagram>("/workflow/diagram"),
  saveWorkflowDiagram: (body: WorkflowDiagramUpdate, keepalive = false) =>
    request<WorkflowDiagram>("/workflow/diagram", { method: "PUT", body: JSON.stringify(body), keepalive }),
  createAgent: (body: Omit<Agent, "id" | "created_at">) =>
    request<Agent>("/agents", { method: "POST", body: JSON.stringify(body) }),
  updateAgent: (id: string, body: Partial<Agent>) =>
    request<Agent>("/agents/" + id, { method: "PUT", body: JSON.stringify(body) }),
  deleteAgent: (id: string) => request<void>("/agents/" + id, { method: "DELETE" }),
  clearAgentRunHistory: (id: string) =>
    request<AgentRunHistoryDeleteResult>("/agents/" + encodeURIComponent(id) + "/run-history", { method: "DELETE" }),
  clearAllRunHistory: () =>
    request<AgentRunHistoryDeleteAllResult>("/run-history", { method: "DELETE" }),
  runs: () => request<Run[]>("/runs?limit=100"),
  autonomySchedules: () => request<AgentAutonomySchedule[]>("/autonomy/schedules"),
  createAutonomySchedule: (body: {
    name: string;
    workflow_request: {
      agent_ids: string[];
      connections: WorkflowConnection[];
    };
    interval_seconds: number;
    max_runs: number;
    max_consecutive_failures: number;
    enabled: boolean;
  }) => request<AgentAutonomySchedule>("/autonomy/schedules", {
    method: "POST",
    body: JSON.stringify(body)
  }),
  updateAutonomySchedule: (id: string, body: {
    enabled?: boolean;
    name?: string;
    interval_seconds?: number;
    max_runs?: number;
    max_consecutive_failures?: number;
  }) => request<AgentAutonomySchedule>(
    "/autonomy/schedules/" + encodeURIComponent(id),
    { method: "PATCH", body: JSON.stringify(body) }
  ),
  deleteAutonomySchedule: (id: string) =>
    request<void>("/autonomy/schedules/" + encodeURIComponent(id), { method: "DELETE" }),
  runToolActions: (runId: string) => request<ToolAction[]>("/runs/" + runId + "/tool-actions"),
  assets: () => request<WorkspaceAssetSummary[]>("/assets?limit=200"),
  assetContent: async (id: string): Promise<Blob> => {
    const headers = new Headers();
    const token = getAppKey();
    if (token) headers.set("Authorization", "Bearer " + token);
    const response = await fetch("/api/v1/assets/" + encodeURIComponent(id) + "/content", { headers });
    if (!response.ok) {
      let message = "Could not load the media asset (" + response.status + ").";
      try {
        const body = await response.json();
        if (typeof body?.detail === "string") message = body.detail;
      } catch {
        // Retain the HTTP status error for non-JSON responses.
      }
      throw new Error(message);
    }
    return response.blob();
  },
  workspaceRepository: () =>
    request<WorkspaceRepositorySummary>("/workspace-repository"),
  googleDriveFiles: (query = "", limit = 10) =>
    request<{ files: GoogleDriveFile[]; next_page_available: boolean; scope: string }>(
      "/workspace-repository/google-drive/files?query=" + encodeURIComponent(query) + "&limit=" + encodeURIComponent(String(limit))
    ),
  importGoogleDriveFile: (body: { file_id: string; path: string }) =>
    request<WorkspaceRepositorySummary>("/workspace-repository/import-google-drive", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  uploadWorkspaceRepositoryFiles: (files: Record<string, string>) =>
    request<WorkspaceRepositorySummary>("/workspace-repository/files", {
      method: "POST",
      body: JSON.stringify({ files })
    }),
  shareWorkspaceAsset: (assetId: string) =>
    request<WorkspaceRepositorySummary>(
      "/workspace-repository/share-assets/" + encodeURIComponent(assetId),
      { method: "POST" }
    ),
  importWorkspaceRepositoryFile: (body: {
    integration_id: string;
    operation_id: string;
    path: string;
    arguments: Record<string, unknown>;
  }) => request<WorkspaceRepositorySummary>("/workspace-repository/import", {
    method: "POST",
    body: JSON.stringify(body)
  }),
  downloadWorkspaceRepositoryFile: async (path: string): Promise<Blob> => {
    const headers = new Headers();
    const token = getAppKey();
    if (token) headers.set("Authorization", "Bearer " + token);
    const encodedPath = path.split("/").map(encodeURIComponent).join("/");
    const response = await fetch(
      "/api/v1/workspace-repository/files/" + encodedPath,
      { headers }
    );
    if (!response.ok) {
      let message = "Could not download the shared repository file (" + response.status + ").";
      try {
        const body = await response.json();
        if (typeof body?.detail === "string") message = body.detail;
      } catch {
        // Preserve the HTTP status for non-JSON responses.
      }
      throw new Error(message);
    }
    return response.blob();
  },
  createProduct: (body: {
    name: string;
    description: string;
    agent_id: string;
    files: Record<string, string>;
  }) => request<WorkspaceProductSummary>("/products", {
    method: "POST",
    body: JSON.stringify(body)
  }),
  agentPrivateRepository: (agentId: string) =>
    request<WorkspaceRepositorySummary>(
      "/agents/" + encodeURIComponent(agentId) + "/private-repository"
    ),
  uploadAgentPrivateRepositoryFiles: (agentId: string, files: Record<string, string>) =>
    request<WorkspaceRepositorySummary>(
      "/agents/" + encodeURIComponent(agentId) + "/private-repository/files",
      { method: "POST", body: JSON.stringify({ files }) }
    ),
  downloadAgentPrivateRepositoryFile: async (agentId: string, path: string): Promise<Blob> => {
    const headers = new Headers();
    const token = getAppKey();
    if (token) headers.set("Authorization", "Bearer " + token);
    const encodedPath = path.split("/").map(encodeURIComponent).join("/");
    const response = await fetch(
      "/api/v1/agents/" + encodeURIComponent(agentId) + "/private-repository/files/" + encodedPath,
      { headers }
    );
    if (!response.ok) {
      let message = "Could not download the private repository file (" + response.status + ").";
      try {
        const body = await response.json();
        if (typeof body?.detail === "string") message = body.detail;
      } catch {
        // Retain the HTTP status error for non-JSON responses.
      }
      throw new Error(message);
    }
    return response.blob();
  },
  sharedRepositories: () => request<WorkspaceRepositorySummary[]>("/shared-repositories?limit=100"),
  createSharedRepository: (body: {
    name: string;
    description: string;
    agent_ids: string[];
    files: Record<string, string>;
  }) => request<WorkspaceRepositorySummary>("/shared-repositories", {
    method: "POST",
    body: JSON.stringify(body)
  }),
  uploadSharedRepositoryFiles: (id: string, files: Record<string, string>) =>
    request<WorkspaceRepositorySummary>(
      "/shared-repositories/" + encodeURIComponent(id) + "/files",
      { method: "POST", body: JSON.stringify({ files }) }
    ),
  downloadSharedRepositoryFile: async (id: string, path: string): Promise<Blob> => {
    const headers = new Headers();
    const token = getAppKey();
    if (token) headers.set("Authorization", "Bearer " + token);
    const encodedPath = path.split("/").map(encodeURIComponent).join("/");
    const response = await fetch(
      "/api/v1/shared-repositories/" + encodeURIComponent(id) + "/files/" + encodedPath,
      { headers }
    );
    if (!response.ok) {
      let message = "Could not download the shared repository file (" + response.status + ").";
      try {
        const body = await response.json();
        if (typeof body?.detail === "string") message = body.detail;
      } catch {
        // Preserve the HTTP status if the endpoint did not return JSON.
      }
      throw new Error(message);
    }
    return response.blob();
  },
  products: () => request<WorkspaceProductSummary[]>("/products?limit=100"),
  product: (id: string) => request<WorkspaceProductDetail>("/products/" + encodeURIComponent(id)),
  renameProductFile: (id: string, body: { old_path: string; new_path: string }) =>
    request<WorkspaceProductDetail>(
      "/products/" + encodeURIComponent(id) + "/files/rename",
      { method: "PATCH", body: JSON.stringify(body) }
    ),
  deleteProductFile: (id: string, path: string) =>
    request<WorkspaceProductDetail>(
      "/products/" + encodeURIComponent(id) + "/files?path=" + encodeURIComponent(path),
      { method: "DELETE" }
    ),
  bulkDeleteProductFiles: (resources: Array<{ product_id: string; path: string }>) =>
    request<{ deleted_count: number; products: WorkspaceProductSummary[] }>(
      "/products/bulk-delete-files",
      { method: "POST", body: JSON.stringify({ resources }) }
    ),
  updateProductGitAutomation: (id: string, body: {
    git_auto_push_enabled: boolean;
    git_auto_draft_pr_enabled: boolean;
  }) => request<WorkspaceProductSummary>(
    "/products/" + encodeURIComponent(id) + "/git-automation",
    { method: "PUT", body: JSON.stringify(body) }
  ),
  downloadProductArchive: async (id: string): Promise<Blob> => {
    const headers = new Headers();
    const token = getAppKey();
    if (token) headers.set("Authorization", "Bearer " + token);
    const response = await fetch("/api/v1/products/" + encodeURIComponent(id) + "/archive", { headers });
    if (!response.ok) {
      let message = "Could not download the product archive (" + response.status + ").";
      try {
        const body = await response.json();
        if (typeof body?.detail === "string") message = body.detail;
      } catch {
        // Keep the HTTP status message if the server did not return JSON.
      }
      throw new Error(message);
    }
    return response.blob();
  },
  run: (body: { agent_ids: string[]; connections: WorkflowConnection[] }) =>
    request<Run>("/runs/start", { method: "POST", body: JSON.stringify(body) })
};
