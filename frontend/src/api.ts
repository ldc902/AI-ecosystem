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
  agent_id: string;
  agent_name: string;
  allowed_operations: string[];
  allowed_write_operations: string[];
  allow_write: boolean;
};

export type MCPRegistryFieldRequirement = {
  name: string;
  description: string;
  required: boolean;
  secret: boolean;
  has_default: boolean;
};

export type MCPRegistryServer = {
  name: string;
  title: string;
  description: string;
  version: string;
  repository_url: string;
  website_url: string;
  headers: MCPRegistryFieldRequirement[];
  variables: MCPRegistryFieldRequirement[];
};

export type IntegrationOperation = {
  operation_id: string;
  method: string;
  path: string;
  summary: string;
  permission: "read" | "generate" | "write" | "update" | "delete";
};

export type ToolCatalogAgentGrant = {
  agent_id: string;
  agent_name: string;
  operation_granted: boolean;
  write_authorized: boolean;
  requires_owner_approval: boolean;
};

export type ToolCatalogEntry = {
  integration_id: string;
  integration_name: string;
  connector_type: string;
  registry_name: string | null;
  enabled: boolean;
  connection_status: string;
  operation_id: string;
  method: string;
  path: string;
  summary: string;
  permission: string;
  agent_grants: ToolCatalogAgentGrant[];
};

export type IntegrationConnection = {
  id: string;
  name: string;
  base_url: string;
  connector_type: "openapi" | "mcp" | "builtin" | "oauth";
  remote_url: string | null;
  registry_name: string | null;
  registry_version: string | null;
  registry_headers: MCPRegistryFieldRequirement[];
  registry_variables: MCPRegistryFieldRequirement[];
  connection_status: string;
  auth_type: "none" | "bearer" | "api_key";
  credential_header: string;
  credential_prefix: string;
  allow_private_network: boolean;
  enabled: boolean;
  has_credential: boolean;
  operation_ids: string[];
  write_operation_ids: string[];
  operations: IntegrationOperation[];
  read_operations: Array<{
    operation_id: string;
    method: string;
    path: string;
    summary: string;
  }>;
  accesses: IntegrationAccess[];
  created_at: string;
  last_connected_at: string | null;
  last_health_check_at: string | null;
  last_health_error: string | null;
};

export type ConnectorVerificationResult = {
  status: "verified" | "partial" | "blocked" | "failed";
  code: string;
  message: string;
  integration_id: string;
  integration_name: string;
  connector_type: string;
  agent_id: string;
  checked_at: string;
  duration_ms: number;
  external_writes_executed: false;
  mcp_tool_calls_executed: number;
  response_data_returned: false;
  checked_operations?: string[];
  http_statuses?: Record<string, number>;
  http_status?: number;
  token_refreshed?: boolean;
  protocol_version?: string;
  remote_tool_count?: number;
  granted_read_tool_count?: number;
  matching_read_tool_count?: number;
  missing_scopes?: string[];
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

export type ToolActionResolution = 'executed' | 'not_dispatched';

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

export type ProductValidationEvidenceEventType =
  | "problem_interview"
  | "prototype_demo"
  | "pricing_feedback"
  | "pilot_interest"
  | "pilot_proposal"
  | "delivery_feedback";

export type ProductValidationEvidenceOutcome =
  | "positive"
  | "neutral"
  | "negative"
  | "inconclusive";

export type ProductValidationEvidenceInput = {
  event_type: ProductValidationEvidenceEventType;
  outcome: ProductValidationEvidenceOutcome;
  buyer_segment: string;
  buyer_count: number;
  evidence_note: string;
  evidence_url: string | null;
  occurred_at: string | null;
  owner_confirmed: true;
};

export type ProductValidationEvidence = Omit<ProductValidationEvidenceInput, "occurred_at"> & {
  id: string;
  product_id: string;
  occurred_at: string;
  recorded_at: string;
  event_source: "owner_attestation";
};

export type ProductCommercialPilotInput = {
  agreement_reference: string;
  title: string;
  buyer_segment: string;
  scope_of_work: string;
  amount: string;
  currency: string;
  payment_terms: string;
  milestones: string[];
  accepted_at: string;
  evidence_note: string;
  evidence_url: string | null;
  owner_confirmed: true;
  prospect_reference?: string;
  source_plan_id?: string;
  source_channel_id?: string;
};

export type ProductCommercialPilot = Omit<ProductCommercialPilotInput, "amount"> & {
  amount: string | number;
  id: string;
  product_id: string;
  income_opportunity_id: string;
  event_source: "owner_attestation";
  recorded_at: string;
};


export type ProductProspectStage =
  | "identified"
  | "qualified"
  | "demo_completed"
  | "proposal_prepared"
  | "proposal_sent"
  | "paid_pilot_accepted"
  | "lost";

export type ProductProspectStageInput = {
  plan_id: string;
  prospect_reference: string;
  event_reference: string;
  channel_id: string;
  stage: Exclude<ProductProspectStage, "paid_pilot_accepted">;
  buyer_segment: string;
  observed_at: string;
  evidence_note: string;
  evidence_url: string | null;
  owner_confirmed: true;
};

export type ProductProspectStageEvent = ProductProspectStageInput & {
  id: string;
  product_id: string;
  commercial_pilot_id: string | null;
  event_source: "owner_attestation";
  recorded_at: string;
};

export type ProductProspectLatestRecord = {
  prospect_reference: string;
  channel_id: string;
  latest_stage: ProductProspectStage;
  buyer_segment: string;
  observed_at: string;
  event_count: number;
};

export type ProductProspectChannelEconomics = {
  channel_id: string;
  prospect_record_count: number;
  latest_stage_counts: Record<ProductProspectStage, number>;
  accepted_paid_pilot_count: number;
  performance_snapshot: null | {
    snapshot_id: string;
    observed_at: string;
    cumulative_metrics: Record<string, number | null>;
    owner_reported_spend: {
      amount: string | null;
      currency: string | null;
      cost_per_qualified_lead: string | null;
    };
    evidence: {
      source: string;
      owner_confirmed: boolean;
      independently_verified: boolean;
      reported_sales_are_verified: boolean;
    };
  };
  contract_value_by_currency: Record<string, string>;
  invoice_value_by_currency: Record<string, string>;
  verified_received_cash_by_currency: Record<string, string>;
};

export type ProductProspectPipelineSummary = {
  plan_id: string;
  summary_status: "complete" | "partial";
  prospect_record_count: number;
  event_count: number;
  latest_stage_counts: Record<ProductProspectStage, number>;
  funnel_progression_counts: Record<string, number>;
  channel_economics: ProductProspectChannelEconomics[];
  channel_funnels: Array<{
    channel_id: string;
    prospect_records: number;
    latest_stage_counts: Record<ProductProspectStage, number>;
    conversion_rates: {
      identified_to_qualified: number | null;
      qualified_to_proposal_sent: number | null;
      proposal_sent_to_paid_pilot: number | null;
    };
  }>;
  latest_prospects: ProductProspectLatestRecord[];
  paid_pilot_count: number;
  accepted_paid_pilots: Array<Record<string, unknown>>;
  contract_value_by_currency: Record<string, string>;
  invoice_value_by_currency: Record<string, string>;
  verified_received_cash_by_currency: Record<string, string>;
  has_more_events: boolean;
  interpretation_guardrails: Record<string, boolean | string>;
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

export type AgentPrivateRepositoryUploadResult = {
  agent_id: string;
  files_uploaded: number;
  description_updated: boolean;
  message: string;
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

export type AgentExecutionDelegatedChild = {
  agent_id: string;
  agent_name: string;
  execution_status: string;
  review_status: string;
  criteria_count: number;
  met_criteria_count: number;
};

export type AgentExecutionWorkUnit = {
  unit_id: string;
  sequence: number;
  objective: string;
  capability_domains?: string[];
  delegated_children?: AgentExecutionDelegatedChild[];
};

export type AgentExecutionVerificationCheck = {
  criterion: string;
  status: 'VERIFIED' | 'NOT_VERIFIED' | 'NOT_APPLICABLE';
  evidence: string;
};

export type AgentExecutionVerificationRecord = {
  schema_version: number;
  status: 'verified' | 'incomplete' | 'unavailable';
  decision: 'VERIFIED' | 'INCOMPLETE' | 'NOT_RUN';
  verified: boolean;
  summary: string;
  checks: AgentExecutionVerificationCheck[];
  blockers: string[];
  error_type?: string;
};

export type AgentExecutionPlan = {
  version: number;
  source: 'model' | 'kernel_fallback' | 'checkpoint' | 'reviewer_model';
  phase: 'pre_action';
  verification?: AgentExecutionVerificationRecord;
  analysis_completed_before_actions: boolean;
  goal: string;
  acceptance_criteria: string[];
  known_constraints_and_context: string;
  unknowns_and_prerequisites: string;
  ordered_strategy: string[];
  required_capability_domains?: string[];
  work_units?: AgentExecutionWorkUnit[];
  risks_permissions_and_approval_gates: string;
  verification_and_completion_criteria: string;
  raw: string;
};

export type AgentExecution = {
  id: string;
  agent_id: string | null;
  agent_name: string;
  model: string;
  phase: string;
  status: string;
  input_summary: string;
  execution_plan: AgentExecutionPlan | null;
  output: string | null;
  error: string | null;
  duration_ms: number;
  created_at: string;
};

export type WorkflowConnection = {
  source_id: string;
  source_port: 'output';
  target_id: string;
  target_port: 'input';
};

export type WorkflowDiagram = {
  node_ids: string[];
  positions: Record<string, { x: number; y: number }>;
  scales: Record<string, number>;
  connections: WorkflowConnection[];
  auto_spawn_enabled: boolean;
  operating_mode: 'supervised' | 'unsupervised';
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
  preserved_uncertain_tool_actions: number;
};

export type AgentRunHistoryDeleteAllResult = {
  agents_included: number;
  deleted_executions: number;
  deleted_tool_actions: number;
  deleted_runs: number;
  preserved_active_runs: number;
  preserved_pending_tool_actions: number;
  preserved_uncertain_tool_actions: number;
};

export type AgentAutonomySchedule = {
  id: string;
  session_id: string | null;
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

export type WorkflowSession = {
  id: string;
  name: string;
  archived: boolean;
  agent_ids: string[];
  run_count: number;
  last_run_id: string | null;
  last_run_at: string | null;
  created_at: string;
  updated_at: string;
};

export type WorkflowHandoffContext = {
  kind: 'upstream' | 'workflow_context' | 'research_queries' | 'research_evidence' | 'execution_plan' | 'execution_status';
  source_agent_id: string | null;
  source_agent_name: string | null;
  content: string;
};

export type WorkflowHandoffEnvelope = {
  version: 1;
  handoff_id: string;
  run_id: string;
  source_agent_id: string;
  source_agent_name: string;
  recipient_agent_ids: string[];
  query: string;
  context: WorkflowHandoffContext[];
  response: string;
  memory: string;
  privacy: {
    classification: 'workflow_shared';
    excluded_private_data: string[];
  };
  created_at: string;
};

export type WorkflowSessionHandoff = {
  run_id: string;
  run_prompt: string;
  run_created_at: string;
  handoff: WorkflowHandoffEnvelope;
};

export type Run = {
  id: string;
  session_id: string | null;
  prompt: string;
  strategy: string;
  status: string;
  result: string | null;
  created_at: string;
  completed_at: string | null;
  execution_attempts: number;
  steps: AgentExecution[];
};

export type IndependentAgentRunRequest = {
  query: string;
  session_id?: string;
  operating_mode?: "supervised" | "unsupervised";
  allow_auto_spawn?: boolean;
};

export type RunDecision = {
  approved: boolean;
  feedback?: string;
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

export type IncomeOpportunityListFilters = {
  status?: string;
  category?: string;
  currency?: string;
  economics_complete?: boolean;
  search?: string;
  min_gross_payout?: number;
  sort_by?: "last_seen" | "discovered" | "gross_payout" | "name";
  sort_order?: "asc" | "desc";
  limit?: number;
  offset?: number;
};

export type IncomeOpportunityAssessmentInput = {
  payout_currency: string | null;
  gross_payout: number | null;
  estimated_hours: number | null;
  direct_cost: number | null;
  platform_fees: number | null;
  success_probability: number | null;
  payment_reliability: number | null;
  execution_feasibility: number | null;
  downside_risk: number | null;
  lawful: boolean | null;
  platform_compliant: boolean | null;
  source_verified: boolean;
  evidence_note: string;
};

export type IncomeOpportunityQualificationInput = {
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunityPreparationInput = {
  destination_url: string;
  recipient_name: string;
  subject: string;
  proposed_compensation: string;
  payment_terms: string;
  opening: string;
  proposal_body: string;
  delivery_plan: string;
  milestones: string[];
  risks_and_assumptions: string;
};

export type IncomeOpportunityPreparationApprovalInput = {
  draft_hash: string;
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunitySubmissionStartInput = {
  draft_hash: string;
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunitySubmissionResultInput = {
  attempt_id: string;
  outcome: "submitted" | "not_submitted" | "outcome_unknown";
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunityClientResponseInput = {
  attempt_id: string;
  response: "accepted" | "declined" | "revision_requested" | "no_response";
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunityClientResponse = {
  response_id: string;
  attempt_id: string;
  response: "accepted" | "declined" | "revision_requested" | "no_response";
  owner_confirmed: true;
  evidence_note: string;
  recorded_at: string;
  response_source: "owner_attestation";
};

export type IncomeOpportunitySubmissionAttempt = {
  attempt_id: string;
  draft_hash: string;
  destination_url: string;
  status: "ready_for_manual_submission" | "owner_reported_submitted" | "owner_reported_not_submitted" | "outcome_unknown";
  started_at: string;
  owner_confirmed: true;
  evidence_note: string;
  external_submission_performed: boolean;
  outcome: "submitted" | "not_submitted" | "outcome_unknown" | null;
  reported_at: string | null;
  outcome_evidence: string | null;
  outcome_source?: "owner_attestation";
};

export type IncomeOpportunityPreparation = IncomeOpportunityPreparationInput & {
  version: number;
  draft_hash: string;
  prepared_at: string;
  approval: {
    status: "approved_for_submission" | "consumed_for_handoff";
    owner_confirmed: true;
    draft_hash: string;
    destination_url: string;
    evidence_note: string;
    approved_at: string;
    scope: string;
    submission_performed: false;
    consumed_at?: string | null;
    attempt_id?: string | null;
  } | null;
  approval_history?: Array<Record<string, unknown>>;
  submission_attempt?: IncomeOpportunitySubmissionAttempt | null;
  submission_attempts?: IncomeOpportunitySubmissionAttempt[];
};

export type IncomeOpportunityDeliveryStartInput = {
  attempt_id: string;
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunityMilestoneUpdateInput = {
  delivery_id: string;
  milestone_id: string;
  action: "started" | "completed" | "blocked";
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunityDeliveryCompleteInput = {
  delivery_id: string;
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunityDeliveryMilestone = {
  milestone_id: string;
  title: string;
  status: "pending" | "in_progress" | "blocked" | "completed";
  started_at: string | null;
  completed_at: string | null;
  evidence_note: string | null;
  history: Array<{
    event_id: string;
    action: "started" | "completed" | "blocked";
    recorded_at: string;
    owner_confirmed: true;
    evidence_note: string;
    event_source: "owner_attestation";
  }>;
};

export type IncomeOpportunityDelivery = {
  delivery_id: string;
  submission_attempt_id: string;
  proposal_hash: string;
  status: "in_progress" | "owner_reported_completed";
  started_at: string;
  owner_confirmed: true;
  start_evidence: string;
  milestones: IncomeOpportunityDeliveryMilestone[];
  history: Array<Record<string, unknown>>;
  completed_at: string | null;
  completion_evidence: string | null;
};

export type IncomeOpportunityInvoicePrepareInput = {
  invoice_number: string;
  client_name: string;
  billing_contact: string;
  description: string;
  currency: string;
  subtotal: number;
  tax_amount: number;
  due_date: string;
  payment_terms: string;
};

export type IncomeOpportunityInvoiceApprovalInput = {
  invoice_hash: string;
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunityInvoiceIssueInput = {
  invoice_hash: string;
  owner_confirmed: boolean;
  external_reference: string;
  evidence_note: string;
};

export type IncomeOpportunityInvoiceReconcileInput = {
  invoice_hash: string;
  ledger_entry_id: string;
  owner_confirmed: boolean;
  evidence_note: string;
};

export type IncomeOpportunityInvoice = IncomeOpportunityInvoicePrepareInput & {
  invoice_id: string;
  version: number;
  subtotal: string;
  tax_amount: string;
  total_amount: string;
  due_date: string;
  status: "draft" | "approved_for_issuance" | "issued" | "partially_paid" | "paid";
  prepared_at: string;
  invoice_hash: string;
  approval: {
    status: "approved_for_issuance" | "consumed_for_manual_issuance";
    owner_confirmed: true;
    invoice_hash: string;
    evidence_note: string;
    approved_at: string;
    scope: string;
    external_issue_performed: false;
    consumed_at?: string;
  } | null;
  approval_history: Array<Record<string, unknown>>;
  issued_at: string | null;
  issue_evidence: string | null;
  external_reference: string | null;
  reconciliations: Array<{
    reconciliation_id: string;
    ledger_entry_id: string;
    provider: string;
    provider_transaction_id: string;
    amount: string;
    currency: string;
    occurred_at: string;
    reconciled_at: string;
    owner_confirmed: true;
    evidence_note: string;
    receipt_signature_verified: true;
    receipt_destination_credited: true;
  }>;
  amount_paid: string;
  balance_due: string;
  paid_at: string | null;
  history: Array<Record<string, unknown>>;
};

export type IncomeOpportunityAvailablePayment = {
  ledger_entry_id: string;
  provider: string;
  provider_transaction_id: string;
  amount: string;
  currency: string;
  occurred_at: string;
  destination_reference: string | null;
};

export type IncomeOpportunityAssessment = {
  version: number;
  assessment_status: "incomplete" | "scored";
  missing_fields: string[];
  inputs: Record<string, unknown>;
  score: {
    expected_gross: number;
    estimated_net_before_tax: number;
    risk_adjusted_net_estimate: number;
    risk_adjusted_hourly_estimate: number;
    eligible_for_consideration: boolean;
    actual_income_verified: false;
    score_is_not_authorization: true;
  } | null;
  actual_income_verified: false;
  score_is_not_authorization: true;
  qualification?: {
    owner_confirmed: true;
    evidence_note: string;
    qualified_at: string;
    status_evidence: string;
  };
  preparation?: IncomeOpportunityPreparation;
  client_response?: IncomeOpportunityClientResponse;
  client_response_history?: IncomeOpportunityClientResponse[];
  delivery?: IncomeOpportunityDelivery;
  invoice?: IncomeOpportunityInvoice;
};

export type IncomeOpportunityLead = {
  id: string;
  name: string;
  category: string;
  source_name: string;
  source_url: string;
  evidence_id: string | null;
  evidence_title: string;
  evidence_excerpt: string;
  published_at: string | null;
  expires_at: string | null;
  gross_payout: number | string | null;
  payout_currency: string | null;
  estimated_hours: number | string | null;
  payment_terms: string | null;
  payment_timing: string | null;
  eligibility: string | null;
  location: string | null;
  required_capabilities: string[];
  economics_complete: boolean;
  status: string;
  actual_income_verified: boolean;
  assessment: IncomeOpportunityAssessment | null;
  assessment_evidence: string | null;
  assessed_at: string | null;
  first_run_id: string | null;
  last_run_id: string | null;
  discovered_at: string;
  last_seen_at: string;
  created_at: string;
  updated_at: string;
};

export type IncomeOpportunitySummary = {
  total_leads: number;
  leads_by_status: Record<string, number>;
  leads_with_incomplete_economics: number;
  last_discovery_at: string | null;
  verified_cash_received_by_currency: Record<string, string>;
  pending_payment_events: number;
  failed_payment_events: number;
  reversed_payment_events: number;
  cash_and_lead_totals_are_separate: boolean;
};

const TOKEN_KEY = "ai-ecosystem-app-key";
const WORKFLOW_SESSION_KEY = "ai-ecosystem-workflow-session-id";

export function createWorkflowSession() {
  const sessionId = crypto.randomUUID();
  sessionStorage.setItem(WORKFLOW_SESSION_KEY, sessionId);
  return sessionId;
}

export function getWorkflowSessionId() {
  const existing = sessionStorage.getItem(WORKFLOW_SESSION_KEY);
  return existing || createWorkflowSession();
}

export function saveWorkflowSessionId(value: string) {
  sessionStorage.setItem(WORKFLOW_SESSION_KEY, value);
}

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
  incomeOpportunities: (filters: IncomeOpportunityListFilters = {}) => {
    const params = new URLSearchParams({
      limit: String(filters.limit ?? 100),
      offset: String(filters.offset ?? 0)
    });
    if (filters.status) params.set("status", filters.status);
    if (filters.category) params.set("category", filters.category);
    if (filters.currency) params.set("currency", filters.currency);
    if (filters.economics_complete !== undefined) {
      params.set("economics_complete", String(filters.economics_complete));
    }
    if (filters.search) params.set("search", filters.search);
    if (filters.min_gross_payout !== undefined) {
      params.set("min_gross_payout", String(filters.min_gross_payout));
    }
    if (filters.sort_by) params.set("sort_by", filters.sort_by);
    if (filters.sort_order) params.set("sort_order", filters.sort_order);
    return request<IncomeOpportunityLead[]>("/income-opportunities?" + params.toString());
  },
  incomeOpportunitySummary: () => request<IncomeOpportunitySummary>("/income-opportunities/summary"),
  assessIncomeOpportunity: (id: string, body: IncomeOpportunityAssessmentInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/assess", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  qualifyIncomeOpportunity: (id: string, body: IncomeOpportunityQualificationInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/qualify", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  prepareIncomeOpportunity: (id: string, body: IncomeOpportunityPreparationInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/prepare", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  approveIncomeOpportunityPreparation: (id: string, body: IncomeOpportunityPreparationApprovalInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/prepare/approve", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  startIncomeOpportunitySubmission: (id: string, body: IncomeOpportunitySubmissionStartInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/prepare/start-submission", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  recordIncomeOpportunitySubmissionResult: (id: string, body: IncomeOpportunitySubmissionResultInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/submission-result", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  recordIncomeOpportunityClientResponse: (id: string, body: IncomeOpportunityClientResponseInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/client-response", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  startIncomeOpportunityDelivery: (id: string, body: IncomeOpportunityDeliveryStartInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/delivery/start", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  updateIncomeOpportunityDeliveryMilestone: (id: string, body: IncomeOpportunityMilestoneUpdateInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/delivery/milestone", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  completeIncomeOpportunityDelivery: (id: string, body: IncomeOpportunityDeliveryCompleteInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/delivery/complete", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  prepareIncomeOpportunityInvoice: (id: string, body: IncomeOpportunityInvoicePrepareInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/invoice/prepare", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  approveIncomeOpportunityInvoice: (id: string, body: IncomeOpportunityInvoiceApprovalInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/invoice/approve", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  markIncomeOpportunityInvoiceIssued: (id: string, body: IncomeOpportunityInvoiceIssueInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/invoice/mark-issued", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  availableIncomeOpportunityInvoicePayments: (id: string) =>
    request<IncomeOpportunityAvailablePayment[]>("/income-opportunities/" + encodeURIComponent(id) + "/invoice/available-payments"),
  reconcileIncomeOpportunityInvoicePayment: (id: string, body: IncomeOpportunityInvoiceReconcileInput) =>
    request<IncomeOpportunityLead>("/income-opportunities/" + encodeURIComponent(id) + "/invoice/reconcile", {
      method: "POST",
      body: JSON.stringify(body)
    }),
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
  verifyIntegration: (id: string, body: { agent_id: string; operation_id?: string }) =>
    request<ConnectorVerificationResult>("/integrations/" + encodeURIComponent(id) + "/verify", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  toolCatalog: () => request<ToolCatalogEntry[]>("/tools/catalog?limit=500"),
  searchMcpRegistry: (query: string, limit = 8) =>
    request<MCPRegistryServer[]>(
      "/mcp-registry/search?query=" + encodeURIComponent(query) + "&limit=" + encodeURIComponent(String(limit))
    ),
  connectMcpRegistryServer: (body: {
    registry_name: string;
    headers: Record<string, string>;
    variables: Record<string, string>;
  }) => request<IntegrationConnection>("/integrations/mcp", {
    method: "POST",
    body: JSON.stringify(body)
  }),
  updateMcpRegistryConfiguration: (id: string, body: {
    headers: Record<string, string>;
    variables: Record<string, string>;
  }) => request<IntegrationConnection>("/integrations/" + encodeURIComponent(id) + "/registry-configuration", {
    method: "PUT",
    body: JSON.stringify(body)
  }),
  refreshMcpIntegration: (id: string) =>
    request<IntegrationConnection>("/integrations/" + encodeURIComponent(id) + "/refresh", { method: "POST" }),
  googleOAuthStatus: () => request<GoogleOAuthStatus>("/oauth/google/status"),
  disconnectGoogleOAuth: () => request<{ disconnected: boolean; provider_revoked: boolean }>("/oauth/google", { method: "DELETE" }),
  disconnectGitHubOAuth: () => request<{ disconnected: boolean }>("/auth/github", { method: "DELETE" }),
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
    allowed_write_operations: string[];
    allow_write: boolean;
  }) => request<IntegrationAccess>("/integrations/" + integrationId + "/agents/" + agentId, { method: "PUT", body: JSON.stringify(body) }),
  pendingToolActions: () => request<ToolAction[]>("/tool-actions/pending"),
  serviceNotifications: () => request<ServiceNotification[]>("/service-notifications"),
  dismissServiceNotification: (id: string) =>
    request<ServiceNotification>("/service-notifications/" + encodeURIComponent(id) + "/dismiss", { method: "POST" }),
  decideToolAction: (
    id: string,
    approved: boolean,
    note = "",
    permissions: { persist_operation_permission?: boolean; grant_all_write_operations?: boolean } = {}
  ) => request<ToolAction>("/tool-actions/" + id + "/decision", {
    method: "POST",
    body: JSON.stringify({ approved, note, ...permissions })
  }),
  resolveToolAction: (
    id: string,
    resolution: ToolActionResolution,
    note: string
  ) => request<ToolAction>("/tool-actions/" + encodeURIComponent(id) + "/resolve", {
    method: "POST",
    body: JSON.stringify({ resolution, note })
  }),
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
  workflowSessions: (includeArchived = false) =>
    request<WorkflowSession[]>(
      "/workflow-sessions?limit=100&include_archived=" + String(includeArchived)
    ),
  createWorkflowSession: (body: { id?: string; name?: string } = {}) =>
    request<WorkflowSession>("/workflow-sessions", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  workflowSession: (id: string) =>
    request<WorkflowSession>("/workflow-sessions/" + encodeURIComponent(id)),
  updateWorkflowSession: (id: string, body: { name?: string; archived?: boolean }) =>
    request<WorkflowSession>("/workflow-sessions/" + encodeURIComponent(id), {
      method: "PATCH",
      body: JSON.stringify(body)
    }),
  runs: () => request<Run[]>("/runs?limit=100"),
  workflowSessionRuns: (id: string, limit = 12) =>
    request<Run[]>(
      "/workflow-sessions/" + encodeURIComponent(id) + "/runs?limit=" + String(limit)
    ),
  autonomySchedules: () => request<AgentAutonomySchedule[]>("/autonomy/schedules"),
  createAutonomySchedule: (body: {
    name: string;
    workflow_request: {
      agent_ids: string[];
      connections: WorkflowConnection[];
      operating_mode?: "supervised" | "unsupervised";
      allow_auto_spawn?: boolean;
      max_tokens?: number;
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
  runHandoffs: (runId: string) => request<WorkflowHandoffEnvelope[]>("/runs/" + encodeURIComponent(runId) + "/handoffs"),
  workflowSessionHandoffs: (sessionId: string, limit = 100) => request<WorkflowSessionHandoff[]>(
    "/workflow-sessions/" + encodeURIComponent(sessionId) + "/handoffs?limit=" + encodeURIComponent(String(limit))
  ),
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
  uploadAgentPrivateRepositoryFiles: (
    agentId: string,
    files: Record<string, string>,
    description?: string
  ) =>
    request<AgentPrivateRepositoryUploadResult>(
      "/agents/" + encodeURIComponent(agentId) + "/private-repository/files",
      {
        method: "POST",
        body: JSON.stringify({
          files,
          ...(description !== undefined ? { description } : {})
        })
      }
    ),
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
  productValidationEvidence: (id: string) =>
    request<ProductValidationEvidence[]>(
      "/products/" + encodeURIComponent(id) + "/validation-evidence?limit=100"
    ),
  recordProductValidationEvidence: (id: string, body: ProductValidationEvidenceInput) =>
    request<ProductValidationEvidence>(
      "/products/" + encodeURIComponent(id) + "/validation-evidence",
      { method: "POST", body: JSON.stringify(body) }
    ),
  productCommercialPilots: (id: string) =>
    request<ProductCommercialPilot[]>(
      "/products/" + encodeURIComponent(id) + "/commercial-pilots?limit=100"
    ),
  createProductCommercialPilot: (id: string, body: ProductCommercialPilotInput) =>
    request<ProductCommercialPilot>(
      "/products/" + encodeURIComponent(id) + "/commercial-pilots",
      { method: "POST", body: JSON.stringify(body) }
    ),
  productProspectPipeline: (id: string, planId: string) =>
    request<ProductProspectPipelineSummary>(
      "/products/" + encodeURIComponent(id) + "/prospect-pipeline?plan_id=" + encodeURIComponent(planId) + "&limit=1000"
    ),
  recordProductProspectStage: (id: string, body: ProductProspectStageInput) =>
    request<ProductProspectStageEvent>(
      "/products/" + encodeURIComponent(id) + "/prospect-stages",
      { method: "POST", body: JSON.stringify(body) }
    ),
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
  downloadRunDeliverablesArchive: async (id: string): Promise<Blob> => {
    const headers = new Headers();
    const token = getAppKey();
    if (token) headers.set("Authorization", "Bearer " + token);
    const response = await fetch(
      "/api/v1/runs/" + encodeURIComponent(id) + "/deliverables/archive",
      { headers }
    );
    if (!response.ok) {
      let message = "Could not export run deliverables (" + response.status + ").";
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
  run: (body: {
    agent_ids: string[];
    connections: WorkflowConnection[];
    agent_queries?: Record<string, string>;
    operating_mode?: "supervised" | "unsupervised";
    allow_auto_spawn?: boolean;
    session_id?: string;
  }) => request<Run>("/runs/start", { method: "POST", body: JSON.stringify(body) }),
  /** Queue a task for one agent without changing its saved default query. */
  runAgent: (agentId: string, body: IndependentAgentRunRequest) => request<Run>(
    "/agents/" + encodeURIComponent(agentId) + "/run",
    { method: "POST", body: JSON.stringify(body) }
  ),
  decideRun: (id: string, body: RunDecision) =>
    request<Run>("/runs/" + encodeURIComponent(id) + "/decision", {
      method: "POST",
      body: JSON.stringify(body)
    }),
  resumeInterruptedRun: (id: string) =>
    request<Run>("/runs/" + encodeURIComponent(id) + "/resume", { method: "POST" }),
  retryRunReview: (id: string) =>
    request<Run>("/runs/" + encodeURIComponent(id) + "/review/retry", {
      method: "POST"
    })
};
